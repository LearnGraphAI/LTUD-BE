import json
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
from app.models.learning import ConceptNode, DocumentScan, Subject, StudySession
from app.models.tutor import TutorConversation, TutorMessage
from app.models.user import User
from app.services.ai_service import AiService
from tests.test_diagnostics import course, mock_response, seed
from tests.test_flashcard_generation import evidence
from tests.test_graph import client, _create_user_headers
from tests.test_graph_contract import ENVELOPE, _json_schema

BASE = "/api/v1/tutor/conversations"
THREAD = BASE + "/1"
MESSAGES = THREAD + "/messages"
QUESTION = {"content": "Explain fifo"}
REPLY = {"content": "Which value arrived first?", "source_ids": ["s1"], "insufficient_context": False}


def call(client, headers, path=BASE, data=None, method="post", status=201):
    result = client.open(path, method=method.upper(), headers=headers, json=data)
    assert result.status_code == status, result.json
    assert set(result.json) == ENVELOPE
    if status >= 400:
        assert result.json["data"] is None and result.json["success"] is False
        return result.json["code"]
    assert result.headers["Cache-Control"] == "private, no-store"
    return result.json["data"]


def test_tutor_api_spec_and_history(client, course):
    headers = course[0]
    assert client.get("/apidocs/").status_code == 200
    spec = client.get("/apispec_1.json").json
    definitions = _json_schema(spec["definitions"])

    def checked(path, method, data=None, status=200):
        op = spec["paths"][path.split("?")[0].replace(THREAD, BASE + "/{conversation_id}")][method]
        assert op["security"] == [{"Bearer": []}]
        result = client.open(path, headers=headers, json=data, method=method.upper())
        assert result.status_code == status, result.json
        schema = op["responses"][str(status)]["schema"]
        Draft4Validator({**schema, "definitions": definitions}).validate(result.json)
        return result.json

    thread = checked(BASE, "post", {"subject_id": 1}, 201)["data"]
    assert thread["mode"] == "SOCRATIC" and thread["title"] == "Data structures"
    assert checked(BASE + "?subject_id=1", "get")["data"] == [thread]
    assert checked(MESSAGES, "get")["data"] == []
    with patch("app.services.ai_service.requests.post", return_value=mock_response(REPLY)) as post:
        first = checked(MESSAGES, "post", QUESTION, 201)["data"]
        assert post.call_args.args[0].endswith("/internal/v1/tutor/chat")
        assert post.call_args.kwargs["headers"]["X-Internal-Key"] == "shared-internal-key"
        assert post.call_args.kwargs["json"]["history"] == []
        for i in range(5):
            checked(MESSAGES, "post", {"content": f"Turn {i}"}, 201)
        history = post.call_args.kwargs["json"]["history"]
        assert [m["content"] for m in history[::2]] == [f"Turn {i}" for i in range(4)]
        assert [m["role"] for m in history] == ["USER", "ASSISTANT"] * 4
    assert first["assistant_message"]["sources"][0]["reference_id"] == 1
    page = checked(MESSAGES + "?page=1&limit=2", "get")
    assert page["data"] == [first["user_message"], first["assistant_message"]]
    assert page["meta"]["pagination"] == {"limit": 2, "page": 1, "total_items": 12, "total_pages": 6,
                                          "has_next": True, "has_previous": False}
    assert checked(THREAD, "patch", {"title": "  My notes "})["data"]["title"] == "My notes"
    assert checked(THREAD, "delete")["data"] == {"id": 1}
    assert TutorMessage.query.count() == TutorConversation.query.count() == 0
    call(client, headers, MESSAGES, method="get", status=404)


