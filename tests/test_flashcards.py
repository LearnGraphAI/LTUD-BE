from datetime import datetime, timedelta, timezone
from app.utils.datetime_utils import iso_utc
import pytest

from app import create_app
from app.extensions import db
from app.models.learning import ConceptNode, Subject
from app.services import flashcard_service
from app.services.email_service import EmailService


@pytest.fixture
def flashcard_client(tmp_path, monkeypatch):
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'flashcards.db').as_posix()}",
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
    clock = [datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)]
    monkeypatch.setattr(flashcard_service, "utc_now", lambda: clock[0])

    with app.test_client() as client:
        yield client, delivered, clock, app

    with app.app_context():
        db.drop_all()


def _login_user(client, delivered, email):
    reg = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Student", "email": email, "password": "a sufficiently long password"},
    )
    assert reg.status_code == 202
    ver = client.post(
        "/api/v1/auth/register/verify",
        json={"challenge_id": reg.json["data"]["challenge_id"], "otp": delivered[-1][1]},
    )
    assert ver.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "a sufficiently long password"},
    )
    assert login.status_code == 200
    return login.json["data"]


def _seed_subject(app, user_id: str, name: str = "Calculus", with_node: bool = False):
    with app.app_context():
        subject = Subject(
            user_id=user_id,
            name=name,
            color_hex="#4F46E5",
            coverage_percent=0,
            created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            updated_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
        )
        db.session.add(subject)
        db.session.flush()
        node_id = None
        if with_node:
            node = ConceptNode(
                subject_id=subject.id,
                canonical_key="derivatives",
                title="Derivatives",
                summary="Rate of change",
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            )
            db.session.add(node)
            db.session.flush()
            node_id = node.id
        db.session.commit()
        return subject.id, node_id


def test_flashcards_create_list_due_and_sm2_progression(flashcard_client):
    client, delivered, clock, app = flashcard_client
    auth = _login_user(client, delivered, "sm2@example.com")
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    subject_id, node_id = _seed_subject(app, auth["user"]["id"], with_node=True)
    other_subject_id, _ = _seed_subject(app, auth["user"]["id"], name="Physics")

    created = client.post(
        "/api/v1/flashcards",
        headers=headers,
        json={
            "subject_id": subject_id,
            "node_id": node_id,
            "front": "  What is the derivative of x^2?  ",
            "back": "  2x  ",
            "difficulty": 1,
        },
    )
    assert created.status_code == 201
    assert set(created.json) == {"success", "code", "message", "data", "errors", "meta"}
    card = created.json["data"]
    card_id = card["id"]
    assert card["front"] == "What is the derivative of x^2?"
    assert card["back"] == "2x"
    assert card["difficulty"] == 1
    assert card["is_suspended"] is False
    assert card["repetitions"] == 0
    assert card["interval_days"] == 0
    assert card["ease_factor"] == 2.5
    assert card["next_review_at"] == iso_utc(clock[0])

    # Suspended card should appear in flashcards list when unfiltered, but never in /reviews/due.
    suspended = client.post(
        "/api/v1/flashcards",
        headers=headers,
        json={
            "subject_id": other_subject_id,
            "front": "Paused card",
            "back": "Hidden",
            "is_suspended": True,
        },
    )
    assert suspended.status_code == 201

    # Supports both subjectId (camelCase query alias) and subject_id.
    listed_alias = client.get(f"/api/v1/flashcards?subjectId={subject_id}", headers=headers)
    assert listed_alias.status_code == 200
    assert [c["id"] for c in listed_alias.json["data"]] == [card_id]

    listed_active = client.get("/api/v1/flashcards?is_suspended=false", headers=headers)
    assert listed_active.status_code == 200
    assert [c["id"] for c in listed_active.json["data"]] == [card_id]

    due_before = client.get("/api/v1/reviews/due", headers=headers)
    assert due_before.status_code == 200
    assert [c["id"] for c in due_before.json["data"]] == [card_id]

    # 1st review: quality=5 -> repetitions=1, interval=1 day, ease=2.6
    r1 = client.post(f"/api/v1/reviews/{card_id}/submit", headers=headers, json={"quality": 5})
    assert r1.status_code == 200
    c1 = r1.json["data"]["flashcard"]
    assert c1["repetitions"] == 1
    assert c1["interval_days"] == 1
    assert c1["ease_factor"] == 2.6
    assert c1["next_review_at"] == iso_utc(clock[0] + timedelta(days=1))
    assert client.get("/api/v1/reviews/due", headers=headers).json["data"] == []

    # Advance clock by 1 day -> due again -> quality=4 -> repetitions=2, interval=6 days
    clock[0] += timedelta(days=1)
    assert [c["id"] for c in client.get(f"/api/v1/reviews/due?subjectId={subject_id}", headers=headers).json["data"]] == [card_id]
    r2 = client.post(f"/api/v1/reviews/{card_id}/submit", headers=headers, json={"quality": 4})
    assert r2.status_code == 200
    c2 = r2.json["data"]["flashcard"]
    assert c2["repetitions"] == 2
    assert c2["interval_days"] == 6
    assert c2["ease_factor"] == 2.6

    # Advance clock by 6 days -> quality=4 -> repetitions=3, interval=round(6 * 2.6)=16 days
    clock[0] += timedelta(days=6)
    r3 = client.post(f"/api/v1/reviews/{card_id}/submit", headers=headers, json={"quality": 4})
    assert r3.status_code == 200
    c3 = r3.json["data"]["flashcard"]
    assert c3["repetitions"] == 3
    assert c3["interval_days"] == 16

    # Advance clock by 16 days -> failed recall (quality=1) resets repetitions to 0 and increments lapses.
    clock[0] += timedelta(days=16)
    r4 = client.post(f"/api/v1/reviews/{card_id}/submit", headers=headers, json={"quality": 1})
    assert r4.status_code == 200
    c4 = r4.json["data"]["flashcard"]
    assert c4["repetitions"] == 0
    assert c4["interval_days"] == 1
    assert c4["lapses"] == 1
    assert c4["ease_factor"] >= 1.3


