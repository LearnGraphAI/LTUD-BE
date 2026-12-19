import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from jsonschema import Draft4Validator
from sqlalchemy.exc import SQLAlchemyError

from app import create_app
from app.extensions import db
from app.models.learning import ConceptEdge, ConceptNode, DiagnosticQuestion, QuizAttempt
from app.models.user import User
from app.services.ai_service import AiService
from app.services.learning_graph import allocate_minutes
from app.utils.datetime_utils import utc_now
from tests.test_diagnostics import GRADE, MCQ, course, generate, mastery, mock_response, seed
from tests.test_graph import _create_user_headers, client
from tests.test_graph_contract import ENVELOPE, _json_schema

SUBJECT = "/api/v1/subjects/1"
ROOT = SUBJECT + "/quiz-attempts/1/root-cause"
PATH = SUBJECT + "/learning-path"
GAPS = SUBJECT + "/knowledge-gaps"
ANALYSIS = {"analysis": "Check the foundations", "hypotheses": [
    {"canonical_key": key, "reason": "Test " + key} for key in ("lifo", "base")]}
BATCH = {"questions": [dict(MCQ, canonical_key=key, question_text="What is " + key + "?")
                       for key in ("base", "lifo")]}


def edge(source, target, kind="PREREQUISITE"):
    db.session.add(ConceptEdge(subject_id=1, source_node_id=source, target_node_id=target, relation_type=kind))


def answer(client, headers, url, qid, key, correct=False):
    score, status = (100, "MASTERED") if correct else (0, "GAP")
    grade = dict(GRADE, is_correct=correct, evidence={"question_id": qid, "canonical_key": key, "score": score})
    assessment = mastery(score, status)
    assessment["assessments"][0]["canonical_key"] = key
    with patch.object(AiService, "evaluate_answer", return_value=grade), patch.object(
            AiService, "assess_mastery", return_value=assessment):
        return client.post(url, headers=headers, json={"question_id": qid, "user_answer": "A" if correct else "B"})


@pytest.fixture
def mistake(client, course):
    headers, _, _ = course
    url = generate(client, course) + "/answers"
    assert answer(client, headers, url, 1, "fifo").status_code == 201
    for key in ("base", "mastered", "downstream", "related", "other"):
        db.session.add(ConceptNode(subject_id=1, canonical_key=key, title=key, summary="note", created_at=utc_now()))
    db.session.flush()
    for key, status, score in [(5, "MASTERED", 90), (8, "FRAGILE", 55)]:
        node = db.session.get(ConceptNode, key)
        node.mastery_status, node.mastery_score = status, score
    edge(4, 2)
    edge(2, 1)
    edge(5, 1)
    edge(3, 1)
    edge(1, 6)
    edge(7, 1, "RELATED")
    db.session.commit()
    return headers, url


def analyze(client, headers):
    with patch("app.services.ai_service.requests.post", side_effect=[
            mock_response(ANALYSIS), mock_response(BATCH)]) as post:
        response = client.post(ROOT, headers=headers)
    assert response.status_code == 200, response.json
    calls = post.call_args_list
    assert [c.args[0].split("/")[-1] for c in calls] == ["analyze-mistake", "generate-probe-question"]
    assert [(item["canonical_key"], item["distance"]) for item in calls[0].kwargs["json"]["candidates"]] == [
        ("lifo", 1), ("base", 2)]
    assert set(calls[1].kwargs["json"]) == {"targets"}
    assert "correct_answer" not in response.text and "explanation" not in response.text
    return response


