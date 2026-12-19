import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
import requests
from jsonschema import Draft4Validator
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app import create_app
from app.extensions import db
from app.models.learning import ConceptNode, DiagnosticQuestion, DocumentConcept, DocumentScan, QuizAttempt, Subject
from app.models.user import User
from app.services.ai_service import AiService
from app.utils.datetime_utils import utc_now
from tests.test_graph import client, _create_user_headers
from tests.test_graph_contract import ENVELOPE, _json_schema

BASE = "/api/v1/subjects/{subject_id}/diagnostic-quizzes"
MCQ = {"canonical_key": "fifo", "question_type": "MCQ", "question_text": "First out of 1,2,3,4?",
       "difficulty": 1, "options_json": ["1", "2", "3", "4"], "correct_answer": "A", "explanation": "First in."}
OPEN = dict(MCQ, question_type="SOCRATIC_OPEN", question_text="Why FIFO?", options_json=None,
            correct_answer="First in first out")
PROBE = dict(OPEN, question_text="Which of X and Y comes out first, and why?")
QUIZ = {"questions": [MCQ, OPEN, dict(OPEN, question_text="Describe the order.")]}
GRADE = {"evidence": {"question_id": 1, "canonical_key": "fifo", "score": 100}, "is_correct": True,
         "ai_feedback": "First in.", "follow_up_question": None}


def mastery(score=100, status="MASTERED", count=1):
    return {"assessments": [{"canonical_key": "fifo", "evaluated_count": count, "assessment_score": score,
                             "suggested_status": status}]}


def seed(app, user_id):
    app.config.update(DIAGNOSTIC_FRAGILE_MIN=50, DIAGNOSTIC_MASTERED_MIN=80,
                      DIAGNOSTIC_QUIZZES_PER_HOUR=60, DIAGNOSTIC_ANSWERS_PER_HOUR=360)
    headers = _create_user_headers(app, user_id, f"{user_id}@example.com")
    now = utc_now()
    subject = Subject(user_id=user_id, name="Data structures", created_at=now, updated_at=now)
    db.session.add(subject)
    db.session.flush()
    nodes = [ConceptNode(subject_id=subject.id, title=key, canonical_key=key, summary="Stored note",
                         is_archived=key == "archived", created_at=now) for key in ("fifo", "lifo", "archived")]
    db.session.add_all(nodes)
    db.session.commit()
    return headers, BASE.format(subject_id=subject.id), nodes[0].id


@pytest.fixture
def course(client):
    with patch("app.services.ai_service.requests.post", side_effect=AssertionError("Unexpected request")):
        yield seed(client.application, "owner")


def generate(client, course):
    headers, url, node = course
    with patch.object(AiService, "generate_quiz", return_value=QUIZ):
        response = client.post(url, headers=headers, json={"node_ids": [node], "question_count": 3})
    assert response.status_code == 201, response.json
    return url + "/" + response.json["data"]["quiz_id"]


def mock_response(data):
    resp = requests.Response()
    resp.status_code = 200
    resp.json = lambda: {"data": data, "success": True, "message": "ok", "code": "SUCCESS", "errors": None, "meta": None}
    return resp


