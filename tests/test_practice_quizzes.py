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
from app.models.learning import ConceptNode, DocumentConcept, DocumentScan, QuizAttempt, QuizSession, Subject
from app.models.user import User
from app.services.ai_service import AiService
from app.utils.datetime_utils import utc_now
from tests.test_diagnostics import MCQ, OPEN, course, seed
from tests.test_graph import client
from tests.test_graph_contract import ENVELOPE, _json_schema
from tests.test_learning import edge

BASE = "/api/v1/subjects/1/quizzes"
CONFIG = {"source_type": "CONCEPT", "node_ids": [1], "difficulty": 1}


def generate(config, payload):
    nodes = payload["nodes"]
    assert payload["require_standalone"] is True
    return {"standalone_checked": True,
            "questions": [dict(MCQ if i % 2 == 0 else OPEN, difficulty=payload["difficulty"],
                               canonical_key=nodes[i % len(nodes)]["canonical_key"], question_text=f"Question {i}")
                          for i in range(payload["question_count"])]}


def grade(config, payload):
    assert payload["include_follow_up"] is False
    score = {"A": 100, "B": 0, "partial": 60}[payload["user_answer"]]
    details = {}
    if payload["question"]["question_type"] == "SOCRATIC_OPEN":
        assert payload["include_feedback_details"] is True
        details = {"strengths": ["Đúng nguyên lý FIFO."] if score else [],
                   "missing_points": ["Chưa giải thích thứ tự."] if score < 100 else []}
    return {**details, "evidence": {"score": score, "question_id": payload["question_id"],
                         "canonical_key": payload["question"]["canonical_key"]},
            "ai_feedback": "Test", "is_correct": score == 100, "follow_up_question": None}