@pytest.mark.parametrize("mode,selector,kind", [
    ("SOCRATIC", {}, "CONCEPT"), ("EXPLAIN", {"node_id": 1}, "CONCEPT"), ("PRACTICE", {}, "CONCEPT"),
    ("DOCUMENT_QA", {"scan_id": 1}, "DOCUMENT"), ("MISTAKE_REVIEW", {"attempt_id": 1}, "MISTAKE"),
    ("KNOWLEDGE_GAP", {"node_id": 1}, "CONCEPT"), ("STUDY_SESSION", {"session_id": 1}, "LESSON"),
])
def test_retrieval_and_privacy(client, course, mode, selector, kind):
    evidence()
    scan = db.session.get(DocumentScan, 1)
    scan.extracted_markdown = "Other topic\n" * 1800 + "Unique fifo evidence"
    scan.document_summary = {"overview": "Only this scan"}
    subject = db.session.get(Subject, 1)
    subject.subject_summary = {"overview": "Overall summary", "source_document_ids": [99]}
    subject.summary_dirty = False
    session = db.session.get(StudySession, 1)
    session.is_completed = False
    session.completed_at = None
    session.lesson_content_json = {"version": 2, "steps": session.lesson_content_json["steps"] + [
        {"node_id": 2, "analogy_explanation": "Future lesson", "counter_examples": []}]}
    db.session.commit()
    headers = course[0]
    created = call(client, headers, data={"subject_id": 1, "mode": mode, **selector})
    assert created["scope"] == selector
    response = dict(REPLY, practice_action="NEW") if mode == "PRACTICE" else REPLY
    with patch.object(AiService, "tutor_chat", return_value=response) as chat:
        turn = call(client, headers, MESSAGES, QUESTION)
    payload = chat.call_args.args[1]
    assert payload["mode"] == mode and payload["sources"][0]["kind"] == kind
    source = turn["assistant_message"]["sources"][0]
    assert source["kind"] == kind and "source_id" not in source
    sent = json.dumps(payload)
    for secret in ("private-", "Future lesson", "correct_answer", "source_document_ids", "user_answer",
                   "subject_id", "attempt_id", "node_id", "storage_key", "archived"):
        assert secret not in sent
    if mode == "DOCUMENT_QA":
        assert "Only this scan" in sent and "Overall summary" not in sent and "Stored note" not in sent
        assert source["offset"] > 0 and "Unique fifo evidence" in payload["sources"][0]["text"]
    else:
        assert "Overall summary" in sent and "Prerequisites: lifo" in sent
    if mode == "STUDY_SESSION":
        assert "Lesson text" in sent and "Lesson case" in sent
    if mode == "MISTAKE_REVIEW":
        assert "A. 1" in sent and "Check the order" in sent and payload["confirmed_causes"] == ["lifo"]
    if mode == "KNOWLEDGE_GAP":
        assert payload["learning_path"] == ["lifo", "fifo"] and payload["confirmed_causes"] == ["lifo"]
        assert payload["sources"][0]["mastery_status"] == "GAP"
    assert db.session.get(ConceptNode, 1).mastery_score == 10


def test_practice_survives_history_eviction_and_updates_atomically(client, course):
    headers = course[0]
    call(client, headers, data={"subject_id": 1, "mode": "PRACTICE"})
    with patch.object(AiService, "tutor_chat") as chat:
        chat.return_value = dict(REPLY, practice_action="CORRECT")
        call(client, headers, MESSAGES, QUESTION, status=502)
        assert TutorMessage.query.count() == 0
        for action in ("NEW", "INCORRECT", "HINT", "HINT", "HINT", "HINT", "PARTIAL", "CORRECT"):
            chat.return_value = dict(REPLY, practice_action=action, content="Exercise" if action == "NEW" else "Feedback")
            saved = call(client, headers, MESSAGES, QUESTION)
            assert "practice_action" not in saved["assistant_message"]
            if action == "PARTIAL":
                payload = chat.call_args.args[1]
                assert all(h["content"] != "Exercise" for h in payload["history"])
                assert payload["practice_state"] == {"exercise": "Exercise", "assessment": "INCORRECT"}
        assert chat.call_args.args[1]["practice_state"]["assessment"] == "PARTIAL"
        assert db.session.get(TutorConversation, 1).practice_state["assessment"] == "CORRECT"
        assert "practice_state" not in call(client, headers, BASE, method="get", status=200)[0]
        chat.return_value = dict(REPLY, practice_action="NEW", content="Second exercise")
        call(client, headers, MESSAGES, QUESTION)
        assert db.session.get(TutorConversation, 1).practice_state == {"exercise": "Second exercise", "assessment": None}


def test_document_removal_and_lesson_progress(client, course):
    headers = course[0]
    evidence()
    scan = db.session.get(DocumentScan, 1)
    scan.extracted_markdown = "   FIFO notes"
    db.session.commit()
    call(client, headers, data={"subject_id": 1, "mode": "DOCUMENT_QA", "scan_id": 1})
    with patch.object(AiService, "tutor_chat", return_value=REPLY):
        ref = call(client, headers, MESSAGES, QUESTION)["assistant_message"]["sources"][0]
        assert ref["offset"] == 3
    db.session.delete(scan)
    db.session.commit()
    call(client, headers, MESSAGES, QUESTION, status=404)
    assert call(client, headers, MESSAGES, method="get", status=200)[1]["sources"] == [ref]

    session = db.session.get(StudySession, 1)
    session.lesson_content_json = {"version": 2, "steps": [
        {"node_id": 1, "analogy_explanation": "Previous", "counter_examples": [], "completed_at": "done"},
        {"node_id": 2, "analogy_explanation": "Current", "counter_examples": []}]}
    db.session.commit()
    thread = call(client, headers, data={"subject_id": 1, "mode": "STUDY_SESSION", "session_id": 1})
    with patch.object(AiService, "tutor_chat", return_value=REPLY) as chat:
        call(client, headers, f"{BASE}/{thread['id']}/messages", QUESTION)
        assert chat.call_args.args[1]["sources"][0]["text"] == "Current"


