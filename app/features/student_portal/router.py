from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.security import get_current_student
from app.database.session import get_db
from app.features.course_enrollments.model import CourseEnrollment
from app.features.course_enrollments.service import get_enrollment_tuition
from app.features.course_occurrences.model import CourseOccurrence
from app.features.course_schedules.model import CourseSchedule
from app.features.courses.model import Course
from app.features.wallets.service import get_wallet

router = APIRouter(prefix="/api/student-portal", tags=["Student Portal"])


def _enrollments(db: Session, student_id: int):
    return db.query(CourseEnrollment).filter(CourseEnrollment.student_id == student_id).order_by(CourseEnrollment.start_date.desc(), CourseEnrollment.id.desc()).all()


def _course_dict(course: Course, enrollment: CourseEnrollment) -> dict:
    return {
        "id": course.id,
        "title": course.title,
        "lesson": {"id": course.lesson.id, "name": course.lesson.name, "grade": course.lesson.grade, "field": course.lesson.field},
        "price_per_session": course.price_per_session,
        "currency": "toman",
        "status": course.status,
        "course_start_date": course.start_date.isoformat(),
        "enrollment_start_date": enrollment.start_date.isoformat(),
        "enrollment_end_date": enrollment.end_date.isoformat() if enrollment.end_date else None,
    }


def _occurrence_dict(item: CourseOccurrence) -> dict:
    return {
        "id": item.id,
        "course_id": item.course_id,
        "course_title": item.course.title,
        "scheduled_date": item.scheduled_date.isoformat(),
        "session_date": item.session_date.isoformat(),
        "start_time": item.start_time.strftime("%H:%M"),
        "end_time": item.end_time.strftime("%H:%M"),
        "status": item.status,
        "classroom_name": item.classroom.name,
    }


@router.get("/dashboard")
def dashboard(current: dict = Depends(get_current_student), db: Session = Depends(get_db)):
    student_id = int(current["student_id"])
    enrollments = _enrollments(db, student_id)
    wallet = get_wallet(db, student_id)
    return {"student_id": student_id, "enrollment_count": len(enrollments), "wallet_balance": wallet["balance"], "currency": "toman"}


@router.get("/courses")
def courses(current: dict = Depends(get_current_student), db: Session = Depends(get_db)):
    return [_course_dict(item.course, item) for item in _enrollments(db, int(current["student_id"]))]


@router.get("/schedule")
def schedule(current: dict = Depends(get_current_student), db: Session = Depends(get_db)):
    enrollments = _enrollments(db, int(current["student_id"]))
    course_ids = sorted({item.course_id for item in enrollments})
    if not course_ids:
        return {"recurring": [], "occurrences": []}
    recurring = db.query(CourseSchedule).filter(CourseSchedule.course_id.in_(course_ids)).order_by(CourseSchedule.weekday, CourseSchedule.start_time).all()
    recurring_rows = []
    for item in recurring:
        relevant = [e for e in enrollments if e.course_id == item.course_id]
        if not any((e.end_date is None or e.end_date >= item.effective_from) and (item.effective_until is None or e.start_date <= item.effective_until) for e in relevant):
            continue
        recurring_rows.append({"id": item.id, "course_id": item.course_id, "course_title": item.course.title, "teacher_id": item.teacher_id, "teacher_name": f"{item.teacher.first_name} {item.teacher.last_name}", "classroom_name": item.classroom.name, "weekday": item.weekday, "start_time": item.start_time, "end_time": item.end_time, "effective_from": item.effective_from.isoformat(), "effective_until": item.effective_until.isoformat() if item.effective_until else None})
    occurrences = db.query(CourseOccurrence).filter(CourseOccurrence.course_id.in_(course_ids)).order_by(CourseOccurrence.session_date, CourseOccurrence.start_time).all()
    valid_occurrences = []
    for item in occurrences:
        if any(e.course_id == item.course_id and e.start_date <= item.session_date and (e.end_date is None or item.session_date <= e.end_date) for e in enrollments):
            valid_occurrences.append(_occurrence_dict(item))
    return {"recurring": recurring_rows, "occurrences": valid_occurrences}


@router.get("/sessions")
def sessions(current: dict = Depends(get_current_student), db: Session = Depends(get_db)):
    enrollments = _enrollments(db, int(current["student_id"]))
    course_ids = sorted({item.course_id for item in enrollments})
    if not course_ids:
        return []
    occurrences = db.query(CourseOccurrence).filter(CourseOccurrence.course_id.in_(course_ids)).order_by(CourseOccurrence.session_date.desc(), CourseOccurrence.start_time.desc()).all()
    return [_occurrence_dict(item) for item in occurrences if any(e.course_id == item.course_id and e.start_date <= item.session_date and (e.end_date is None or item.session_date <= e.end_date) for e in enrollments)]


@router.get("/finance")
def finance(current: dict = Depends(get_current_student), db: Session = Depends(get_db), as_of_date: date | None = None):
    cutoff = as_of_date or date.today()
    if cutoff > date.today():
        raise HTTPException(status_code=422, detail="تاریخ محاسبه نمی‌تواند در آینده باشد.")
    student_id = int(current["student_id"])
    wallet = get_wallet(db, student_id)
    tuition = [get_enrollment_tuition(db, item.id, cutoff) for item in _enrollments(db, student_id)]
    return {"student_id": student_id, "as_of_date": cutoff.isoformat(), "currency": "toman", "wallet_balance": wallet["balance"], "transactions": wallet["transactions"], "enrollments": tuition, "total_debt": sum(item["remaining_debt"] for item in tuition), "total_credit": sum(item["course_credit"] for item in tuition)}


@router.get("/finance/transactions")
def finance_transactions(current: dict = Depends(get_current_student), db: Session = Depends(get_db)):
    return get_wallet(db, int(current["student_id"]))["transactions"]