def test_round_trip_swagger_and_history(client, course):
    headers, url, node = course
    assert client.get("/apidocs/").status_code == 200
    spec = client.get("/apispec_1.json").json
    definitions = _json_schema(spec["definitions"])

    def check(method, path, payload=None, status=200):
        route = BASE + path.replace(quiz_id, "{quiz_id}") if path else BASE
        op = spec["paths"][route][method]
        assert op["security"] == [{"Bearer": []}]
        response = client.open(url + path, method=method.upper(), headers=headers, json=payload)
        assert response.status_code == status, response.json
        assert set(response.json) == ENVELOPE
        assert "correct_answer" not in response.text and "explanation" not in response.text
        schema = op["responses"][str(status)]["schema"]
        Draft4Validator({**schema, "definitions": definitions}).validate(response.json)
        return response.json["data"]

    with patch("app.services.ai_service.requests.post", side_effect=[
        mock_response(QUIZ), mock_response(GRADE), mock_response(mastery()),
    ]) as post:
        assert check("get", "") == []
        quiz = check("post", "", {"node_ids": [node], "question_count": 3}, 201)
        quiz_id = quiz["quiz_id"]
        path = "/" + quiz_id
        assert check("get", path) == quiz
        assert quiz["questions"][0]["attempt"] is None and quiz["created_at"].endswith("Z")
        payload = {"question_id": 1, "user_answer": " a "}
        answer = check("post", path + "/answers", payload, 201)
        assert answer["attempt"]["score"] == 100 and answer["mastery_score"] == 100
        assert answer["mastery_status"] == "MASTERED" and answer["coverage_percent"] == 50
        assert answer["attempt"]["timestamp"].endswith("Z")
        assert check("post", path + "/answers", payload) == answer
        assert check("get", path)["questions"][0]["attempt"] == answer["attempt"]
        assert check("get", "")[0]["answered_count"] == 1
        assert client.post(url + path + "/answers", headers=headers, json=dict(payload, user_answer="D")).status_code == 409
        assert [c.args[0].split("/")[-1] for c in post.call_args_list] == [
            "generate-diagnostic-quiz", "evaluate-answer", "assess-mastery"]
        for call in post.call_args_list:
            assert call.kwargs["headers"]["X-Internal-Key"] == "shared-internal-key"
            assert call.kwargs["allow_redirects"] is False
        assert post.call_args_list[0].kwargs["json"]["nodes"] == [
            {"canonical_key": "fifo", "title": "fifo", "summary": "Stored note", "formula_latex": None}]
        assert post.call_args_list[1].kwargs["json"]["question"] == MCQ
        assert post.call_args.kwargs["json"]["evidence"] == [GRADE["evidence"]]
    assert QuizAttempt.query.count() == 1
    assert db.session.get(ConceptNode, node + 1).mastery_status == "UNEXPLORED"
    assert db.session.get(Subject, 1).coverage_percent == 50


def test_partial_credit_probe_and_reassessment(client, course):
    headers, _, node = course
    path = generate(client, course)
    grade = dict(GRADE, evidence=dict(GRADE["evidence"], question_id=2, score=60), is_correct=False,
                 follow_up_question=PROBE, ai_feedback="Explain order")
    submit = {"question_id": 2, "user_answer": "Partial"}
    with patch.object(AiService, "evaluate_answer", return_value=grade), \
            patch.object(AiService, "assess_mastery", return_value=mastery(60, "FRAGILE")):
        response = client.post(path + "/answers", headers=headers, json=submit)
        assert response.status_code == 201, response.json
        data = response.json["data"]
        assert data["attempt"]["score"] == 60 and not data["attempt"]["is_correct"]
        probe = data["follow_up_question"]
        assert probe["parent_question_id"] == 2 and "correct_answer" not in probe
    assert client.post(path + "/answers", headers=headers, json=submit).json["data"] == data
    assert DiagnosticQuestion.query.count() == 4
    assert len(client.get(path, headers=headers).json["data"]["questions"]) == 4
    with patch.object(AiService, "evaluate_answer", return_value=dict(GRADE, evidence=dict(GRADE["evidence"], question_id=4))), \
            patch.object(AiService, "assess_mastery", return_value=mastery(80, count=2)) as assess:
        response = client.post(path + "/answers", headers=headers, json={"question_id": 4, "user_answer": "First in"})
        assert response.json["data"]["mastery_score"] == 80
        assert assess.call_args.args[1]["evidence"][0] == grade["evidence"]
    assert db.session.get(ConceptNode, node).mastery_status == "MASTERED"


def test_select_committed_scan_and_history_pages(client, course):
    headers, url, node = course
    scan = DocumentScan(subject_id=1, title="Intro", storage_key="fake", status="PREVIEW", created_at=utc_now())
    db.session.add(scan)
    db.session.flush()
    db.session.add(DocumentConcept(document_id=scan.id, node_id=node, source_summary="note", created_at=utc_now()))
    db.session.commit()
    payload = {"scan_id": scan.id, "question_count": 3}
    assert client.post(url, headers=headers, json=payload).status_code == 409
    scan.status = "COMPLETED"
    db.session.commit()
    with patch.object(AiService, "generate_quiz", return_value=QUIZ):
        assert client.post(url, headers=headers, json=payload).status_code == 201
    generate(client, course)
    response = client.get(url + "?limit=1&page=2", headers=headers)
    assert len(response.json["data"]) == 1
    assert response.json["meta"]["pagination"] == {"total_items": 2, "total_pages": 2, "limit": 1, "page": 2,
                                                    "has_previous": True, "has_next": False}