@pytest.mark.parametrize("order", [(4, 5), (5, 4)])
def test_verify_deepest_and_plan(client, mistake, order):
    headers, url = mistake
    assert client.get(ROOT, headers=headers).status_code == 404
    response = analyze(client, headers)
    spec = client.get("/apispec_1.json").json
    definitions = _json_schema(spec["definitions"])

    def check(path, method="get", resp=None):
        template = path.replace("/subjects/1", "/subjects/{subject_id}").replace("/quiz-attempts/1", "/quiz-attempts/{attempt_id}")
        op = spec["paths"][template][method]
        assert op["security"] == [{"Bearer": []}]
        result = resp or client.get(path, headers=headers)
        assert result.status_code == 200 and set(result.json) == ENVELOPE
        Draft4Validator({**op["responses"]["200"]["schema"], "definitions": definitions}).validate(result.json)
        return result.json["data"]

    data = check(ROOT, "post", response)
    assert data["status"] == "PENDING" and data["root_cause_node_id"] is None
    assert client.post(ROOT, headers=headers, json={}).json["data"] == data == check(ROOT)
    assert [item["question"]["node_id"] for item in data["probes"]] == [2, 4]
    assert [step["action"] for step in check(PATH)["steps"]][:2] == ["CHECK_PREREQUISITE"] * 2
    assert [step["node_id"] for step in check(GAPS)["gaps"]] == [1, 8]
    for qid in order:
        key = "base" if qid == 5 else "lifo"
        assert answer(client, headers, url, qid, key).status_code == 201
        assert answer(client, headers, url, qid, key).status_code == 200
    assert QuizAttempt.query.count() == 3
    assert check(ROOT)["root_cause_node_id"] == 4
    assert check(ROOT)["status"] == "CONFIRMED"
    steps = check(PATH)["steps"]
    assert [s["node_id"] for s in steps] == [4, 2, 1, 8]
    assert steps[0]["is_root_cause"] and sum(s["minutes"] for s in steps) == 15
    assert check(GAPS)["gaps"][0]["is_root_cause"]
    base = db.session.get(ConceptNode, 4)
    base.mastery_status, base.mastery_score = "MASTERED", 95
    db.session.commit()
    assert [s["node_id"] for s in check(PATH)["steps"]] == [2, 1, 8]
    assert check(ROOT)["root_cause_node_id"] == 4


def test_verify_all_correct(client, mistake):
    headers, url = mistake
    analyze(client, headers)
    for qid, key in [(4, "lifo"), (5, "base")]:
        assert answer(client, headers, url, qid, key, True).status_code == 201
    result = client.get(ROOT, headers=headers).json["data"]
    assert result["status"] == "RULED_OUT" and result["root_cause_node_id"] is None
    assert [step["node_id"] for step in client.get(PATH, headers=headers).json["data"]["steps"]] == [1, 8]


def test_root_priority_requires_active_dependency(client, mistake):
    headers, url = mistake
    analyze(client, headers)
    assert answer(client, headers, url, 5, "base").status_code == 201
    base = db.session.get(ConceptNode, 4)
    base.mastery_status, base.mastery_score = "FRAGILE", 70
    db.session.commit()
    assert client.get(GAPS, headers=headers).json["data"]["gaps"][0]["node_id"] == 4
    db.session.delete(ConceptEdge.query.filter_by(source_node_id=4).one())
    db.session.commit()
    gaps = client.get(GAPS, headers=headers).json["data"]["gaps"]
    assert all(not item["is_root_cause"] for item in gaps)
    assert [item["node_id"] for item in gaps] == [1, 8, 4]


def test_rule_out_and_stale_probe(client, mistake):
    headers, url = mistake
    analyze(client, headers)
    assert answer(client, headers, url, 4, "lifo", True).status_code == 201
    assert client.get(ROOT, headers=headers).json["data"]["probes"][0]["status"] == "RULED_OUT"
    db.session.delete(ConceptEdge.query.filter_by(source_node_id=4).one())
    db.session.commit()
    assert answer(client, headers, url, 5, "base").status_code == 409
    result = client.get(ROOT, headers=headers).json["data"]
    assert result["status"] == "INCONCLUSIVE" and result["root_cause_node_id"] is None
    assert QuizAttempt.query.count() == 2


def test_no_evidence_or_correct(client, course):
    headers, _, _ = course
    assert client.get(PATH, headers=headers).json["data"]["steps"] == []
    url = generate(client, course) + "/answers"
    assert answer(client, headers, url, 1, "fifo", True).status_code == 201
    assert client.post(ROOT, headers=headers).status_code == 409
    url = generate(client, course) + "/answers"
    grade = dict(GRADE, is_correct=False, evidence=dict(GRADE["evidence"], question_id=4, score=0))
    with patch.object(AiService, "evaluate_answer", return_value=grade), patch.object(
            AiService, "assess_mastery", return_value=mastery(50, "FRAGILE", 2)):
        assert client.post(url, headers=headers, json={"question_id": 4, "user_answer": "B"}).status_code == 201
    data = client.post(ROOT.replace("attempts/1", "attempts/2"), headers=headers).json["data"]
    assert data["status"] == "NO_EVIDENCE" and data["probes"] == []


