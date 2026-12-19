import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
import requests
from jsonschema import Draft4Validator

from app import create_app
from app.extensions import db
from app.models.learning import (
    ConceptEdge, ConceptNode, DiagnosticQuestion, DocumentConcept, DocumentScan, QuizAttempt, StudySession,
)
from app.models.user import User
from app.services.ai_service import AiService
from app.utils.datetime_utils import utc_now
from tests.test_diagnostics import GRADE, MCQ, OPEN, QUIZ, course, mastery, mock_response, seed
from tests.test_graph import _create_user_headers, client
from tests.test_graph_contract import ENVELOPE, _json_schema

BASE = "/api/v1/subjects/1/study-sessions"
SESSION = "/api/v1/study-sessions/1"
DRILL = {"question_text": "First out?", "options_json": ["X", "Y", "Z", "W"],
         "correct_answer": "A", "explanation": "X went first."}
LESSON = {"analogy_explanation": "Think of a queue.", "counter_examples": ["Stacks reverse order."],
          "active_recall_drills": [DRILL]}


def lesson(count):
    return dict(LESSON, counter_examples=[f"Case {i}" for i in range(min(count, 3))],
                active_recall_drills=[dict(DRILL, question_text=f"Practice {i}?", correct_answer="ABCD"[i % 4])
                                      for i in range(count)])


LESSONS = {"lessons": {"fifo": lesson(5)}}


@pytest.fixture
def gap(course):
    headers, _, node_id = course
    node = db.session.get(ConceptNode, node_id)
    node.mastery_status, node.mastery_score = "GAP", 20
    db.session.commit()
    return headers


def begin(client, headers, lessons=LESSONS, minutes=15):
    with patch.object(AiService, "generate_micro_session", return_value=lessons):
        response = client.post(BASE, headers=headers, json={"duration_minutes": minutes})
    assert response.status_code == 201, response.json
    return response.json["data"]