def test_access_and_scope(client, course):
    headers, url, node = course
    quiz = generate(client, course)
    other, other_url, other_node = seed(client.application, "other")
    for method, path in [("GET", url), ("POST", url), ("GET", quiz), ("POST", quiz + "/answers")]:
        body = {"node_ids": [node]} if path == url else {"question_id": 1, "user_answer": "A"}
        assert client.open(path, method=method, json=body).status_code == 401
        assert client.open(path, method=method, json=body, headers=other).status_code == 403
    assert client.get(quiz.replace(url, other_url), headers=other).status_code == 404
    for invalid in (other_node, node + 2, 987):
        assert client.post(url, headers=headers, json={"node_ids": [invalid]}).status_code == 404
    second = generate(client, course)
    body = {"question_id": 1, "user_answer": "A"}
    assert client.post(second + "/answers", headers=headers, json=body).status_code == 404
    db.session.get(ConceptNode, node).is_archived = True
    db.session.commit()
    assert client.post(quiz + "/answers", headers=headers, json=body).status_code == 409
    assert client.get(quiz, headers=headers).json["data"]["questions"][0]["is_archived"]


def test_request_validation_and_limits(client, course):
    headers, url, node = course
    assert client.post(url, headers=headers, data="{", content_type="application/json").status_code == 400
    assert client.post(url, headers=headers, data="invalid").status_code == 415
    for fields in ({"question_count": 2}, {"node_ids": [node, node]}, {"scan_id": 1}, {"node_ids": [True]},
                   {"question_types": []}, {"question_types": ["MCQ", "MCQ"]}, {"user_id": "owner"}):
        response = client.post(url, headers=headers, json={"node_ids": [node], **fields})
        assert response.status_code == 422 and response.json["errors"]
    assert client.get(url + "?limit=101", headers=headers).status_code == 422
    assert client.get(url + "?page=0", headers=headers).status_code == 422
    client.application.config["DIAGNOSTIC_QUIZZES_PER_HOUR"] = 1
    quiz = generate(client, course)
    response = client.post(url, headers=headers, json={"node_ids": [node]})
    assert response.status_code == 429 and int(response.headers["Retry-After"]) > 0
    for change in ({"user_answer": " "}, {"score": 100}, {"correct_answer": "A"}, {"user_answer": "Z"},
                   {"user_answer": "x" * 4001}, {"policy": {}}):
        response = client.post(quiz + "/answers", headers=headers, json={"question_id": 1, "user_answer": "A", **change})
        assert response.status_code == 422 and response.json["errors"]


@pytest.mark.parametrize("change", [{"canonical_key": "other"}, {"options_json": ["x"] * 4}, {"difficulty": 4},
                                   {"correct_answer": "Z"}, {"question_text": OPEN["question_text"]}])
def test_reject_bad_generation(client, course, change):
    headers, url, node = course
    with patch.object(AiService, "generate_quiz", return_value={"questions": [MCQ | change, OPEN, QUIZ["questions"][2]]}):
        response = client.post(url, headers=headers, json={"node_ids": [node], "question_count": 3})
    assert response.status_code == 502 and DiagnosticQuestion.query.count() == 0


def test_generation_rechecks_source_before_writing(client, course):
    headers, url, node = course

    def change_source(*args):
        db.session.get(ConceptNode, node).summary = "New material"
        db.session.commit()
        return QUIZ

    with patch.object(AiService, "generate_quiz", side_effect=change_source):
        response = client.post(url, headers=headers, json={"node_ids": [node], "question_count": 3})
    assert response.status_code == 409 and response.json["code"] == "DIAGNOSTIC_CHANGED"
    assert DiagnosticQuestion.query.count() == 0