def assess(config, payload):
    evidence = payload["evidence"]
    count = len(evidence)
    assert len({i["question_id"] for i in evidence}) == count
    assert payload["policy"]["min_gap_evidence"] == 2
    score = (sum(i["score"] for i in evidence) + count // 2) // count
    status = "MASTERED" if score >= 80 else "FRAGILE" if score >= 50 or count < 2 else "GAP"
    return {"assessments": [{"canonical_key": evidence[0]["canonical_key"], "evaluated_count": count,
                             "assessment_score": score, "suggested_status": status}]}


@pytest.fixture
def api(client, course):
    headers = course[0]
    spec = client.get("/apispec_1.json").json
    definitions = _json_schema(spec["definitions"])

    def call(method, path="", body=None, status=200):
        result = client.open(BASE + path, method=method, json=body, headers=headers)
        assert result.status_code == status, result.json
        assert set(result.json) == ENVELOPE
        if status < 300:
            segments = path.split("?")[0].split("/")
            if len(segments) > 1:
                segments[1] = "{quiz_id}"
            if len(segments) > 3:
                segments[3] = "{session_id}"
            op = spec["paths"]["/api/v1/subjects/{subject_id}/quizzes" + "/".join(segments)][method.lower()]
            assert op["security"] == [{"Bearer": []}]
            schema = op["responses"][str(status)]["schema"]
            Draft4Validator({**schema, "definitions": definitions}).validate(result.json)
        return result.json["data"]

    with patch.object(AiService, "generate_quiz", side_effect=generate), \
            patch.object(AiService, "evaluate_answer", side_effect=grade), \
            patch.object(AiService, "assess_mastery", side_effect=assess):
        yield call


def test_retake_and_history(api, client, course):
    paper = api("POST", "", CONFIG, 201)
    path = "/" + paper["quiz_id"]
    assert api("GET", path) == paper
    assert api("GET", "?status=NOT_STARTED")[0]["answered_count"] == 0
    assert client.get(course[1]+path, headers=course[0]).status_code == 404
    assert client.get(course[1], headers=course[0]).json["data"] == []
    sessions = path + "/sessions"
    first = api("POST", sessions, status=201)
    assert api("POST", sessions) == first
    api("POST", sessions + "/1/complete", status=409)
    answer = {"question_id": 1, "user_answer": "B"}
    result = api("POST", sessions + "/1/answers", answer, 201)
    assert result["correct_answer"] == "A" and result["mastery_status"] == "FRAGILE"
    assert api("POST", sessions + "/1/answers", answer) == result
    api("POST", sessions + "/1/answers", dict(answer, user_answer="A"), 409)
    api("POST", sessions + "/1/answers", {"question_id": 2, "user_answer": "partial"}, 201)
    assert api("GET", "?status=IN_PROGRESS")[0]["answered_count"] == 2
    final = api("POST", sessions + "/1/complete")
    assert final["totals"] == {"correct": 0, "partial": 1, "incorrect": 1, "unanswered": 3}
    assert final["session"]["score"] == 1.2 and len(final["questions"]) == 5
    assert final["mastery"][0]["after"] == 30 and final["mastery"][0]["status_after"] == "GAP"
    api("POST", sessions + "/1/answers", dict(answer, question_id=3), 409)
    with patch.object(AiService, "generate_quiz", side_effect=AssertionError):
        second = api("POST", sessions, status=201)
    assert second["questions"] == paper["questions"]
    assert "correct_answer" not in str(second) and second["mastery"][0]["before"] == 30
    with patch.object(AiService, "assess_mastery", side_effect=assess) as assessment:
        api("POST", sessions + "/2/answers", dict(answer, user_answer="A"), 201)
        assert len(assessment.call_args.args[1]["evidence"]) == 2
    latest = api("POST", sessions + "/2/complete")
    assert latest["mastery"][0]["after"] == 80
    assert api("GET", sessions + "/1") == api("POST", sessions + "/1/complete") == final
    assert api("GET", path) == latest
    assert api("GET", sessions) == [latest["session"], final["session"]]
    assert api("GET", sessions + "?page=2&limit=1") == [final["session"]]
    summary = api("GET", "?status=COMPLETED")[0]
    assert summary["best_score"] == 2 and summary["change_from_first"] == 0.8
    assert summary["answered_count"] == 1 and summary["session_count"] == 2
    assert api("PATCH", path, {"title": " Quiz "})["title"] == "Quiz"
    api("DELETE", path)
    assert api("GET") == [] and QuizAttempt.query.count() == 3
    api("GET", path, status=404)
    api("POST", sessions, status=404)
    api("POST", sessions + "/2/answers", answer, 404)


def test_sources_and_limits(api, client, course):
    for change in ({"node_ids": [1, 1]}, {"source_type": "SUBJECT"}, {"difficulty": 4},
                   {"question_count": 6}, {"question_types": []}, {"source_type": "DOCUMENT"}):
        api("POST", "", {**CONFIG, **change}, 422)
    api("POST", "", {"source_type": "KNOWLEDGE_GAPS"}, 422)
    api("POST", "", dict(CONFIG, node_ids=[3]), 404)
    api("GET", "?status=INVALID", status=422)
    api("GET", "?limit=1&limit=2", status=422)
    subject = api("POST", "", {"source_type": "SUBJECT", "question_count": 10}, 201)
    assert len(subject["questions"]) == 10 and {q["node_id"] for q in subject["questions"]} == {1, 2}
    db.session.get(ConceptNode, 1).mastery_status = "GAP"
    scan = DocumentScan(subject_id=1, title="FIFO", storage_key="fake", status="COMPLETED",
                        extracted_markdown="First out", created_at=utc_now())
    db.session.add(scan)
    db.session.flush()
    db.session.add(DocumentConcept(document_id=scan.id, node_id=1, source_summary="local", created_at=utc_now()))
    db.session.commit()
    with patch.object(AiService, "generate_quiz", side_effect=generate) as gen:
        api("POST", "", {"source_type": "DOCUMENT", "scan_id": scan.id}, 201)
        source = gen.call_args.args[1]
        assert source["extracted_markdown"] == "First out" and source["nodes"][0]["summary"] == "local"
        gaps = api("POST", "", {"source_type": "KNOWLEDGE_GAPS"}, 201)
        assert {q["node_id"] for q in gaps["questions"]} == {1}
    other = seed(client.application, "someone")[0]
    assert client.get(BASE).status_code == 401
    assert client.post(BASE + "/" + gaps["quiz_id"] + "/sessions", headers=other).status_code == 403


def test_session_boundaries_and_rollback(api):
    one, two = ["/" + api("POST", "", CONFIG, 201)["quiz_id"] + "/sessions" for _ in range(2)]
    for path in (one, two):
        api("POST", path, status=201)
    answer = {"question_id": 1, "user_answer": "A"}
    api("POST", one + "/2/answers", answer, 404)
    api("POST", two + "/2/answers", answer, 404)
    api("GET", one + "/2", status=404)
    with patch("app.repositories.diagnostic_repository.coverage_counts", side_effect=SQLAlchemyError()):
        api("POST", one + "/1/answers", answer, 503)
    assert QuizAttempt.query.count() == 0
    assert api("GET", one + "/1")["mastery"][0]["after"] == 0


def test_root_cause_probes_are_per_session_and_outside_score(api, client, course):
    edge(2, 1)
    db.session.commit()
    path = "/" + api("POST", "", CONFIG, 201)["quiz_id"] + "/sessions"
    probes = []
    for number in (1, 2):
        api("POST", path, status=201)
        run = f"{path}/{number}"
        result = api("POST", run + "/answers", {"question_id": 1, "user_answer": "B"}, 201)
        final = api("POST", run + "/complete")
        attempt_id = result["attempt"]["attempt_id"]
        root = f"/api/v1/subjects/1/quiz-attempts/{attempt_id}/root-cause"
        with patch.object(AiService, "analyze_mistake", return_value={
                "analysis": "Check LIFO", "hypotheses": [{"canonical_key": "lifo", "reason": "Test"}]}), \
                patch.object(AiService, "generate_probes", return_value={
                    "questions": [dict(MCQ, canonical_key="lifo", question_text="LIFO?")]}):
            response = client.post(root, headers=course[0])
            assert response.status_code == 200, response.json
            probe = response.json["data"]["probes"][0]["question"]["question_id"]
        if probes:
            api("POST", run + "/answers", {"question_id": probes[0], "user_answer": "B"}, 404)
        probes.append(probe)
        api("POST", run + "/answers", {"question_id": probe, "user_answer": "B"}, 201)
        assert api("GET", run) == final
        assert client.get(root, headers=course[0]).json["data"]["status"] == "CONFIRMED"
    assert len(set(probes)) == 2
    row = api("GET")[0]
    assert (row["mcq_count"], row["open_count"], row["answered_count"]) == (3, 2, 1)


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
def test_concurrent_start_answer_and_retake_postgres():
    uid = uuid4().hex
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "JWT_SECRET_KEY": "t" * 40}, log_startup=False)
    with app.app_context():
        try:
            headers, legacy, node = seed(app, uid)
            base = legacy.replace("diagnostic-quizzes", "quizzes")
            with patch.object(AiService, "generate_quiz", side_effect=generate):
                response = app.test_client().post(base, headers=headers, json=dict(CONFIG, node_ids=[node]))
            assert response.status_code == 201, response.json
            paper = response.json["data"]
            path = base + "/" + paper["quiz_id"] + "/sessions"
            question = paper["questions"][0]["question_id"]
            db.session.remove()

            def twice(url, body=None):
                barrier = Barrier(2)

                def post(_):
                    barrier.wait(timeout=15)
                    return app.test_client().post(url, headers=headers, json=body)

                with ThreadPoolExecutor(2) as workers:
                    results = list(workers.map(post, range(2)))
                assert sorted(r.status_code for r in results) == [200, 201], [r.json for r in results]
                return results[0].json["data"]

            for number in (1, 2):
                session = twice(path)["session"]
                assert session["number"] == number
                run = path + "/" + str(session["session_id"])
                with patch.object(AiService, "evaluate_answer", side_effect=grade), \
                        patch.object(AiService, "assess_mastery", side_effect=assess):
                    twice(run + "/answers", {"question_id": question, "user_answer": "A"})
                    essay = paper["questions"][1]["question_id"]
                    details = twice(run + "/answers", {"question_id": essay, "user_answer": "partial"})
                    assert details["attempt"]["missing_points"] == ["Chưa giải thích thứ tự."]
                assert app.test_client().post(run + "/complete", headers=headers).status_code == 200
            assert QuizSession.query.filter_by(quiz_id=paper["quiz_id"]).count() == 2
            assert QuizAttempt.query.filter_by(question_id=question).count() == 2
            row = app.test_client().get(base, headers=headers).json["data"][0]
            assert row["best_score"] == 3.2 and row["completed_session_count"] == 2
            assert app.test_client().get("/api/v1/quizzes?status=COMPLETED", headers=headers).json["data"] == [row]
            assert QuizAttempt.query.filter_by(question_id=essay).first().feedback_details["strengths"]
        finally:
            db.session.rollback()
            db.session.execute(db.delete(User).where(User.id == uid))
            db.session.commit()