def test_flashcards_ownership_validation_and_errors(flashcard_client):
    client, delivered, _clock, app = flashcard_client

    assert client.get("/api/v1/flashcards").status_code == 401
    assert client.get("/api/v1/reviews/due").status_code == 401
    assert client.post("/api/v1/flashcards", json={}).status_code == 401

    owner = _login_user(client, delivered, "f1@example.com")
    other = _login_user(client, delivered, "f2@example.com")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}

    subj_a, _ = _seed_subject(app, owner["user"]["id"], name="Subj A")
    subj_b, node_b = _seed_subject(app, other["user"]["id"], name="Subj B", with_node=True)

    # Cross-user subject and node validation
    assert client.post(
        "/api/v1/flashcards",
        headers=other_headers,
        json={"subject_id": subj_a, "front": "Q", "back": "A"},
    ).status_code == 403
    assert client.post(
        "/api/v1/flashcards",
        headers=owner_headers,
        json={"subject_id": 999999, "front": "Q", "back": "A"},
    ).status_code == 404
    assert client.post(
        "/api/v1/flashcards",
        headers=owner_headers,
        json={"subject_id": subj_a, "node_id": node_b, "front": "Q", "back": "A"},
    ).status_code == 422

    card = client.post(
        "/api/v1/flashcards",
        headers=owner_headers,
        json={"subject_id": subj_a, "front": "Q1", "back": "A1"},
    ).json["data"]

    assert client.get(f"/api/v1/flashcards?subjectId={subj_a}", headers=other_headers).status_code == 403
    assert client.get(f"/api/v1/reviews/due?subjectId={subj_a}", headers=other_headers).status_code == 403
    assert client.post(f"/api/v1/reviews/{card['id']}/submit", headers=other_headers, json={"quality": 4}).status_code == 403
    assert client.post("/api/v1/reviews/999999/submit", headers=owner_headers, json={"quality": 4}).status_code == 404

    # Validation & malformed JSON
    assert client.post("/api/v1/flashcards", headers=owner_headers, data="bad", content_type="text/plain").status_code == 400
    assert client.post(f"/api/v1/reviews/{card['id']}/submit", headers=owner_headers, json=["not-obj"]).status_code == 400
    for bad_card in [
        {},
        {"subject_id": subj_a, "front": "   ", "back": "A"},
        {"subject_id": subj_a, "front": "Q", "back": "A", "difficulty": 4},
        {"subject_id": subj_a, "front": "Q", "back": "A", "user_id": "hijack"},
    ]:
        assert client.post("/api/v1/flashcards", headers=owner_headers, json=bad_card).status_code == 422

    for bad_review in [{}, {"quality": -1}, {"quality": 6}, {"quality": "5"}, {"quality": 3, "extra": 1}]:
        assert client.post(f"/api/v1/reviews/{card['id']}/submit", headers=owner_headers, json=bad_review).status_code == 422


def test_flashcards_swagger_spec(flashcard_client):
    client, _delivered, _clock, _app = flashcard_client
    spec = client.get("/apispec_1.json")
    assert spec.status_code == 200
    assert "/api/v1/flashcards" in spec.json["paths"]
    assert "/api/v1/reviews/due" in spec.json["paths"]
    assert "/api/v1/reviews/{flashcard_id}/submit" in spec.json["paths"]
