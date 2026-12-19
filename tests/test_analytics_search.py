from datetime import datetime, timezone

import pytest

from app import create_app
from app.extensions import db
from app.models.learning import (
    ConceptNode,
    DiagnosticQuestion,
    DocumentScan,
    QuizAttempt,
    StudySession,
    Subject,
)
from app.services import analytics_service
from app.services.email_service import EmailService


def _utc_time(year: int, month: int, day: int, hour: int = 10) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


@pytest.fixture
def analytics_client(tmp_path, monkeypatch):
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'analytics.db').as_posix()}",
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
    fixed_now = [_utc_time(2026, 12, 7, 12)]
    monkeypatch.setattr(analytics_service, "utc_now", lambda: fixed_now[0])

    with app.test_client() as client:
        yield client, delivered, fixed_now, app

    with app.app_context():
        db.drop_all()


def _login_user(client, delivered, email):
    reg = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Learner", "email": email, "password": "a sufficiently long password"},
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


def test_analytics_overview_empty_and_populated(analytics_client):
    client, delivered, fixed_now, app = analytics_client
    owner = _login_user(client, delivered, "ana1@example.com")
    other = _login_user(client, delivered, "ana2@example.com")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}

    empty = client.get("/api/v1/analytics/overview", headers=owner_headers)
    assert empty.status_code == 200
    assert set(empty.json) == {"success", "code", "message", "data", "errors", "meta"}
    assert empty.json["data"]["streak"] == {"current_days": 0, "longest_days": 0}
    assert empty.json["data"]["study_time"] == {"total_minutes": 0, "completed_sessions": 0}
    assert empty.json["data"]["due_reviews_count"] == 0
    assert empty.json["data"]["weak_concepts"] == []
    assert len(empty.json["data"]["ebbinghaus_retention"]["curve"]) == 7

    with app.app_context():
        math = Subject(
            user_id=owner["user"]["id"],
            name="Calculus",
            code="MATH101",
            created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            updated_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
        )
        other_subj = Subject(
            user_id=other["user"]["id"],
            name="Secret Subject",
            created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            updated_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
        )
        db.session.add_all([math, other_subj])
        db.session.flush()

        n1 = ConceptNode(
            subject_id=math.id,
            canonical_key="chain_rule",
            title="Chain Rule",
            summary="Composite derivatives",
            mastery_status="GAP",
            mastery_score=25,
            last_reviewed_at=_utc_time(2026, 12, 6, 12),
            next_review_at=_utc_time(2026, 12, 7, 10),  # due
            created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
        )
        n2 = ConceptNode(
            subject_id=math.id,
            canonical_key="integrals",
            title="Definite Integrals",
            summary="Area under curve",
            mastery_status="MASTERED",
            mastery_score=90,
            last_reviewed_at=_utc_time(2026, 12, 7, 12),
            next_review_at=_utc_time(2026, 12, 10, 12),  # future
            created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
        )
        n_other = ConceptNode(
            subject_id=other_subj.id,
            canonical_key="hidden",
            title="Hidden Node",
            summary="Other user",
            mastery_status="GAP",
            mastery_score=0,
            created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
        )
        db.session.add_all([n1, n2, n_other])
        db.session.flush()

        q1 = DiagnosticQuestion(
            node_id=n1.id,
            question_text="d/dx sin(2x)?",
            correct_answer="2cos(2x)",
            explanation="Apply chain rule",
            difficulty=2,
        )
        db.session.add(q1)
        db.session.flush()

        # Activity on Dec 5, Dec 6, Dec 7 -> 3-day current & longest streak.
        # Plus an earlier 2-day run (Dec 1, Dec 2) to verify longest_days handles multiple runs.
        db.session.add_all([
            QuizAttempt(node_id=n1.id, question_id=q1.id, user_answer="cos(2x)", is_correct=False, timestamp=_utc_time(2026, 12, 5, 9)),
            QuizAttempt(node_id=n1.id, question_id=q1.id, user_answer="2sin(2x)", is_correct=False, timestamp=_utc_time(2026, 12, 6, 9)),
            QuizAttempt(node_id=n1.id, question_id=q1.id, user_answer="2cos(2x)", is_correct=True, timestamp=_utc_time(2026, 12, 7, 9)),
            StudySession(
                subject_id=math.id,
                target_node_ids_json=[n1.id],
                duration_minutes=15,
                lesson_content_json={"analogy_explanation": "x"},
                is_completed=True,
                created_at=_utc_time(2026, 12, 1, 8),
                completed_at=_utc_time(2026, 12, 1, 8),
            ),
            StudySession(
                subject_id=math.id,
                target_node_ids_json=[n1.id],
                duration_minutes=20,
                lesson_content_json={"analogy_explanation": "y"},
                is_completed=True,
                created_at=_utc_time(2026, 12, 2, 8),
                completed_at=_utc_time(2026, 12, 2, 8),
            ),
            StudySession(
                subject_id=math.id,
                target_node_ids_json=[n2.id],
                duration_minutes=10,
                lesson_content_json={"analogy_explanation": "z"},
                is_completed=False,  # incomplete must not count
                created_at=_utc_time(2026, 12, 7, 8),
            ),
        ])
        db.session.commit()
        math_id = math.id
        other_subj_id = other_subj.id

    overview = client.get("/api/v1/analytics/overview", headers=owner_headers)
    assert overview.status_code == 200
    data = overview.json["data"]
    assert data["streak"] == {"current_days": 3, "longest_days": 3}
    assert data["study_time"] == {"total_minutes": 35, "completed_sessions": 2}
    assert data["due_reviews_count"] == 1
    assert data["ebbinghaus_retention"]["reviewed_concepts_count"] == 2
    assert 0.0 < data["ebbinghaus_retention"]["average_retention_percent"] <= 100.0
    assert len(data["weak_concepts"]) == 1
    weak = data["weak_concepts"][0]
    assert weak["title"] == "Chain Rule"
    assert weak["incorrect_attempts"] == 2
    assert weak["total_attempts"] == 3
    assert weak["accuracy_percent"] == 33.3

    # Filtered by owned subject works; other user's subject returns 403.
    filtered = client.get(f"/api/v1/analytics/overview?subjectId={math_id}", headers=owner_headers)
    assert filtered.status_code == 200
    assert client.get(f"/api/v1/analytics/overview?subject_id={other_subj_id}", headers=owner_headers).status_code == 403
    assert client.get("/api/v1/analytics/overview?subject_id=999999", headers=owner_headers).status_code == 404
    other_weak = client.get("/api/v1/analytics/overview", headers=other_headers).json["data"]["weak_concepts"]
    assert [w["title"] for w in other_weak] == ["Hidden Node"]