def test_owner_and_scope(client, course):
    headers = course[0]
    other = _create_user_headers(client.application, "other", "other@example.org")
    call(client, headers, data={"subject_id": 1})
    for path, method, body in [(BASE, "post", {"subject_id": 1}), (THREAD, "delete", None),
                               (THREAD, "patch", {"title": "x"}), (MESSAGES, "post", QUESTION),
                               (MESSAGES, "get", None), (BASE + "?subject_id=1", "get", None)]:
        call(client, {}, path, body, method, 401)
        call(client, other, path, body, method, 403)
    assert call(client, other, BASE, method="get", status=200) == []
    evidence()
    now = db.session.get(Subject, 1).created_at
    db.session.add(Subject(user_id="other", name="Other", created_at=now, updated_at=now))
    db.session.commit()
    for mode, key in [("EXPLAIN", "node_id"), ("STUDY_SESSION", "session_id"),
                      ("MISTAKE_REVIEW", "attempt_id"), ("DOCUMENT_QA", "scan_id")]:
        call(client, other, data={"subject_id": 2, "mode": mode, key: 1}, status=404)


def test_validation_and_quota(client, course):
    headers = course[0]
    for bad in [{"mode": "DOCUMENT_QA"}, {"mode": "STUDY_SESSION", "scan_id": 1}, {"node_id": True},
                {"mode": "KNOWLEDGE_GAP"}, {"title": " "}, {"user_id": "owner"}]:
        call(client, headers, data={"subject_id": 1, **bad}, status=422)
    call(client, headers, data={"subject_id": 1, "node_id": 3}, status=404)
    call(client, headers, data={"subject_id": 1})
    for bad in [{"role": "ASSISTANT", **QUESTION}, {"content": ""}, {"content": "x" * 4001}, {"content": "\0"}]:
        call(client, headers, MESSAGES, bad, status=422)
    for query in ("page=0", "limit=101", "bad=1", "page=1&page=2"):
        call(client, headers, BASE + "?" + query, method="get", status=422)
    client.application.config["TUTOR_MESSAGES_PER_HOUR"] = 1
    with patch.object(AiService, "tutor_chat", return_value=dict(REPLY, insufficient_context=True, source_ids=[])):
        assert call(client, headers, MESSAGES, QUESTION)["assistant_message"]["insufficient_context"]
        response = client.post(MESSAGES, headers=headers, json=QUESTION)
        assert response.status_code == 429 and response.headers["Retry-After"]
    assert TutorMessage.query.count() == 2


def test_bad_or_stale_turn_never_persists(client, course):
    headers = course[0]
    call(client, headers, data={"subject_id": 1})
    for bad in [None, {}, dict(REPLY, source_ids=["s9"]), dict(REPLY, content="Guess."),
                dict(REPLY, source_ids=["s1", "s1"]), dict(REPLY, insufficient_context=True)]:
        with patch.object(AiService, "tutor_chat", return_value=bad):
            call(client, headers, MESSAGES, QUESTION, status=502)
    with patch("app.services.ai_service.requests.post", side_effect=requests.Timeout):
        call(client, headers, MESSAGES, QUESTION, status=504)

    def changed(*_):
        db.session.get(ConceptNode, 1).summary = "New note"
        db.session.commit()
        return REPLY

    with patch.object(AiService, "tutor_chat", side_effect=changed):
        assert call(client, headers, MESSAGES, QUESTION, status=409) == "TUTOR_CONTEXT_CHANGED"
    assert TutorMessage.query.count() == 0


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
def test_simultaneous_turns_detect_stale_history():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "JWT_SECRET_KEY": "t" * 40}, log_startup=False)
    uid = uuid4().hex
    with app.app_context():
        try:
            headers, path, _ = seed(app, uid)
            sid = int(path.split("/")[-2])
            cid = call(app.test_client(), headers, data={"subject_id": sid})["id"]
            db.session.remove()
            barrier = Barrier(2)

            def respond(*args):
                barrier.wait(timeout=10)
                return REPLY

            def send(i):
                return app.test_client().post(f"{BASE}/{cid}/messages", headers=headers,
                                              json={"content": f"Turn {i}"}).status_code

            with patch.object(AiService, "tutor_chat", side_effect=respond), ThreadPoolExecutor(2) as pool:
                assert sorted(pool.map(send, range(2))) == [201, 409]
            assert TutorMessage.query.filter_by(conversation_id=cid).count() == 2
        finally:
            db.session.rollback()
            db.session.execute(db.delete(User).where(User.id == uid))
            db.session.commit()
