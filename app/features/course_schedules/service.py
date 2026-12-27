from app.features.teacher_finance.model import TeacherContract
from app.features.teacher_finance.schemas import ContractInput
from sqlalchemy import text


from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.features.course_schedules.model import CourseSchedule
from app.features.course_schedules.schemas import CourseSchedulePayload
from app.features.courses.model import Course
from app.features.sessions.constants import WEEKDAYS
from app.features.course_occurrences.model import CourseOccurrence
from app.features.teachers.model import Teacher
from app.features.classrooms.model import Classroom


NOT_FOUND = "برنامه هفتگی پیدا نشد."


def _validate(db: Session, data: CourseSchedulePayload, exclude_id: int | None = None):
    course = db.get(Course, data.course_id)
    if not course:
        raise HTTPException(404, "دوره انتخاب‌شده پیدا نشد.")
    if course.status == "completed":
        raise HTTPException(409, "برای دوره اتمام‌یافته نمی‌توان برنامه جدید تعریف کرد.")

    if not db.get(Teacher, data.teacher_id):
        raise HTTPException(404, "مدرس انتخاب‌شده پیدا نشد.")
    if not db.get(Classroom, data.classroom_id):
        raise HTTPException(404, "کلاس انتخاب‌شده پیدا نشد.")

    if data.weekday not in WEEKDAYS:
        raise HTTPException(422, "روز هفته نامعتبر است.")
    if data.start_time >= data.end_time:
        raise HTTPException(422, "ساعت شروع باید قبل از ساعت پایان باشد.")
    if data.effective_from < course.start_date:
        raise HTTPException(422, "تاریخ شروع برنامه نمی‌تواند قبل از شروع دوره باشد.")
    if data.effective_until and data.effective_until < data.effective_from:
        raise HTTPException(
            422, "تاریخ پایان برنامه نمی‌تواند قبل از تاریخ شروع آن باشد."
        )

    _check_conflicts(db, data, exclude_id)


def _date_ranges_overlap(a_start, a_end, b_start, b_end):
    return (a_end is None or b_start <= a_end) and (b_end is None or a_start <= b_end)


def _check_conflicts(
    db: Session, data: CourseSchedulePayload, exclude_id: int | None = None
):
    query = db.query(CourseSchedule).filter(
        CourseSchedule.weekday == data.weekday,
        CourseSchedule.start_time < data.end_time,
        CourseSchedule.end_time > data.start_time,
    )
    if exclude_id is not None:
        query = query.filter(CourseSchedule.id != exclude_id)

    for existing in query.all():
        if not _date_ranges_overlap(
            data.effective_from,
            data.effective_until,
            existing.effective_from,
            existing.effective_until,
        ):
            continue
        if existing.teacher_id == data.teacher_id:
            raise HTTPException(
                409, "این مدرس در این روز و بازه زمانی برنامه دیگری دارد."
            )
        if existing.classroom_id == data.classroom_id:
            raise HTTPException(409, "این کلاس در این روز و بازه زمانی رزرو شده است.")


def _with_relations(db: Session, schedule_id: int):
    return (
        db.query(CourseSchedule)
        .options(
            joinedload(CourseSchedule.course),
            joinedload(CourseSchedule.teacher),
            joinedload(CourseSchedule.classroom),
            joinedload(CourseSchedule.contract),
        )
        .filter(CourseSchedule.id == schedule_id)
        .first()
    )


def get_schedules(
    db: Session,
    course_id: int | None = None,
    teacher_id: int | None = None,
    classroom_id: int | None = None,
):
    query = db.query(CourseSchedule).options(
        joinedload(CourseSchedule.course),
        joinedload(CourseSchedule.teacher),
        joinedload(CourseSchedule.classroom),
        joinedload(CourseSchedule.contract),
    )

    if course_id is not None:
        query = query.filter(CourseSchedule.course_id == course_id)

    if teacher_id is not None:
        query = query.filter(CourseSchedule.teacher_id == teacher_id)

    if classroom_id is not None:
        query = query.filter(CourseSchedule.classroom_id == classroom_id)

    return query.order_by(
        CourseSchedule.weekday,
        CourseSchedule.start_time,
    ).all()


def get_schedule(db: Session, schedule_id: int):
    schedule = _with_relations(db, schedule_id)
    if not schedule:
        raise HTTPException(404, NOT_FOUND)
    return schedule


def bind_contract(db, data, schedule):
    peers = (
        db.query(CourseSchedule)
        .filter_by(teacher_id=data.teacher_id, course_id=data.course_id)
        .all()
    )
    ids = {
        p.contract_id
        for p in peers
        if p.contract_id
        and _date_ranges_overlap(
            p.effective_from,
            p.effective_until,
            data.effective_from,
            data.effective_until,
        )
    }
    if schedule.contract_id:
        ids.add(schedule.contract_id)
    if len(ids) > 1:
        raise HTTPException(409, "بازه با دو قرارداد متفاوت هم‌پوشانی دارد.")
    if ids:
        contract = db.get(TeacherContract, ids.pop())
        if data.kind and (contract.kind, contract.rate) != (data.kind, data.rate):
            raise HTTPException(409, "قرارداد مشترک را در جزئیات دبیر ویرایش کنید.")
    else:
        try:
            values = ContractInput(
                teacher_id=data.teacher_id,
                course_id=data.course_id,
                kind=data.kind,
                rate=data.rate,
            )
        except ValueError:
            raise HTTPException(422, "نوع قرارداد و نرخ معتبر الزامی است.")
        contract = TeacherContract(**values.model_dump())
        db.add(contract)
        db.flush()
    schedule.contract_id = contract.id
    for p in peers:
        if not p.contract_id and _date_ranges_overlap(
            p.effective_from,
            p.effective_until,
            data.effective_from,
            data.effective_until,
        ):
            p.contract_id = contract.id


def create_schedule(db: Session, data: CourseSchedulePayload):
    db.execute(text("UPDATE course_schedules SET id=id WHERE 0"))
    _validate(db, data)
    schedule = CourseSchedule(**data.model_dump(exclude={"kind", "rate"}))
    bind_contract(db, data, schedule)
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return get_schedule(db, schedule.id)


def update_schedule(db: Session, schedule_id: int, data: CourseSchedulePayload):
    db.execute(text("UPDATE course_schedules SET id=id WHERE 0"))
    schedule = db.get(CourseSchedule, schedule_id)
    if not schedule:
        raise HTTPException(404, NOT_FOUND)
    _validate(db, data, exclude_id=schedule_id)
    if (schedule.teacher_id, schedule.course_id) != (data.teacher_id, data.course_id):
        raise HTTPException(409, "برای تغییر دبیر یا دوره برنامه جدید ثبت کنید.")
    bind_contract(db, data, schedule)
    for key, value in data.model_dump(exclude={"kind", "rate"}).items():
        setattr(schedule, key, value)
    db.commit()
    return get_schedule(db, schedule_id)


def delete_schedule(db: Session, schedule_id: int):
    db.execute(text("UPDATE course_schedules SET id=id WHERE 0"))
    schedule = db.get(CourseSchedule, schedule_id)
    if not schedule:
        raise HTTPException(404, NOT_FOUND)
    has_occurrences = (
        db.query(CourseOccurrence.id)
        .filter(CourseOccurrence.course_schedule_id == schedule_id)
        .first()
    )
    if has_occurrences:
        raise HTTPException(409, "این برنامه دارای سوابق جلسه است و قابل حذف نیست.")
    db.delete(schedule)
    db.commit()