def test_global_search_isolation_escaping_and_validation(analytics_client):
    client, delivered, _fixed_now, app = analytics_client
    assert client.get("/api/v1/analytics/overview").status_code == 401
    assert client.get("/api/v1/search?q=test").status_code == 401

    owner = _login_user(client, delivered, "s1@example.com")
    other = _login_user(client, delivered, "s2@example.com")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}

    with app.app_context():
        s_owner = Subject(
            user_id=owner["user"]["id"],
            name="100% Graph Theory",
            code="CS401",
            description="Trees and DAGs",
            created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            updated_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
        )
        s_other = Subject(
            user_id=other["user"]["id"],
            name="Graph Theory Private",
            code="PRIV1",
            created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            updated_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
        )
        db.session.add_all([s_owner, s_other])
        db.session.flush()

        db.session.add_all([
            DocumentScan(
                subject_id=s_owner.id,
                title="Graph Traversals PDF",
                storage_key="scans/g.png",
                extracted_markdown="BFS and DFS",
                status="COMPLETED",
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
            DocumentScan(
                subject_id=s_owner.id,
                title="Graph failed scan",
                storage_key="scans/failed.png",
                status="FAILED",
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
            DocumentScan(
                subject_id=s_other.id,
                title="Graph Private Scan",
                storage_key="scans/p.png",
                status="COMPLETED",
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
            ConceptNode(
                subject_id=s_owner.id,
                canonical_key="dag_graph",
                title="Directed Acyclic Graph",
                summary="Topological sorting",
                mastery_status="FRAGILE",
                mastery_score=55,
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
            ConceptNode(
                subject_id=s_other.id,
                canonical_key="private_graph",
                title="Private Graph Node",
                summary="Hidden",
                mastery_status="GAP",
                mastery_score=0,
                created_at=datetime(2023, 11, 14, tzinfo=timezone.utc),
            ),
        ])
        db.session.commit()

    res = client.get("/api/v1/search?q=Graph", headers=owner_headers)
    assert res.status_code == 200
    assert set(res.json) == {"success", "code", "message", "data", "errors", "meta"}
    assert len(res.json["data"]["subjects"]) == 1
    assert len(res.json["data"]["documents"]) == 1
    assert len(res.json["data"]["concepts"]) == 1
    assert res.json["meta"]["counts"] == {"subjects": 1, "documents": 1, "concepts": 1, "total": 3}

    # Escapes '%' wildcard safely so '100%' only matches literal '100%'.
    pct = client.get("/api/v1/search?q=100%25&type=subjects", headers=owner_headers)
    assert pct.status_code == 200
    assert [s["name"] for s in pct.json["data"]["subjects"]] == ["100% Graph Theory"]
    assert pct.json["data"]["documents"] == []
    assert pct.json["data"]["concepts"] == []

    # Validation checks
    for url in [
        "/api/v1/search",
        "/api/v1/search?q=   ",
        "/api/v1/search?q=graph&type=unknown",
        "/api/v1/search?q=graph&limit=0",
        "/api/v1/search?q=graph&limit=51",
    ]:
        err = client.get(url, headers=owner_headers)
        assert err.status_code == 422
        assert err.json["code"] == "VALIDATION_ERROR"


def test_analytics_and_search_swagger_spec(analytics_client):
    client, _delivered, _fixed_now, _app = analytics_client
    spec = client.get("/apispec_1.json")
    assert spec.status_code == 200
    assert "/api/v1/analytics/overview" in spec.json["paths"]
    assert "/api/v1/search" in spec.json["paths"]
