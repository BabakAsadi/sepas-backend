from datetime import date, timezone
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
    cutoff = min(through or date.today(), date.today())
    pairs = sorted((t, c) for t, c in assigned_pairs(db, teacher_id)
                   if course_id is None or c == course_id)
    if not pairs:
        return []
    teachers = {t.id: t for t in db.query(Teacher).filter(Teacher.id.in_({t for t, _ in pairs}))}
    courses = {c.id: c for c in db.query(Course).options(joinedload(Course.lesson))
               .filter(Course.id.in_({c for _, c in pairs}))}
    contracts = {(k.teacher_id, k.course_id): k for k in db.query(TeacherContract)
                 .filter(TeacherContract.teacher_id.in_(teachers.keys()),
                         TeacherContract.course_id.in_(courses.keys()))}
    rows, by_contract = {}, {}
    for t, c in pairs:
        if t not in teachers or c not in courses:
            continue
        teacher, course = teachers[t], courses[c]
        contract = contracts.get((t, c))
        row = dict(id=f"{t}-{c}", teacher_id=t, course_id=c, course=course.title,
                   lesson=course.lesson.name, lesson_id=course.lesson_id,
                   teacher=f"{teacher.first_name} {teacher.last_name}",
                   price=course.price_per_session, kind=None, rate=None, contract_id=None,
                   sessions=[], payments=[], tuition=0, earned=None, paid=0)
        if contract:
            row.update(kind=contract.kind, rate=contract.rate, contract_id=contract.id, earned=0)
            by_contract[contract.id] = row
        rows[t, c] = row

    # Same inclusive membership dates and actual session date as student tuition.
    sessions = (db.query(Session, func.count(func.distinct(Enrollment.student_id)))
        .outerjoin(Enrollment, and_(Enrollment.course_id == Session.course_id,
            Enrollment.start_date <= Session.session_date,
            or_(Enrollment.end_date.is_(None), Enrollment.end_date >= Session.session_date)))
        .filter(Session.teacher_id.in_(teachers.keys()), Session.course_id.in_(courses.keys()),
                Session.status.in_(("held", "moved")), Session.session_date <= cutoff)
        .group_by(Session.id).order_by(Session.session_date.desc(), Session.id.desc()))
    for session, count in sessions:
        row = rows.get((session.teacher_id, session.course_id))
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
        row["tuition"] += tuition
        row["sessions"].append(dict(id=session.id, date=session.session_date, students=count,
                                    tuition=tuition, earned=earned, status=session.status))

    for payment in db.query(TeacherPayment).filter(
            TeacherPayment.contract_id.in_(by_contract.keys())).order_by(TeacherPayment.id.desc()):
        day = payment.created_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Asia/Tehran")).date()
        if day > cutoff:
            continue
        row = by_contract[payment.contract_id]
        row["paid"] += payment.amount
        row["payments"].append(dict(id=payment.id, date=day, amount=payment.amount,
            reference=payment.reference, note=payment.note, reversal_of=payment.reversal_of))
    for row in rows.values():
        row["balance"] = row["earned"] - row["paid"] if row["kind"] else None
        row["academy"] = row["tuition"] - row["earned"] if row["kind"] else None
    return list(rows.values())


def save(db, item):
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "این عملیات قبلاً ثبت شده است.")
    return {"id": item.id}
