from uuid import uuid4
from datetime import timedelta
import pytest
from app.features.auth.service import create_access_token
from test_course_tuition import ADMIN_HEADERS, setup_enrollment_and_occurrence, last_saturday

URL = "/api/teacher-finance"


def setup(client, kind="percentage", rate=4000, start=None):
    course, _, _, occurrence = setup_enrollment_and_occurrence(client, start)
    payload = dict(teacher_id=occurrence["teacher_id"], course_id=course["id"], kind=kind, rate=rate)
    response = client.post(URL + f"/contracts/{row(client)['contract_id']}/edit", headers=ADMIN_HEADERS, json=payload)
    assert response.status_code == 200, response.text
    assert client.post(URL + "/contracts", headers=ADMIN_HEADERS, json=payload).status_code == 409
    return response.json()["id"], occurrence


def row(client):
    return client.get(URL, headers=ADMIN_HEADERS).json()[0]


@pytest.mark.parametrize("kind,rate,expected", [("percentage", 4000, 200000), ("fixed", 800000, 800000), ("owner", 0, 0)])
def test_earned_without_collection(client, kind, rate, expected):
    contract, occurrence = setup(client, kind, rate)
    result = row(client)
    assert result["earned"] == expected
    assert result["academy"] == 500000 - expected
    if kind == "owner":
        assert client.post(URL+"/payments", headers=ADMIN_HEADERS, json=dict(
            contract_id=contract, amount=1, request_id=str(uuid4()))).status_code == 422
    client.patch(f"/api/course-occurrences/{occurrence['id']}/status",
                 headers=ADMIN_HEADERS, json={"status": "cancelled"})
    assert row(client)["earned"] == 0


def test_empty_session(client):
    setup(client, "fixed", 500, last_saturday() + timedelta(days=1))
    assert row(client)["earned"] == 0


def test_payment_and_portal(client):
    contract, occurrence = setup(client)
    payload = dict(contract_id=contract, amount=75000, request_id=str(uuid4()))
    payment = client.post(URL+"/payments", headers=ADMIN_HEADERS, json=payload)
    assert payment.status_code == 201, payment.text
    assert client.post(URL+"/payments", headers=ADMIN_HEADERS, json=payload).status_code == 409
    assert row(client)["balance"] == 125000
    for i in range(2):
        tid = occurrence["teacher_id"] if not i else client.post("/api/teachers", headers=ADMIN_HEADERS,
            json=dict(first_name="رضا", last_name="محمدی", phone="09121234567")).json()["id"]
        user = client.post("/api/auth/users/teachers", headers=ADMIN_HEADERS,
            json=dict(teacher_id=tid, username=f"teacher{i}", password="teacher-pass-123")).json()
        token = create_access_token(user_id=user["id"], role="teacher", teacher_id=tid)
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get(URL, headers=headers).status_code == 403
        assert client.post(URL+"/payments", headers=headers, json=payload).status_code == 403
        data = client.get(URL+"/me?teacher_id=1", headers=headers).json()
        if i:
            assert data == []
        else:
            assert data[0]["paid"] == 75000
    path = URL+f"/payments/{payment.json()['id']}/reverse"
    assert client.post(path, headers=ADMIN_HEADERS).status_code == 201
    assert client.post(path, headers=ADMIN_HEADERS).status_code == 409
    assert row(client)["paid"] == 0


def test_moved_session_and_cutoff(client):
    from datetime import date
    _, occurrence = setup(client)
    path = f"/api/course-occurrences/{occurrence['id']}/status"
    for day, expected in [(date.today() + timedelta(days=1), 0), (date.today(), 200000)]:
        response = client.patch(path, headers=ADMIN_HEADERS,
            json=dict(status="moved", session_date=day.isoformat()))
        assert response.status_code == 200
        assert row(client)["earned"] == expected
    yesterday = date.today() - timedelta(days=1)
    result = client.get(URL, headers=ADMIN_HEADERS, params={"through": yesterday.isoformat()})
    assert result.json()[0]["earned"] == 0


def test_missing_contract_and_invalid_rates(client):
    course, _, _, occurrence = setup_enrollment_and_occurrence(client)
    assert row(client)["earned"] == 100000
    for kind, rate in [("percentage", 10001), ("fixed", 0), ("owner", 1), ("combined", 100)]:
        response = client.post(URL + "/contracts", headers=ADMIN_HEADERS, json=dict(
            course_id=course["id"], teacher_id=occurrence["teacher_id"], kind=kind, rate=rate))
        assert response.status_code == 422