def test_full_study_flow_and_swagger(client, gap):
    spec = client.get("/apispec_1.json").json
    definitions = _json_schema(spec["definitions"])

    def call(method, url, body=None, status=200):
        template = url.split("?")[0].replace("/subjects/1", "/subjects/{subject_id}").replace(
            "/study-sessions/1", "/study-sessions/{session_id}")
        operation = spec["paths"][template][method]
        assert operation["security"] == [{"Bearer": []}]
        response = client.open(url, headers=gap, method=method.upper(), json=body)
        assert response.status_code == status, response.json
        assert set(response.json) == ENVELOPE
        assert "correct_answer" not in response.text and '"explanation"' not in response.text
        schema = operation["responses"][str(status)]["schema"]
        Draft4Validator({**schema, "definitions": definitions}).validate(response.json)
        return response.json["data"]

    with patch("app.services.ai_service.requests.post", return_value=mock_response(LESSONS)) as post:
        session = call("post", BASE, status=201)
    assert post.call_args.args[0].endswith("/internal/v1/generate-micro-session")
    assert post.call_args.kwargs["headers"]["X-Internal-Key"] == "shared-internal-key"
    assert session["duration_minutes"] == 15 and session["current_step_index"] == 0
    assert session["steps"][0]["feedback"] is None and session["created_at"].endswith("Z")
    assert call("get", BASE)["sessions"] == []
    assert call("get", BASE + "?status=IN_PROGRESS")["sessions"][0]["id"] == session["id"]
    assert call("get", SESSION) == session
    call("post", SESSION + "/complete", status=409)
    call("post", SESSION + "/reassess", status=409)
    wrong = call("patch", SESSION + "/progress", {"step_index": 0, "user_answer": "B"})
    assert wrong["steps"][0]["is_correct"] is False and wrong["completed_steps"] == 0
    assert wrong["steps"][0]["feedback"] == DRILL["explanation"]
    assert call("get", SESSION) == wrong
    call("post", SESSION + "/complete", status=409)
    answer = {"step_index": 0, "user_answer": "a"}
    passed = call("patch", SESSION + "/progress", answer)
    assert passed["current_step_index"] == 0 and passed["steps"][0]["current_drill_index"] == 1
    assert passed["steps"][0]["active_recall_drills"][1]["feedback"] is None
    assert call("patch", SESSION + "/progress", answer) == passed
    call("patch", SESSION + "/progress", dict(answer, user_answer="B"), 409)
    call("patch", SESSION + "/progress", dict(answer, drill_index=2), 409)
    call("patch", SESSION + "/progress", dict(answer, drill_index=5), 409)
    call("post", SESSION + "/complete", status=409)
    wrong = call("patch", SESSION + "/progress", dict(answer, drill_index=1))
    assert wrong["steps"][0]["current_drill_index"] == 1
    assert call("get", SESSION) == wrong
    for i, choice in enumerate("BCDA", 1):
        values = dict(answer, drill_index=i, user_answer=choice)
        passed = call("patch", SESSION + "/progress", values)
        assert call("patch", SESSION + "/progress", values) == passed
        assert passed["steps"][0]["active_recall_drills"][i]["is_correct"]
    assert passed["current_step_index"] is None and passed["steps"][0]["completed_at"].endswith("Z")
    assert passed["steps"][0]["current_drill_index"] is None
    assert call("patch", SESSION + "/progress", answer) == passed
    complete = call("post", SESSION + "/complete")
    assert complete["is_completed"] and complete["completed_at"].endswith("Z")
    assert call("post", SESSION + "/complete", {}) == complete
    assert len(call("get", BASE)["sessions"]) == 1 and call("get", BASE + "?status=IN_PROGRESS")["sessions"] == []
    assert db.session.get(ConceptNode, 1).mastery_score == 20 and QuizAttempt.query.count() == 0
    with patch.object(AiService, "generate_quiz", return_value=QUIZ):
        result = call("post", SESSION + "/reassess", status=201)
    assert call("post", SESSION + "/reassess") == result
    quiz, = result["quizzes"]
    assert call("get", SESSION)["reassessment_quiz_ids"] == [quiz["quiz_id"]]
    with patch.object(AiService, "evaluate_answer", return_value=GRADE), patch.object(
            AiService, "assess_mastery", return_value=mastery()):
        url = "/api/v1/subjects/1/diagnostic-quizzes/" + quiz["quiz_id"] + "/answers"
        assert client.post(url, headers=gap, json={"question_id": 1, "user_answer": "A"}).status_code == 201
    assert db.session.get(ConceptNode, 1).mastery_status == "MASTERED"
    assert call("post", SESSION + "/reassess")["quizzes"][0]["questions"][0]["attempt"]["score"] == 100
    assert DiagnosticQuestion.query.count() == 3


def test_context_order_and_step_gate(client, gap):
    db.session.add(ConceptEdge(subject_id=1, source_node_id=2, target_node_id=1))
    scan = DocumentScan(subject_id=1, title="Notes", storage_key="secret", status="COMPLETED",
                        document_summary={"overview": "Overview"}, created_at=utc_now())
    db.session.add(scan)
    q = DiagnosticQuestion(node_id=1, **{k: v for k, v in MCQ.items() if k != "canonical_key"})
    db.session.add(q)
    db.session.flush()
    db.session.add(DocumentConcept(document_id=scan.id, node_id=1, source_summary="Source"))
    db.session.add(QuizAttempt(question_id=q.id, node_id=1, score=0, is_correct=False, user_answer="private",
                               ai_feedback="Order", mistake_analysis="Wrong direction", timestamp=utc_now()))
    db.session.commit()
    lessons = {"lessons": {"fifo": lesson(2), "lifo": dict(LESSON, active_recall_drills=[
        dict(DRILL, question_text="Last out?")])}}
    with patch.object(AiService, "generate_micro_session", return_value=lessons) as generate:
        response = client.post(BASE, headers=gap, json={"duration_minutes": 10})
    assert response.status_code == 201
    payload = generate.call_args.args[1]
    assert "private" not in str(payload) and "secret" not in str(payload) and "node_id" not in str(payload)
    first, second = payload["steps"]
    assert first["canonical_key"] == "lifo" and first["mastery_status"] == "UNEXPLORED"
    assert second["document_overview"] == "Overview" and second["recent_feedback"] == "Order"
    assert second["mistake_analysis"] == "Wrong direction" and first["minutes"] + second["minutes"] == 10
    assert [s["node_id"] for s in response.json["data"]["steps"]] == [2, 1]
    assert StudySession.query.one().target_node_ids_json == [2, 1]
    url = SESSION + "/progress"
    assert client.patch(url, headers=gap, json={"step_index": 1, "user_answer": "A"}).status_code == 409
    assert client.patch(url, headers=gap, json={"step_index": 0, "user_answer": "A"}).status_code == 200
    assert client.get(SESSION, headers=gap).json["data"]["current_step_index"] == 1


