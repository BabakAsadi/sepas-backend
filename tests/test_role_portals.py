from app.database.session import get_db
from app.features.auth.model import User
from app.features.auth.service import create_access_token, hash_password
from app.features.students.model import Student
from app.features.teachers.model import Teacher
from app.main import app


def _db_session():
    generator = app.dependency_overrides[get_db]()
    return generator, next(generator)


def test_admin_can_create_teacher_account(client):
    generator, db = _db_session()
    teacher = Teacher(first_name="Test", last_name="Teacher", phone="09120000000")
    db.add(teacher)
    db.commit()
    db.refresh(teacher)
    teacher_id = teacher.id
    db.close()
    try:
        response = client.post(
            "/api/auth/users/teachers",
            json={"username": "teacher.one", "password": "teacher-pass-123", "teacher_id": teacher_id},
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
        assert response.status_code == 201
        assert response.json()["role"] == "teacher"
        assert response.json()["teacher_id"] == teacher_id
        assert response.json()["student_id"] is None
        assert "password_hash" not in response.json()
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


def test_teacher_cannot_access_admin_management_endpoints(client):
    generator, db = _db_session()
    teacher = Teacher(first_name="Test", last_name="Teacher", phone="09120000000")
    db.add(teacher)
    db.commit()
    db.refresh(teacher)
    teacher_id = teacher.id
    db.add(User(id=10, username="teacher-user", password_hash=hash_password("teacher-pass-123"), role="teacher", teacher_id=teacher_id, is_active=True))
    db.commit()
    db.close()
    try:
        token = create_access_token(user_id=10, role="teacher", teacher_id=teacher_id)
        response = client.get("/api/teachers", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 403
        portal = client.get("/api/teacher-portal/courses", headers={"Authorization": f"Bearer {token}"})
        assert portal.status_code == 200
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


def test_student_cannot_access_teacher_portal(client):
    generator, db = _db_session()
    student = Student(first_name="Test", last_name="Student", national_code="1234567891", grade="10", field="math", father_name="Parent", phone="09120000000")
    db.add(student)
    db.commit()
    db.refresh(student)
    student_id = student.id
    db.add(User(id=11, username="student-user", password_hash=hash_password("student-pass-123"), role="student", student_id=student_id, is_active=True))
    db.commit()
    db.close()
    try:
        token = create_access_token(user_id=11, role="student", student_id=student_id)
        response = client.get("/api/teacher-portal/courses", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 403
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


def test_disabled_user_access_token_is_rejected(client):
    generator, db = _db_session()
    db.add(User(id=12, username="disabled-user", password_hash=hash_password("disabled-pass-123"), role="admin", is_active=False))
    db.commit()
    db.close()
    try:
        token = create_access_token(user_id=12, role="admin")
        response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


def test_student_cannot_modify_wallet(client):
    generator, db = _db_session()
    student = Student(first_name="Test", last_name="Student", national_code="1234567892", grade="10", field="math", father_name="Parent", phone="09120000000")
    db.add(student)
    db.commit()
    db.refresh(student)
    student_id = student.id
    db.add(User(id=13, username="wallet-student", password_hash=hash_password("student-pass-123"), role="student", student_id=student_id, is_active=True))
    db.commit()
    db.close()
    try:
        token = create_access_token(user_id=13, role="student", student_id=student_id)
        response = client.post(
            f"/api/wallets/{student_id}/top-ups",
            json={"amount": 100000},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 403
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


def test_teacher_cannot_use_student_portal(client):
    generator, db = _db_session()
    teacher = Teacher(first_name="Test", last_name="Teacher", phone="09120000000")
    db.add(teacher)
    db.commit()
    db.refresh(teacher)
    teacher_id = teacher.id
    db.add(User(id=14, username="teacher-user-two", password_hash=hash_password("teacher-pass-123"), role="teacher", teacher_id=teacher_id, is_active=True))
    db.commit()
    db.close()
    try:
        token = create_access_token(user_id=14, role="teacher", teacher_id=teacher_id)
        response = client.get("/api/student-portal/finance", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 403
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


def test_teacher_can_view_only_assigned_course_details(client):
    from datetime import date, time
    from app.features.classrooms.model import Classroom
    from app.features.courses.model import Course
    from app.features.course_schedules.model import CourseSchedule
    from app.features.lessons.model import Lesson

    generator, db = _db_session()
    teacher = Teacher(first_name="Test", last_name="Teacher", phone="09120000000")
    lesson = Lesson(grade="10", name="ریاضی", field="math")
    classroom = Classroom(name="کلاس ۱", address="تهران", capacity=20)
    db.add_all([teacher, lesson, classroom])
    db.commit()
    db.refresh(teacher)
    db.refresh(lesson)
    db.refresh(classroom)
    course = Course(title="ریاضی دهم", lesson_id=lesson.id, price_per_session=100000, start_date=date.today(), status="active")
    other_course = Course(title="فیزیک دهم", lesson_id=lesson.id, price_per_session=100000, start_date=date.today(), status="active")
    db.add_all([course, other_course])
    db.commit()
    db.refresh(course)
    db.refresh(other_course)
    db.add(CourseSchedule(
        course_id=course.id,
        teacher_id=teacher.id,
        classroom_id=classroom.id,
        weekday="شنبه",
        start_time="08:00",
        end_time="09:30",
        effective_from=date.today(),
    ))
    db.add(User(id=21, username="teacher-detail", password_hash=hash_password("teacher-pass-123"), role="teacher", teacher_id=teacher.id, is_active=True))
    db.commit()
    course_id = course.id
    other_course_id = other_course.id
    teacher_id = teacher.id
    db.close()
    try:
        token = create_access_token(user_id=21, role="teacher", teacher_id=teacher_id)
        headers = {"Authorization": f"Bearer {token}"}
        response = client.get(f"/api/teacher-portal/courses/{course_id}", headers=headers)
        assert response.status_code == 200
        payload = response.json()
        assert payload["course"]["id"] == course_id
        assert len(payload["schedules"]) == 1
        assert payload["schedules"][0]["classroom_name"] == "کلاس ۱"
        denied = client.get(f"/api/teacher-portal/courses/{other_course_id}", headers=headers)
        assert denied.status_code == 404
    finally:
        try:
            next(generator)
        except StopIteration:
            pass
