from datetime import datetime, timezone
import pytest

from app import create_app
from app.extensions import db
from app.models.learning import ConceptNode, DocumentScan, StudySession
from app.services.email_service import EmailService


@pytest.fixture
def subject_client(tmp_path, monkeypatch):
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'subjects.db').as_posix()}",
        "SECRET_KEY": "s" * 40,
        "JWT_SECRET_KEY": "j" * 40,
        "OTP_HMAC_KEY": "o" * 40,
        "OTP_RESEND_COOLDOWN_SECONDS": 60,
    }, log_startup=False)
    with app.app_context():
        db.create_all()

    delivered = []
    monkeypatch.setattr(
        EmailService,
        "send_registration_otp",
        lambda email, otp, ttl: delivered.append((email, otp)),
    )

    with app.test_client() as client:
        yield client, delivered, app

    with app.app_context():
        db.drop_all()


def _login_user(client, delivered, email, full_name="Student"):
    reg = client.post(
        "/api/v1/auth/register",
        json={"full_name": full_name, "email": email, "password": "a sufficiently long password"},
    )
    assert reg.status_code == 202, reg.json
    ver = client.post(
        "/api/v1/auth/register/verify",
        json={"challenge_id": reg.json["data"]["challenge_id"], "otp": delivered[-1][1]},
    )
    assert ver.status_code == 201, ver.json
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "a sufficiently long password"},
    )
    assert login.status_code == 200, login.json
    return login.json["data"]