def test_access_and_validation(client, course):
    headers, _, _ = course
    other = _create_user_headers(client.application, "other", "other@example.org")
    assert client.post(BASE, headers=headers).json["code"] == "NO_LEARNING_PATH"
    for data in ({"duration_minutes": 12}, {"duration_minutes": "15"}, {"node_ids": [1]}, {"user_id": "other"}):
        assert client.post(BASE, headers=headers, json=data).status_code == 422
    assert client.get(BASE + "?status=ALL", headers=headers).status_code == 422
    db.session.get(ConceptNode, 1).mastery_status = "GAP"
    db.session.commit()
    begin(client, headers)
    for method, route, body in [("post", BASE, {}), ("get", SESSION, None), ("post", SESSION + "/complete", {}),
                                ("post", SESSION + "/reassess", {}),
                                ("patch", SESSION + "/progress", {"step_index": 0, "user_answer": "A"})]:
        assert client.open(route, method=method, json=body).status_code == 401
        assert client.open(route, headers=other, method=method, json=body).status_code == 403
        assert client.open(route.replace("/1", "/99"), headers=headers, method=method, json=body).status_code == 404
    for data in ({"step_index": True, "user_answer": "A"}, {"step_index": 0, "user_answer": "E"},
                 {"step_index": 0, "drill_index": True, "user_answer": "A"},
                 {"step_index": 0, "drill_index": -1, "user_answer": "A"},
                 {"step_index": 0, "user_answer": "A", "score": 100}):
        assert client.patch(SESSION + "/progress", headers=headers, json=data).status_code == 422
    assert client.post(SESSION + "/complete", headers=headers, json={"is_completed": True}).status_code == 422
    assert client.post(SESSION + "/reassess", headers=headers, json={"node_ids": [2]}).status_code == 422


@pytest.mark.parametrize("invalid", [
    {}, {"lessons": {"archived": LESSON}}, {"lessons": {"fifo": dict(LESSON, counter_examples=[])}},
    {"lessons": {"fifo": LESSON}},
    {"lessons": {"fifo": dict(lesson(5), counter_examples=["Missing examples"])}},
    {"lessons": {"fifo": dict(lesson(5), active_recall_drills=lesson(4)["active_recall_drills"] + [
        dict(DRILL, question_text="  PRACTICE  1? ")])}},
    {"lessons": {"fifo": dict(LESSON, active_recall_drills=[dict(DRILL, correct_answer="E")])}},
    {"lessons": {"fifo": dict(LESSON, active_recall_drills=[dict(DRILL, options_json=["a", " A ", "b", "c"])])}},
])
def test_bad_upstream_is_atomic(client, gap, invalid):
    with patch.object(AiService, "generate_micro_session", return_value=invalid):
        assert client.post(BASE, headers=gap).status_code == 502
    assert StudySession.query.count() == 0


def test_resume_v1_session_without_reordering(client, gap):
    begin(client, gap)
    session = StudySession.query.one()
    step = dict(session.lesson_content_json["steps"][0], **LESSON, user_answer="B")
    del step["drill_answers"]
    session.lesson_content_json = {"version": 1, "steps": [step], "reassessment_quiz_ids": []}
    db.session.commit()
    saved = client.get(SESSION, headers=gap).json["data"]["steps"][0]
    assert saved["user_answer"] == "B" and saved["current_drill_index"] == 0
    assert saved["active_recall_drills"][0]["options_json"] == DRILL["options_json"]
    response = client.patch(SESSION + "/progress", headers=gap, json={"step_index": 0, "user_answer": "A"})
    assert response.json["data"]["completed_steps"] == 1
    assert client.post(SESSION + "/complete", headers=gap).status_code == 200