def test_new_evidence_during_grading_requires_retry(client, course):
    headers, _, node = course
    url = generate(client, course) + "/answers"

    def concurrent_answer(*args):
        db.session.add(QuizAttempt(node_id=node, question_id=2, user_answer="partial", is_correct=False,
                                   timestamp=utc_now(), score=30))
        db.session.commit()
        return mastery()

    with patch.object(AiService, "evaluate_answer", return_value=GRADE), \
            patch.object(AiService, "assess_mastery", side_effect=concurrent_answer):
        response = client.post(url, headers=headers, json={"question_id": 1, "user_answer": "A"})
    assert response.status_code == 409 and response.json["code"] == "DIAGNOSTIC_CHANGED"
    assert QuizAttempt.query.one().question_id == 2


def test_gap_and_configurable_policy(client, course):
    headers, _, node = course
    url = generate(client, course) + "/answers"
    client.application.config.update(DIAGNOSTIC_FRAGILE_MIN=40, DIAGNOSTIC_MASTERED_MIN=90)
    wrong = dict(GRADE, evidence=dict(GRADE["evidence"], score=0), is_correct=False)
    with patch.object(AiService, "evaluate_answer", return_value=wrong), \
            patch.object(AiService, "assess_mastery", return_value=mastery(0, "GAP")) as assess:
        response = client.post(url, headers=headers, json={"question_id": 1, "user_answer": "B"})
    assert assess.call_args.args[1]["policy"] == {"fragile_min": 40, "mastered_min": 90}
    assert response.json["data"]["mastery_status"] == "GAP"
    assert db.session.get(ConceptNode, node).mastery_score == 0


def test_evaluation_failure_is_atomic(client, course):
    headers, _, node = course
    url = generate(client, course) + "/answers"
    payload = {"question_id": 1, "user_answer": "A"}
    with patch("app.services.ai_service.requests.post", side_effect=requests.Timeout):
        assert client.post(url, headers=headers, json=payload).status_code == 504
    for invalid in (dict(GRADE, evidence=dict(GRADE["evidence"], question_id=2)),
                    dict(GRADE, is_correct=False), dict(GRADE, follow_up_question=PROBE)):
        with patch.object(AiService, "evaluate_answer", return_value=invalid):
            assert client.post(url, headers=headers, json=payload).status_code == 502
    with patch.object(AiService, "evaluate_answer", return_value=GRADE):
        with patch.object(AiService, "assess_mastery", return_value=mastery(0, "GAP")):
            assert client.post(url, headers=headers, json=payload).status_code == 502
        with patch.object(AiService, "assess_mastery", return_value=mastery()), \
                patch("app.repositories.diagnostic_repository.coverage_counts", side_effect=SQLAlchemyError()):
            assert client.post(url, headers=headers, json=payload).status_code == 503
    assert QuizAttempt.query.count() == 0 and db.session.get(ConceptNode, node).mastery_status == "UNEXPLORED"
    assert db.session.get(Subject, 1).coverage_percent == 0


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
def test_concurrent_duplicate_answers_postgres():
    uid = uuid4().hex
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "JWT_SECRET_KEY": "t" * 40}, log_startup=False)
    with app.app_context():
        try:
            course = seed(app, uid)
            headers, _, node = course
            path = generate(app.test_client(), course)
            qid = app.test_client().get(path, headers=headers).json["data"]["questions"][0]["question_id"]
            db.session.remove()
            barrier = Barrier(2)

            def assess(*args):
                barrier.wait(timeout=10)
                return mastery()

            def answer(_):
                return app.test_client().post(path + "/answers", headers=headers,
                                              json={"question_id": qid, "user_answer": "A"}).status_code

            with patch.object(AiService, "evaluate_answer", return_value=dict(GRADE, evidence=dict(GRADE["evidence"], question_id=qid))), \
                    patch.object(AiService, "assess_mastery", side_effect=assess), ThreadPoolExecutor(2) as workers:
                assert sorted(workers.map(answer, range(2))) == [200, 201]
            attempt = QuizAttempt.query.filter_by(question_id=qid).one()
            attempt.score = 50
            with pytest.raises(IntegrityError):
                db.session.flush()
            db.session.rollback()
        finally:
            db.session.rollback()
            db.session.execute(db.delete(User).where(User.id == uid))
            db.session.commit()