def test_study_history_contains_only_completed_owner_sessions(subject_client):
    client, delivered, app = subject_client
    owner = _login_user(client, delivered, "history-owner@example.com")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    subject_id = client.post("/api/v1/subjects", headers=owner_headers,
                             json={"name": "Calculus"}).json["data"]["id"]
    other = _login_user(client, delivered, "history-other@example.com")
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}

    path = f"/api/v1/subjects/{subject_id}/study-sessions"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=other_headers).status_code == 403
    assert client.get("/api/v1/subjects/999999/study-sessions", headers=owner_headers).status_code == 404
    assert client.get(path + "?page=0", headers=owner_headers).status_code == 422
    assert client.get(path + "?limit=101", headers=owner_headers).status_code == 422
    empty = client.get(path, headers=owner_headers)
    assert empty.status_code == 200
    assert empty.json["data"] == {"sessions": []}

    with app.app_context():
        db.session.add(DocumentScan(subject_id=subject_id, title="AI document",
                                    storage_key="scans/history.png", status="COMPLETED",
                                    created_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
        for minute, completed in ((1, True), (2, False), (3, True)):
            db.session.add(StudySession(
                subject_id=subject_id, target_node_ids_json=[], duration_minutes=minute,
                lesson_content_json={}, is_completed=completed,
                created_at=datetime(2026, 1, minute, tzinfo=timezone.utc),
                completed_at=datetime(2026, 1, minute, 1, tzinfo=timezone.utc) if completed else None,
            ))
        db.session.commit()

    first = client.get(path + "?limit=1", headers=owner_headers)
    assert first.status_code == 200
    assert len(first.json["data"]["sessions"]) == 1
    assert first.json["data"]["sessions"][0]["duration_minutes"] == 3
    assert first.json["data"]["sessions"][0]["completed_at"] == "2026-01-03T01:00:00.000Z"
    assert first.json["meta"]["pagination"]["total_items"] == 2
    assert first.json["meta"]["pagination"]["has_next"] is True
    second = client.get(path + "?page=2&limit=1", headers=owner_headers)
    assert [s["duration_minutes"] for s in second.json["data"]["sessions"]] == [1]


def test_subjects_crud_stats_search_and_sort(subject_client):
    client, delivered, app = subject_client
    auth = _login_user(client, delivered, "owner@example.com")
    headers = {"Authorization": f"Bearer {auth['access_token']}"}

    created_math = client.post(
        "/api/v1/subjects",
        headers=headers,
        json={
            "name": "  Linear Algebra  ",
            "code": "  MATH201  ",
            "description": "  Matrices and eigenvalues  ",
            "color_hex": "#22c55e",
            "coverage_percent": 65,
        },
    )
    assert created_math.status_code == 201
    assert set(created_math.json) == {"success", "code", "message", "data", "errors", "meta"}
    math_subject = created_math.json["data"]
    assert math_subject["name"] == "Linear Algebra"
    assert math_subject["code"] == "MATH201"
    assert math_subject["color_hex"] == "#22C55E"
    assert math_subject["coverage_percent"] == 65
    assert math_subject["document_count"] == 0
    assert math_subject["gap_count"] == 0

    created_dsa = client.post(
        "/api/v1/subjects",
        headers=headers,
        json={"name": "Algorithms", "code": "CS301"},
    )
    assert created_dsa.status_code == 201
    dsa_id = created_dsa.json["data"]["id"]

    # Seed documents and concept nodes to verify aggregated document_count and gap_count.
    with app.app_context():
        db.session.add_all([
            DocumentScan(
                subject_id=math_subject["id"],
                title="Lecture 1",
                storage_key="scans/l1.png",
                status="COMPLETED",
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
            DocumentScan(
                subject_id=math_subject["id"],
                title="Lecture 2",
                storage_key="scans/l2.png",
                status="PENDING",
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
            ConceptNode(
                subject_id=math_subject["id"],
                canonical_key="eigenvalues",
                title="Eigenvalues",
                summary="Characteristic polynomial roots",
                mastery_status="GAP",
                mastery_score=20,
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
            ConceptNode(
                subject_id=math_subject["id"],
                canonical_key="svd",
                title="SVD",
                summary="Singular value decomposition",
                mastery_status="MASTERED",
                mastery_score=95,
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
            ConceptNode(
                subject_id=dsa_id,
                canonical_key="dijkstra",
                title="Dijkstra",
                summary="Shortest path",
                mastery_status="GAP",
                mastery_score=10,
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
        ])
        db.session.commit()

    detail = client.get(f"/api/v1/subjects/{math_subject['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json["data"]["document_count"] == 1
    assert detail.json["data"]["gap_count"] == 1
    assert detail.json["data"]["coverage_percent"] == 65

    listed = client.get("/api/v1/subjects?sort=name_asc&page=1&limit=1", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json["data"]) == 1
    assert listed.json["data"][0]["name"] == "Algorithms"
    assert listed.json["meta"]["pagination"] == {
        "page": 1,
        "limit": 1,
        "total_items": 2,
        "total_pages": 2,
        "has_next": True,
        "has_previous": False,
    }
    assert listed.json["meta"]["summary"] == {
        "total_subjects": 2,
        "total_documents": 1,
        "total_gaps": 2,
        "average_coverage_percent": 32.5,
    }

    searched = client.get("/api/v1/subjects?search=MATH201", headers=headers)
    assert searched.status_code == 200
    assert [row["id"] for row in searched.json["data"]] == [math_subject["id"]]

    updated = client.put(
        f"/api/v1/subjects/{math_subject['id']}",
        headers=headers,
        json={"name": "Linear Algebra II", "code": "   ", "coverage_percent": 80},
    )
    assert updated.status_code == 200
    assert updated.json["data"]["name"] == "Linear Algebra II"
    assert updated.json["data"]["code"] is None
    assert updated.json["data"]["coverage_percent"] == 80
    assert updated.json["data"]["document_count"] == 1
    assert updated.json["data"]["gap_count"] == 1

    deleted = client.delete(f"/api/v1/subjects/{dsa_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json["data"] is None
    assert client.get(f"/api/v1/subjects/{dsa_id}", headers=headers).status_code == 404


def test_subjects_auth_ownership_and_validation(subject_client):
    client, delivered, _app = subject_client

    assert client.get("/api/v1/subjects").status_code == 401
    assert client.post("/api/v1/subjects", json={"name": "Unauth"}).status_code == 401

    owner = _login_user(client, delivered, "s1@example.com")
    other = _login_user(client, delivered, "s2@example.com")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}

    created = client.post("/api/v1/subjects", headers=owner_headers, json={"name": "Physics"})
    assert created.status_code == 201
    subject_id = created.json["data"]["id"]

    # Cross-user isolation
    assert client.get("/api/v1/subjects", headers=other_headers).json["data"] == []
    assert client.get(f"/api/v1/subjects/{subject_id}", headers=other_headers).status_code == 403
    assert client.put(f"/api/v1/subjects/{subject_id}", headers=other_headers, json={"name": "Hijack"}).status_code == 403
    assert client.delete(f"/api/v1/subjects/{subject_id}", headers=other_headers).status_code == 403
    assert client.get("/api/v1/subjects/999999", headers=owner_headers).status_code == 404

    # Validation & malformed requests
    assert client.post("/api/v1/subjects", headers=owner_headers, data="bad", content_type="text/plain").status_code == 400
    assert client.put(f"/api/v1/subjects/{subject_id}", headers=owner_headers, json=["not-obj"]).status_code == 400
    for bad in [
        {},
        {"name": "   "},
        {"name": "Ok", "color_hex": "red"},
        {"name": "Ok", "coverage_percent": 101},
        {"name": "Ok", "user_id": "hijack"},
    ]:
        res = client.post("/api/v1/subjects", headers=owner_headers, json=bad)
        assert res.status_code == 422
        assert res.json["code"] == "VALIDATION_ERROR"

    assert client.put(f"/api/v1/subjects/{subject_id}", headers=owner_headers, json={}).status_code == 422
    assert client.get("/api/v1/subjects?sort=invalid", headers=owner_headers).status_code == 422
    assert client.get("/api/v1/subjects?page=0", headers=owner_headers).status_code == 422


def test_subjects_swagger_spec(subject_client):
    client, _delivered, _app = subject_client
    spec = client.get("/apispec_1.json")
    assert spec.status_code == 200
    assert "/api/v1/subjects" in spec.json["paths"]
    assert "/api/v1/subjects/{subject_id}" in spec.json["paths"]
    assert set(spec.json["paths"]["/api/v1/subjects"].keys()) >= {"get", "post"}
    assert set(spec.json["paths"]["/api/v1/subjects/{subject_id}"].keys()) >= {"get", "put", "delete"}