@pytest.mark.parametrize("marker", [None, False, 1, "true", True])
def test_reject_unreviewed_or_explicitly_dependent_paper(api, marker):
    payload = {"nodes": [{"canonical_key": "fifo"}], "question_count": 5,
               "difficulty": 1, "require_standalone": True}
    reply = generate({}, payload)
    if marker is None:
        del reply["standalone_checked"]
    else:
        reply["standalone_checked"] = marker
    if marker is True:
        reply["questions"][1]["question_text"] = "Dựa vào câu hỏi trước, kết quả là gì?"
    with patch.object(AiService, "generate_quiz", return_value=reply):
        api("POST", "", CONFIG, 502)
    assert api("GET") == []


def test_global_library_scopes_paging_and_active_retake(api, client, course):
    headers = course[0]
    url = "/api/v1/quizzes"
    db.session.get(Subject, 1).code = "CS202"
    other = Subject(name="Statistics", code="MATH204", user_id="owner", created_at=utc_now(), updated_at=utc_now())
    db.session.add(other)
    db.session.flush()
    db.session.add(ConceptNode(subject_id=other.id, canonical_key="mean", title="Mean", summary="Sum / N",
                               created_at=utc_now()))
    db.session.commit()
    first = api("POST", "", CONFIG, 201)
    path = "/" + first["quiz_id"] + "/sessions"
    api("POST", path, status=201)
    api("POST", path + "/1/answers", {"question_id": 1, "user_answer": "A"}, 201)
    api("POST", path + "/1/complete")
    api("POST", path, status=201)
    assert client.post("/api/v1/subjects/2/quizzes", headers=headers,
                       json={"source_type": "SUBJECT"}).status_code == 201
    stranger, _, node = seed(client.application, "stranger")
    assert client.post("/api/v1/subjects/3/quizzes", headers=stranger,
                       json=dict(CONFIG, node_ids=[node])).status_code == 201

    spec = client.get("/apispec_1.json").json
    op = spec["paths"][url]["get"]
    assert op["security"] == [{"Bearer": []}]
    assert all(p["in"] == "query" for p in op["parameters"])
    assert client.get(url).status_code == 401
    assert client.get(url+"?subject_id=1", headers=stranger).status_code == 403
    assert client.get(url+"?subject_id=9999", headers=headers).status_code == 404
    for query in ("subject_id=0", "subject_id=1&subject_id=2", "subject_id=x", "user_id=owner", "status=INVALID"):
        assert client.get(url+"?"+query, headers=headers).status_code == 422
    listing = client.get(url, headers=headers).json
    schema = op["responses"]["200"]["schema"]
    Draft4Validator({**schema, "definitions": _json_schema(spec["definitions"])}).validate(listing)
    assert listing["meta"]["pagination"]["total_items"] == 2
    assert [r["subject_code"] for r in listing["data"]] == ["MATH204", "CS202"]
    latest = listing["data"][1]
    assert latest["subject_name"] == first["subject_name"] == "Data structures"
    assert latest["session_count"] == 2 and latest["completed_session_count"] == 1
    assert latest["status"] == "IN_PROGRESS" and latest["answered_count"] == 0
    assert (latest["mcq_count"], latest["open_count"]) == (3, 2)
    assert client.get(url+"?limit=1&page=2", headers=headers).json["data"] == [latest]
    assert client.get(url+"?subject_id=1&status=IN_PROGRESS", headers=headers).json["data"] == api("GET") == [latest]
    api("DELETE", "/"+first["quiz_id"])
    assert len(client.get(url, headers=headers).json["data"]) == 1


