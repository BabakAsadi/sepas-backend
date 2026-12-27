from datetime import date, datetime, timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image
from fastapi import HTTPException
from test_business_rules import db, make_academy, add_occurrence, add_enrollment
from test_course_schedules import ADMIN_HEADERS, create_teacher
from app.features.auth.service import create_access_token
from app.features.courses.model import Course
from app.features.course_schedules.service import create_schedule, update_schedule
from app.features.course_schedules.schemas import CourseSchedulePayload
from app.features.course_occurrences import service as generator
from app.features.teacher_finance.model import TeacherContract, TeacherPayment
from app.features.teacher_finance.service import report
from app.features.teacher_finance.router import reverse, teacher_payment
from app.features.teacher_finance.schemas import TeacherPaymentInput


def test_overlapping_schedules_share_until_last_end(db):
    student, course, teacher, room = make_academy(db)
    add_enrollment(db, student, course)
    start = course.start_date
    args = dict(
        course_id=course.id,
        teacher_id=teacher.id,
        classroom_id=room.id,
        effective_from=start,
        weekday="شنبه",
        start_time="10:00",
        end_time="11:00",
    )
    with pytest.raises(HTTPException) as exc:
        create_schedule(db, CourseSchedulePayload(**args))
    assert exc.value.status_code == 422
    first = create_schedule(db, CourseSchedulePayload(**args, kind="fixed", rate=100))
    second = create_schedule(db, CourseSchedulePayload(**{**args, "weekday": "یکشنبه"}))
    assert first.contract_id == second.contract_id
    update_schedule(
        db,
        first.id,
        CourseSchedulePayload(**args, effective_until=start + timedelta(days=7)),
    )
    new = {**args, "effective_from": start + timedelta(days=14)}
    with pytest.raises(HTTPException) as exc:
        create_schedule(db, CourseSchedulePayload(**new, kind="fixed", rate=200))
    assert exc.value.status_code == 409
    update_schedule(
        db,
        second.id,
        CourseSchedulePayload(
            **{**args, "weekday": "یکشنبه"}, effective_until=start + timedelta(days=13)
        ),
    )
    third = create_schedule(db, CourseSchedulePayload(**new, kind="fixed", rate=200))
    assert third.contract_id != first.contract_id
    add_occurrence(db, course, teacher, room, start).course_schedule_id = first.id
    add_occurrence(
        db, course, teacher, room, new["effective_from"]
    ).course_schedule_id = third.id
    db.commit()
    assert [r["earned"] for r in report(db)] == [100, 200]
    third.contract.rate = 250
    db.commit()
    assert [r["earned"] for r in report(db)] == [100, 250]


def test_fifo_advance_replay_and_reversal(db):
    student, a, t, room = make_academy(db)
    b = Course(
        lesson_id=a.lesson_id,
        title="دوره دوم",
        price_per_session=200,
        status="active",
        start_date=a.start_date,
    )
    db.add(b)
    db.flush()
    for c in (a, b):
        add_enrollment(db, student, c)
        db.add(TeacherContract(teacher_id=t.id, course_id=c.id, kind="fixed", rate=100))
    add_occurrence(db, b, t, room, a.start_date)
    add_occurrence(db, a, t, room, a.start_date + timedelta(days=1))
    db.commit()
    payment = teacher_payment(
        t.id, TeacherPaymentInput(amount=250, request_id=uuid4()), db
    )
    rows = report(db)
    ledger = rows[0]["payments"][0]
    assert [x["course"] for x in ledger["allocations"]] == [b.title, a.title]
    assert ledger["advance"] == 50
    add_occurrence(db, b, t, room, a.start_date + timedelta(days=2))
    db.commit()
    rows = report(db)
    assert rows[0]["payments"][0]["advance"] == 0
    assert [r["balance"] for r in rows] == [0, 50]
    reverse(payment["id"], db)
    assert sum(r["balance"] for r in report(db)) == 300


def test_today_tehran_cutoff_and_idempotence(db, monkeypatch):
    student, c, t, room = make_academy(db)
    day = date.today()
    wd = generator.WEEKDAYS[(day.weekday() + 2) % 7]

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            assert tz.key == "Asia/Tehran"
            return datetime.combine(day, datetime.min.time()).replace(
                hour=11, tzinfo=tz
            )

    monkeypatch.setattr(generator, "datetime", Clock)
    for start, end in [("09:00", "10:59"), ("11:00", "12:00")]:
        create_schedule(
            db,
            CourseSchedulePayload(
                course_id=c.id,
                teacher_id=t.id,
                classroom_id=room.id,
                effective_from=day,
                weekday=wd,
                start_time=start,
                end_time=end,
                kind="owner",
                rate=0,
            ),
        )
    items = generator.generate_occurrences(db)
    assert len(items) == 1
    items[0].status = "cancelled"
    db.commit()
    stats = {}
    assert not generator.generate_occurrences(db, stats=stats)
    assert stats["skipped"] == 1 and items[0].status == "cancelled"


def test_photo_access_crop_and_cleanup(client, tmp_path, monkeypatch):
    monkeypatch.setenv("SEPAS_UPLOAD_DIR", str(tmp_path))
    t = create_teacher(client)
    other = create_teacher(client, first_name="دوم")
    u = client.post(
        "/api/auth/users/teachers",
        headers=ADMIN_HEADERS,
        json={
            "teacher_id": t["id"],
            "username": "photos",
            "password": "testing-password",
        },
    ).json()
    token = create_access_token(user_id=u["id"], role="teacher", teacher_id=t["id"])
    h = {"Authorization": "Bearer " + token}
    path = "/api/photos/teacher/" + str(t["id"])
    buf = BytesIO()
    Image.new("RGB", (900, 650)).save(buf, "PNG")
    files = {"file": ("a.png", buf.getvalue(), "image/png")}
    assert client.put(path, headers=h, files=files).status_code == 200
    image = Image.open(BytesIO(client.get(path).content))
    assert image.size == (512, 512) and image.format == "WEBP"
    assert client.get("/api/photos/admin/1").status_code == 401
    assert client.get("/api/photos/student/1", headers=h).status_code == 403
    assert (
        client.put(
            "/api/photos/teacher/" + str(other["id"]), headers=h, files=files
        ).status_code
        == 403
    )
    assert (
        client.put(path, headers=h, files={"file": ("a.png", b"bad")}).status_code
        == 422
    )
    assert (
        client.put(
            path, headers=h, files={"file": ("a.png", b"x" * 5242881)}
        ).status_code
        == 413
    )
    assert client.put(path, headers=ADMIN_HEADERS, files=files).status_code == 200
    assert len(list(tmp_path.rglob("*.webp"))) == 1
    assert client.delete(path, headers=h).status_code == 200
    assert not list(tmp_path.rglob("*.webp"))
    assert set(client.get("/api/photos/teachers").json()[0]) == {"id", "name"}
