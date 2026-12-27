from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from sqlalchemy import and_, or_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from app.features.course_enrollments.model import CourseEnrollment as Enrollment
from app.features.course_occurrences.model import CourseOccurrence as Session
from app.features.course_schedules.model import CourseSchedule
from app.features.courses.model import Course
from app.features.teachers.model import Teacher
from .model import TeacherContract, TeacherPayment


def assigned_pairs(db, teacher_id=None):
    queries = []
    for model in (CourseSchedule, Session, TeacherContract):
        query = db.query(model.teacher_id, model.course_id)
        if teacher_id is not None:
            query = query.filter(model.teacher_id == teacher_id)
        queries.append(query)
    return queries[0].union(*queries[1:]).order_by(None).all()


def report(db, teacher_id=None, course_id=None, through=None):
    today = datetime.now(ZoneInfo("Asia/Tehran")).date()
    cutoff = min(through or today, today)
    pairs = sorted(assigned_pairs(db, teacher_id))
    if not pairs:
        return []
    teachers = {
        t.id: t for t in db.query(Teacher).filter(Teacher.id.in_({t for t, _ in pairs}))
    }
    courses = {
        c.id: c
        for c in db.query(Course)
        .options(joinedload(Course.lesson))
        .filter(Course.id.in_({c for _, c in pairs}))
    }
    from collections import defaultdict

    contracts = defaultdict(list)
    for k in (
        db.query(TeacherContract)
        .filter(TeacherContract.teacher_id.in_(teachers.keys()))
        .order_by(TeacherContract.id)
    ):
        contracts[k.teacher_id, k.course_id].append(k)
    schedules = {
        s.id: s
        for s in db.query(CourseSchedule).filter(
            CourseSchedule.teacher_id.in_(teachers.keys())
        )
    }
    periods = defaultdict(list)
    for schedule in schedules.values():
        periods[schedule.contract_id].append(schedule)
    rows, by_teacher = {}, {}
    for t, c in pairs:
        if t not in teachers or c not in courses:
            continue
        teacher, course = teachers[t], courses[c]
        versions = list(contracts[t, c])
        if not versions or any(
            (s.teacher_id, s.course_id) == (t, c) for s in periods[None]
        ):
            versions.append(None)
        for k in versions:
            key = k.id if k else None
            linked = periods[key] if key else []
            ends = [s.effective_until for s in linked]
            row = dict(
                id=f"{t}-{c}-{key}",
                teacher_id=t,
                course_id=c,
                course=course.title,
                lesson=course.lesson.name,
                lesson_id=course.lesson_id,
                teacher=f"{teacher.first_name} {teacher.last_name}",
                price=course.price_per_session,
                kind=k.kind if k else None,
                rate=k.rate if k else None,
                contract_id=key,
                start=min((s.effective_from for s in linked), default=None),
                end=max(ends) if ends and all(ends) else None,
                sessions=[],
                payments=[],
                tuition=0,
                earned=0 if k else None,
                paid=0,
            )
            rows[t, c, key] = row
            if k:
                by_teacher.setdefault(t, row)
    debts = defaultdict(list)

    # Same inclusive membership dates and actual session date as student tuition.
    sessions = (
        db.query(Session, func.count(func.distinct(Enrollment.student_id)))
        .outerjoin(
            Enrollment,
            and_(
                Enrollment.course_id == Session.course_id,
                Enrollment.start_date <= Session.session_date,
                or_(
                    Enrollment.end_date.is_(None),
                    Enrollment.end_date >= Session.session_date,
                ),
            ),
        )
        .filter(
            Session.teacher_id.in_(teachers.keys()),
            Session.course_id.in_(courses.keys()),
            Session.status.in_(("held", "moved")),
            Session.session_date <= cutoff,
        )
        .group_by(Session.id)
        .order_by(Session.session_date.desc(), Session.id.desc())
    )
    for session, count in sessions:
        pair = session.teacher_id, session.course_id
        schedule = schedules.get(session.course_schedule_id)
        key = schedule.contract_id if schedule else None
        if not schedule and contracts[pair]:
            key = contracts[pair][0].id
        row = rows.get((*pair, key))
        if row is None:
            continue
        tuition = count * row["price"]
        earned = None
        if row["kind"]:
            earned = 0
            if count and row["kind"] == "fixed":
                earned = row["rate"]
            elif row["kind"] == "percentage":
                earned = (tuition * row["rate"] + 5000) // 10000
            row["earned"] += earned
            if earned:
                debts[session.teacher_id].append(
                    [session.session_date, session.start_time, session.id, earned, row]
                )
        row["tuition"] += tuition
        row["sessions"].append(
            dict(
                id=session.id,
                date=session.session_date,
                students=count,
                tuition=tuition,
                earned=earned,
                status=session.status,
            )
        )

    # Replay the immutable ledger against current claims, oldest session first.
    # This also reapplies advances after a rate edit, cancellation or reversal.
    from collections import deque

    queues = {t: deque(sorted(items)) for t, items in debts.items()}
    payments = []
    for payment in (
        db.query(TeacherPayment)
        .filter(TeacherPayment.teacher_id.in_(by_teacher.keys()))
        .order_by(TeacherPayment.id)
    ):
        day = (
            payment.created_at.replace(tzinfo=timezone.utc)
            .astimezone(ZoneInfo("Asia/Tehran"))
            .date()
        )
        if day <= cutoff:
            payments.append(
                dict(
                    id=payment.id,
                    teacher_id=payment.teacher_id,
                    date=day,
                    amount=payment.amount,
                    contract_id=payment.contract_id,
                    reference=payment.reference,
                    note=payment.note,
                    reversal_of=payment.reversal_of,
                    allocations=[],
                    advance=0,
                )
            )
    reversed_ids = {p["reversal_of"] for p in payments if p["reversal_of"]}
    for payment in payments:
        source = by_teacher[payment["teacher_id"]]
        source["payments"].append(payment)
        payment["reversed"] = payment["id"] in reversed_ids
        if payment["reversed"] or payment["reversal_of"]:
            continue
        queue = queues.get(source["teacher_id"])
        left = payment["amount"]
        while left and queue:
            day, _, session_id, remaining, target = queue[0]
            amount = min(left, remaining)
            target["paid"] += amount
            payment["allocations"].append(
                dict(
                    course=target["course"],
                    date=day,
                    session_id=session_id,
                    contract_id=target["contract_id"],
                    amount=amount,
                )
            )
            left -= amount
            queue[0][3] -= amount
            if not queue[0][3]:
                queue.popleft()
        payment["advance"] = left

    for row in rows.values():
        row["balance"] = row["earned"] - row["paid"] if row["kind"] else None
        row["academy"] = row["tuition"] - row["earned"] if row["kind"] else None
    return [
        r for r in rows.values() if course_id is None or r["course_id"] == course_id
    ]


def save(db, item):
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "این عملیات قبلاً ثبت شده است.")
    return {"id": item.id}
