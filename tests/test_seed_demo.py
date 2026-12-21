import secrets

from app.extensions import db
from app.models.learning import StudySession, Subject
from scripts.seed_demo import EMAIL, seed
from tests.test_graph import client


def test_seed_demo(client):
    password = secrets.token_urlsafe(16)
    assert seed(password)
    db.session.rollback()
    assert Subject.query.count() == 0
    assert seed(password)
    db.session.commit()
    assert not seed(password)
    assert Subject.query.count() == 2
    for table in db.metadata.sorted_tables:
        assert db.session.scalar(db.select(db.func.count()).select_from(table)), table.name

    sid = Subject.query.filter_by(code="DSA101").one().id
    session = StudySession.query.filter_by(is_completed=False).one().id
    result = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": password})
    assert result.status_code == 200
    headers = {"Authorization": "Bearer " + result.json["data"]["access_token"]}
    base = f"subjects/{sid}"
    for path in ["home", "analytics/overview", "reviews/due", "reviews/history", "reviews/reminder",
                 "scans/previews", f"{base}/graph", f"{base}/summary", f"{base}/diagnostic-quizzes",
                 f"{base}/learning-path", f"{base}/knowledge-gaps", f"{base}/flashcards/generation-status",
                 f"study-sessions/{session}", "tutor/conversations/1/messages"]:
        response = client.get("/api/v1/" + path, headers=headers)
        assert response.status_code == 200, (path, response.json["code"])
    for index, choice in enumerate("CBB"):
        result = client.patch(f"/api/v1/study-sessions/{session}/progress", headers=headers,
                              json={"step_index": index, "user_answer": choice})
        assert result.status_code == 200
    assert client.post(f"/api/v1/study-sessions/{session}/complete", headers=headers).status_code == 200