def test_unauthorized_invalid_and_cycle(client, mistake):
    headers, _ = mistake
    other = _create_user_headers(client.application, "other", "other@example.com")
    for call, path in [(client.get, PATH), (client.get, GAPS), (client.get, ROOT), (client.post, ROOT)]:
        assert call(path).status_code == 401
        assert call(path, headers=other).status_code == 403
        assert call(path.replace("subjects/1", "subjects/99"), headers=headers).status_code == 404
    assert client.post(ROOT, headers=headers, json={"root_cause_node_id": 4}).status_code == 422
    for query in ("duration_minutes=0", "duration_minutes=10&duration_minutes=20", "owner=other"):
        assert client.get(PATH + "?" + query, headers=headers).status_code == 422
    assert client.get(PATH + "?duration_minutes=20", headers=headers).json["data"]["allocated_minutes"] == 20
    edge(1, 4)
    db.session.commit()
    assert client.get(PATH, headers=headers).json["code"] == "PREREQUISITE_CYCLE"


def test_validation_and_transaction_failures(client, mistake):
    headers, url = mistake
    for invalid in ([{"reason": "foreign", "canonical_key": "related"}], ANALYSIS["hypotheses"][:1] * 2):
        with patch.object(AiService, "analyze_mistake", return_value=dict(ANALYSIS, hypotheses=invalid)):
            assert client.post(ROOT, headers=headers).status_code == 502
    with patch.object(AiService, "analyze_mistake", return_value=ANALYSIS), patch.object(
            AiService, "generate_probes", return_value={"questions": [MCQ]}):
        assert client.post(ROOT, headers=headers).status_code == 502
    assert DiagnosticQuestion.query.count() == 3 and QuizAttempt.query.one().mistake_analysis is None
    analyze(client, headers)
    with patch("app.repositories.diagnostic_repository.coverage_counts", side_effect=SQLAlchemyError()):
        assert answer(client, headers, url, 4, "lifo").status_code == 503
    assert QuizAttempt.query.one().root_cause_node_id is None


def test_stale_snapshot(client, mistake):
    headers, _ = mistake

    def remove_edge(*args):
        db.session.delete(ConceptEdge.query.filter_by(source_node_id=4).one())
        db.session.commit()
        return BATCH

    with patch.object(AiService, "analyze_mistake", return_value=ANALYSIS), patch.object(
            AiService, "generate_probes", side_effect=remove_edge):
        assert client.post(ROOT, headers=headers).status_code == 409
    assert DiagnosticQuestion.query.count() == 3 and QuizAttempt.query.one().mistake_analysis is None


@pytest.mark.parametrize("budget", [10, 15, 20])
def test_bounded_plan(budget):
    for count in range(15):
        steps = [{"action": "REVIEW", "node_id": i, "mastery_score": i * 5} for i in range(count)]
        result = allocate_minutes(steps, budget)
        chosen = result["steps"]
        assert len(chosen) + result["remaining_count"] == count
        assert sum(step["minutes"] for step in chosen) == (budget if count else 0)
        assert all(step["minutes"] >= 2 for step in chosen)
        assert [step["node_id"] for step in chosen] == list(range(min(budget // 2, count)))


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
def test_concurrent_analysis_postgres():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "JWT_SECRET_KEY": "t" * 40}, log_startup=False)
    uid = uuid4().hex
    with app.app_context():
        try:
            data = seed(app, uid)
            headers, base, node = data
            browser = app.test_client()
            url = generate(browser, data)
            qid = browser.get(url, headers=headers).json["data"]["questions"][0]["question_id"]
            source = db.session.get(ConceptNode, node)
            sid = source.subject_id
            prerequisite = ConceptNode.query.filter_by(subject_id=sid, canonical_key="lifo").one()
            db.session.add(ConceptEdge(subject_id=sid, source_node_id=prerequisite.id, target_node_id=node))
            db.session.commit()
            attempt_id = answer(browser, headers, url + "/answers", qid, "fifo").json["data"]["attempt"]["attempt_id"]
            route = base.rsplit("/", 1)[0] + f"/quiz-attempts/{attempt_id}/root-cause"
            db.session.remove()
            barrier = Barrier(2)

            def generate_probe(*args):
                assert not db.session().in_transaction()
                barrier.wait(timeout=10)
                return {"questions": [BATCH["questions"][1]]}

            def post(_):
                response = app.test_client().post(route, headers=headers)
                assert response.status_code == 200
                return response.json["data"]

            proposal = dict(ANALYSIS, hypotheses=ANALYSIS["hypotheses"][:1])
            with patch.object(AiService, "analyze_mistake", return_value=proposal), patch.object(
                    AiService, "generate_probes", side_effect=generate_probe), ThreadPoolExecutor(2) as workers:
                first, second = workers.map(post, range(2))
            assert first == second and first["status"] == "PENDING"
            assert DiagnosticQuestion.query.filter_by(probe_for_question_id=qid).count() == 1
        finally:
            db.session.rollback()
            db.session.execute(db.delete(User).where(User.id == uid))
            db.session.commit()
