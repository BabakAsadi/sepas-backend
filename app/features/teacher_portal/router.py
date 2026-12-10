from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import get_current_teacher
from app.database.session import get_db
from app.features.course_occurrences.model import CourseOccurrence
from app.features.course_schedules.model import CourseSchedule
from app.features.course_enrollments.model import CourseEnrollment
from app.features.courses.model import Course
from app.features.students.model import Student

router = APIRouter(prefix="/api/teacher-portal", tags=["Teacher Portal"])


def _course_ids(db: Session, teacher_id: int) -> list[int]:
    schedule_ids = db.query(CourseSchedule.course_id).filter(CourseSchedule.teacher_id == teacher_id)
    occurrence_ids = db.query(CourseOccurrence.course_id).filter(CourseOccurrence.teacher_id == teacher_id)
    return sorted({row[0] for row in schedule_ids.all()} | {row[0] for row in occurrence_ids.all()})


def _course_dict(course: Course) -> dict:
    return {
        "id": course.id,
        "title": course.title,
        "lesson": {
            "id": course.lesson.id,
            "name": course.lesson.name,
            "grade": course.lesson.grade,
            "field": course.lesson.field,
        },
        "price_per_session": course.price_per_session,
        "currency": "toman",
        "start_date": course.start_date.isoformat(),
        "status": course.status,
    }


def _schedule_dict(item: CourseSchedule) -> dict:
    return {
        "id": item.id,
        "course_id": item.course_id,
        "course_title": item.course.title,
        "teacher_id": item.teacher_id,
        "classroom_id": item.classroom_id,
        "classroom_name": item.classroom.name,
        "weekday": item.weekday,
        "start_time": item.start_time,
        "end_time": item.end_time,
        "effective_from": item.effective_from.isoformat(),
        "effective_until": item.effective_until.isoformat() if item.effective_until else None,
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
        "classroom_id": item.classroom_id,
        "classroom_name": item.classroom.name,
    }


@router.get("/dashboard")
def dashboard(current: dict = Depends(get_current_teacher), db: Session = Depends(get_db)):
    teacher_id = int(current["teacher_id"])
    course_ids = _course_ids(db, teacher_id)
    student_count = db.query(CourseEnrollment.student_id).filter(CourseEnrollment.course_id.in_(course_ids)).distinct().count() if course_ids else 0
    session_count = db.query(CourseOccurrence.id).filter(CourseOccurrence.teacher_id == teacher_id).count()
    return {"teacher_id": teacher_id, "course_count": len(course_ids), "student_count": student_count, "session_count": session_count}


@router.get("/courses")
def courses(current: dict = Depends(get_current_teacher), db: Session = Depends(get_db)):
    ids = _course_ids(db, int(current["teacher_id"]))
    if not ids:
        return []
    items = db.query(Course).filter(Course.id.in_(ids)).order_by(Course.id.desc()).all()
    return [_course_dict(item) for item in items]


@router.get("/students")
def students(current: dict = Depends(get_current_teacher), db: Session = Depends(get_db)):
    ids = _course_ids(db, int(current["teacher_id"]))
    if not ids:
        return []
    items = (
        db.query(Student)
        .join(CourseEnrollment, CourseEnrollment.student_id == Student.id)
        .filter(CourseEnrollment.course_id.in_(ids))
        .distinct()
        .order_by(Student.last_name, Student.first_name)
        .all()
    )
    return [{"id": s.id, "first_name": s.first_name, "last_name": s.last_name, "grade": s.grade, "field": s.field} for s in items]


@router.get("/schedule")
def schedule(current: dict = Depends(get_current_teacher), db: Session = Depends(get_db)):
    teacher_id = int(current["teacher_id"])
    recurring = db.query(CourseSchedule).filter(CourseSchedule.teacher_id == teacher_id).order_by(CourseSchedule.weekday, CourseSchedule.start_time).all()
    actual = db.query(CourseOccurrence).filter(CourseOccurrence.teacher_id == teacher_id).order_by(CourseOccurrence.session_date, CourseOccurrence.start_time).all()
    from app.features.teachers.model import Teacher
    teacher = db.get(Teacher, teacher_id)
    return {
        "teacher": {"id": teacher.id, "first_name": teacher.first_name, "last_name": teacher.last_name} if teacher else None,
        "recurring": [_schedule_dict(x) for x in recurring],
        "occurrences": [_occurrence_dict(x) for x in actual],
    }


@router.get("/sessions")
def sessions(current: dict = Depends(get_current_teacher), db: Session = Depends(get_db)):
    items = db.query(CourseOccurrence).filter(CourseOccurrence.teacher_id == int(current["teacher_id"])).order_by(CourseOccurrence.session_date.desc(), CourseOccurrence.start_time.desc()).all()
    return [_occurrence_dict(item) for item in items]


@router.get("/courses/{course_id}")
def course_detail(
    course_id: int,
    current: dict = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Read-only course details restricted to courses assigned to the current teacher."""
    from fastapi import HTTPException

    teacher_id = int(current["teacher_id"])
    assigned_schedule = db.query(CourseSchedule.id).filter(
        CourseSchedule.course_id == course_id,
        CourseSchedule.teacher_id == teacher_id,
    ).first()
    assigned_occurrence = db.query(CourseOccurrence.id).filter(
        CourseOccurrence.course_id == course_id,
        CourseOccurrence.teacher_id == teacher_id,
    ).first()
    if not assigned_schedule and not assigned_occurrence:
        raise HTTPException(status_code=404, detail="دوره پیدا نشد")

    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=404, detail="دوره پیدا نشد")

    enrollments = db.query(CourseEnrollment).filter(
        CourseEnrollment.course_id == course_id
    ).order_by(CourseEnrollment.start_date.desc(), CourseEnrollment.id.desc()).all()
    schedules = db.query(CourseSchedule).filter(
        CourseSchedule.course_id == course_id,
        CourseSchedule.teacher_id == teacher_id,
    ).order_by(CourseSchedule.weekday, CourseSchedule.start_time).all()
    occurrences = db.query(CourseOccurrence).filter(
        CourseOccurrence.course_id == course_id,
        CourseOccurrence.teacher_id == teacher_id,
    ).order_by(CourseOccurrence.session_date.desc(), CourseOccurrence.start_time.desc()).all()

    return {
        "course": _course_dict(course),
        "enrollments": [
            {
                "id": item.id,
                "student_id": item.student_id,
                "student_name": f"{item.student.first_name} {item.student.last_name}",
                "grade": item.student.grade,
                "field": item.student.field,
                "start_date": item.start_date.isoformat(),
                "end_date": item.end_date.isoformat() if item.end_date else None,
            }
            for item in enrollments
        ],
        "schedules": [
            {
                **_schedule_dict(item),
                "classroom_name": item.classroom.name,
            }
            for item in schedules
        ],
        "occurrences": [
            {
                **_occurrence_dict(item),
                "start_time": item.start_time.strftime("%H:%M"),
                "end_time": item.end_time.strftime("%H:%M"),
            }
            for item in occurrences
        ],
    }