def test_timeout_stale_snapshot_and_quota(client, gap):
    def changed(*args):
        assert not db.session().in_transaction()
        db.session.get(ConceptNode, 1).summary = "Changed"
        db.session.commit()
        return LESSONS

    client.application.config["DIAGNOSTIC_QUIZZES_PER_HOUR"] = 2
    with patch("app.services.ai_service.requests.post", side_effect=requests.Timeout):
        assert client.post(BASE, headers=gap).status_code == 504
    with patch.object(AiService, "generate_micro_session", side_effect=changed):
        assert client.post(BASE, headers=gap).json["code"] == "STUDY_SOURCE_CHANGED"
    assert client.post(BASE, headers=gap).status_code == 429
    assert StudySession.query.count() == 0


def test_reassessment_covers_long_plan_and_rolls_back(client, gap):
    for i in range(5):
        db.session.add(ConceptNode(subject_id=1, title=f"Topic {i}", canonical_key=f"topic_{i}",
                                   summary="Note", mastery_status="GAP", created_at=utc_now()))
    db.session.commit()
    keys = ["fifo", *(f"topic_{i}" for i in range(5))]
    lessons = {key: dict(LESSON, active_recall_drills=[dict(DRILL, question_text=f"Review {key}?")]) for key in keys}
    session = begin(client, gap, {"lessons": lessons}, 20)
    assert len(session["steps"]) == 6
    for i in range(6):
        assert client.patch(SESSION + "/progress", headers=gap,
                            json={"step_index": i, "user_answer": "A"}).status_code == 200
    assert client.post(SESSION + "/complete", headers=gap).status_code == 200

    def generate(config, payload):
        assert not db.session().in_transaction()
        nodes = payload["nodes"]
        return {"questions": [dict(MCQ if i == 0 else OPEN, canonical_key=nodes[i % len(nodes)]["canonical_key"],
                                   question_text=f"Review {i}") for i in range(payload["question_count"])]}

    url = SESSION + "/reassess"
    with patch.object(AiService, "generate_quiz", side_effect=lambda c, p: generate(c, p) if len(p["nodes"]) > 1 else {}):
        assert client.post(url, headers=gap).status_code == 502
    assert DiagnosticQuestion.query.count() == 0
    assert client.get(SESSION, headers=gap).json["data"]["reassessment_quiz_ids"] == []
    with patch.object(AiService, "generate_quiz", side_effect=generate):
        result = client.post(url, headers=gap)
    assert result.status_code == 201
    quizzes = result.json["data"]["quizzes"]
    assert [len(q["questions"]) for q in quizzes] == [5, 3]
    assert {item["node_id"] for q in quizzes for item in q["questions"]} == set(
        StudySession.query.one().target_node_ids_json)


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
def test_concurrent_reassessment_returns_same_quiz():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "JWT_SECRET_KEY": "t" * 40}, log_startup=False)
    uid = uuid4().hex
    with app.app_context():
        try:
            headers, path, node_id = seed(app, uid)
            node = db.session.get(ConceptNode, node_id)
            node.mastery_status = "GAP"
            db.session.commit()
            browser = app.test_client()
            with patch.object(AiService, "generate_micro_session", return_value=LESSONS):
                start = browser.post(path.replace("diagnostic-quizzes", "study-sessions"), headers=headers)
            assert start.status_code == 201
            route = "/api/v1/study-sessions/" + str(start.json["data"]["id"])
            for i, letter in enumerate("ABCDA"):
                assert browser.patch(route + "/progress", headers=headers,
                                     json={"step_index": 0, "drill_index": i, "user_answer": letter}).status_code == 200
            assert browser.post(route + "/complete", headers=headers).status_code == 200
            db.session.remove()
            barrier = Barrier(2)

            def generate(*args):
                assert not db.session().in_transaction()
                barrier.wait(timeout=10)
                return QUIZ

            def submit(_):
                return app.test_client().post(route + "/reassess", headers=headers)

            with patch.object(AiService, "generate_quiz", side_effect=generate), ThreadPoolExecutor(2) as workers:
                first, second = workers.map(submit, range(2))
            assert sorted([first.status_code, second.status_code]) == [200, 201]
            assert first.json["data"] == second.json["data"]
            assert DiagnosticQuestion.query.filter_by(node_id=node_id).count() == 3
        finally:
            db.session.rollback()
            db.session.execute(db.delete(User).where(User.id == uid))
            db.session.commit()