def test_question_documents_are_related_completed_and_scoped(api):
    for status, name in (("COMPLETED", "A"), ("COMPLETED", "B"), ("PREVIEW", "C")):
        scan = DocumentScan(subject_id=1, title=name, storage_key=name, status=status, created_at=utc_now())
        db.session.add(scan)
        db.session.flush()
        db.session.add(DocumentConcept(document_id=scan.id, node_id=1, source_summary=name, created_at=utc_now()))
    db.session.commit()
    linked = [{"scan_id": 1, "title": "A"}, {"scan_id": 2, "title": "B"}]
    paper = api("POST", "", CONFIG, 201)
    assert all(q["source_documents"] == linked for q in paper["questions"])
    doc = api("POST", "", {"source_type": "DOCUMENT", "scan_id": 2}, 201)
    assert all(q["source_documents"] == linked[1:] for q in doc["questions"])
    empty = api("POST", "", dict(CONFIG, node_ids=[2]), 201)
    assert all(q["source_documents"] == [] for q in empty["questions"])


def test_feedback_and_distinct_evidence_frozen_per_run(api):
    path = "/" + api("POST", "", CONFIG, 201)["quiz_id"] + "/sessions"
    first = api("POST", path, status=201)
    assert first["mastery"][0]["evidence_count"] == 0
    body = {"question_id": 2, "user_answer": "partial"}
    posted = api("POST", path+"/1/answers", body, 201)
    attempt = posted["attempt"]
    assert attempt["strengths"] == ["Đúng nguyên lý FIFO."]
    assert attempt["missing_points"] == ["Chưa giải thích thứ tự."]
    assert QuizAttempt.query.one().feedback_details["strengths"] == attempt["strengths"]
    assert api("POST", path+"/1/answers", body) == posted
    original = api("POST", path+"/1/complete")
    assert original["questions"][1]["attempt"] == attempt
    assert original["mastery"][0]["evidence_count"] == 1
    assert original["mastery"][0]["has_sufficient_evidence"] is False
    assert api("POST", path, status=201)["mastery"][0]["evidence_count"] == 1
    new = api("POST", path+"/2/answers", dict(body, user_answer="A"), 201)
    assert new["attempt"]["missing_points"] == []
    assert api("GET", path+"/2")["mastery"][0]["evidence_count"] == 1
    api("POST", path+"/2/answers", {"question_id": 1, "user_answer": "A"}, 201)
    completed = api("POST", path+"/2/complete")
    assert completed["mastery"][0]["evidence_count"] == 2
    assert completed["mastery"][0]["has_sufficient_evidence"] is True
    assert api("GET", path+"/1") == original
    old = db.session.get(QuizSession, 1)
    old.mastery_snapshot = [{k: v for k, v in item.items() if k not in ("evidence_count", "has_sufficient_evidence")}
                            for item in old.mastery_snapshot]
    db.session.get(QuizAttempt, attempt["attempt_id"]).feedback_details = None
    db.session.commit()
    legacy = api("GET", path+"/1")
    assert legacy["mastery"][0]["evidence_count"] is legacy["mastery"][0]["has_sufficient_evidence"] is None
    assert legacy["questions"][1]["attempt"]["strengths"] == []
    assert legacy["questions"][1]["attempt"]["ai_feedback"] == "Test"


def test_inconsistent_feedback_cannot_be_saved(api):
    path = "/" + api("POST", "", CONFIG, 201)["quiz_id"] + "/sessions"
    api("POST", path, status=201)

    def invalid(config, payload):
        return dict(grade(config, payload), missing_points=[])

    with patch.object(AiService, "evaluate_answer", side_effect=invalid):
        api("POST", path+"/1/answers", {"question_id": 2, "user_answer": "partial"}, 502)
    assert QuizAttempt.query.count() == 0
    assert api("GET", path+"/1")["mastery"][0]["evidence_count"] == 0
