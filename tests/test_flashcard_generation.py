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
from app.models.flashcard import Flashcard
from app.models.learning import (
    ConceptEdge, ConceptNode, DiagnosticQuestion, DocumentConcept, DocumentScan, QuizAttempt, StudySession,
)
from app.models.user import User
from app.services.ai_service import AiService
from app.utils.datetime_utils import utc_now
from tests.test_diagnostics import MCQ, course, mock_response, seed
from tests.test_graph import client
from tests.test_graph_contract import ENVELOPE, _json_schema

GENERATE = "/api/v1/subjects/1/flashcards/generate"
CARDS = "/api/v1/flashcards"
BATCH = CARDS + "/batch"
SINGLE = CARDS + "/1"
PLAN = {"mode": "CONCEPT", "node_ids": [1], "card_count": 1}
CARD = {"front": "FIFO?", "back": "First in, first out.", "difficulty": 1}
DRAFT = {"cards": [dict(CARD, canonical_key="fifo")]}
CONFIRM = {"subject_id": 1, "cards": [dict(CARD, node_id=1)]}


def call(client, headers, url=GENERATE, data=PLAN, method="post", status=200):
    response = client.open(url, method=method.upper(), headers=headers, json=data)
    assert response.status_code == status, response.json
    assert set(response.json) == ENVELOPE
    if status >= 400:
        assert not response.json["success"] and response.json["data"] is None
        return response.json["code"]
    assert response.headers["Cache-Control"] == "private, no-store"
    return response.json["data"]


def test_preview_edit_confirm_review_update_and_delete(client, course):
    headers = course[0]
    spec = client.get("/apispec_1.json").json
    assert client.get("/apidocs/").status_code == 200
    definitions = _json_schema(spec["definitions"])

    def checked(path, method, body, status=200):
        template = path.replace("/subjects/1", "/subjects/{subject_id}").replace(
            "/flashcards/1", "/flashcards/{flashcard_id}")
        operation = spec["paths"][template][method]
        assert operation["security"] == [{"Bearer": []}]
        response = client.open(path, method=method.upper(), json=body, headers=headers)
        assert response.status_code == status, response.json
        schema = operation["responses"][str(status)]["schema"]
        Draft4Validator({**schema, "definitions": definitions}).validate(response.json)
        return response.json["data"]

    with patch("app.services.ai_service.requests.post", return_value=mock_response(DRAFT)) as post:
        draft = checked(GENERATE, "post", PLAN)
    assert post.call_args.args[0].endswith("/internal/v1/generate-flashcards")
    assert post.call_args.kwargs["headers"]["X-Internal-Key"] == "shared-internal-key"
    assert draft == CONFIRM and Flashcard.query.count() == 0
    draft["cards"][0]["back"] = "  Revised note "
    draft["cards"].append(dict(CARD, node_id=2, front="LIFO?"))
    saved = checked(BATCH, "post", draft, 201)["cards"]
    assert checked(SINGLE, "get", None) == saved[0]
    assert len(saved) == 2 and saved[0]["back"] == "Revised note"
    assert all(c["repetitions"] == 0 and c["next_review_at"] == c["created_at"] for c in saved)
    assert len(client.get("/api/v1/reviews/due", headers=headers).json["data"]) == 2
    reviewed = client.post("/api/v1/reviews/1/submit", json={"quality": 5}, headers=headers).json["data"]["flashcard"]
    updated = checked(SINGLE, "patch", {"difficulty": 3, "is_suspended": True, "node_id": None})
    assert updated["node_id"] is None and updated["is_suspended"] and updated["difficulty"] == 3
    assert updated["repetitions"] == 1 and updated["next_review_at"] == reviewed["next_review_at"]
    assert checked(SINGLE, "delete", None) == {"id": 1}
    assert Flashcard.query.count() == 1
    call(client, headers, SINGLE, None, "delete", 404)


def evidence():
    for node in ConceptNode.query.filter_by(is_archived=False):
        node.mastery_status = "GAP" if node.id == 1 else "FRAGILE"
        node.mastery_score = 10 if node.id == 1 else 60
    scan = DocumentScan(subject_id=1, title="Lecture", storage_key="private-key", status="COMPLETED",
                        created_at=utc_now())
    question = DiagnosticQuestion(node_id=1, **{k: v for k, v in MCQ.items() if k != "canonical_key"})
    db.session.add_all([scan, question, ConceptEdge(subject_id=1, source_node_id=2, target_node_id=1)])
    db.session.flush()
    db.session.add(DocumentConcept(document_id=scan.id, node_id=1, source_summary="Document only",
                                   source_formula_latex="x+y", source_title="Source title", created_at=utc_now()))
    db.session.add(QuizAttempt(question_id=question.id, node_id=1, score=30, is_correct=False,
                               user_answer="private-answer", ai_feedback="Check the order",
                               root_cause_node_id=2, timestamp=utc_now()))
    step = {"node_id": 1, "analogy_explanation": "Lesson text", "counter_examples": ["Lesson case"],
            "active_recall_drills": [{"correct_answer": "private-drill"}]}
    db.session.add(StudySession(subject_id=1, target_node_ids_json=[1], duration_minutes=10, is_completed=True,
                                created_at=utc_now(), completed_at=utc_now(),
                                lesson_content_json={"version": 2, "steps": [step]}))
    db.session.commit()


@pytest.mark.parametrize("mode,selector,keys", [
    ("DOCUMENT", {"scan_id": 1}, ["fifo"]), ("SUBJECT", {}, ["fifo", "lifo"]),
    ("CONCEPT", {"node_ids": [2, 1]}, ["lifo", "fifo"]), ("KNOWLEDGE_GAPS", {}, ["fifo", "lifo"]),
    ("MISTAKES", {}, ["fifo"]), ("ROOT_CAUSE", {}, ["lifo"]), ("STUDY_SESSION", {"session_id": 1}, ["fifo"]),
])
def test_scope_and_privacy(client, course, mode, selector, keys):
    evidence()
    output = {"cards": [dict(CARD, front=key, canonical_key=key) for key in keys]}
    with patch.object(AiService, "generate_flashcards", return_value=output) as generate:
        result = call(client, course[0], data={"mode": mode, "card_count": len(keys), **selector})
    payload = generate.call_args.args[1]
    assert [n["canonical_key"] for n in payload["nodes"]] == keys
    assert [c["node_id"] for c in result["cards"]] == [1 if key == "fifo" else 2 for key in keys]
    assert all(s not in str(payload) for s in ("private-", "correct_answer", "node_id", "user_id", "user_answer"))
    first = payload["nodes"][0]
    if mode == "DOCUMENT":
        assert first["summary"] == "Document only" and first["formula_latex"] == "x+y"
        assert "Stored note" not in str(payload) and "mistake_question" not in first
    if mode == "MISTAKES":
        assert first["mistake_question"] == MCQ["question_text"] and first["feedback"] == "Check the order"
    if mode == "STUDY_SESSION":
        assert first["lesson"] == "Lesson text\n\nLesson case"
    assert Flashcard.query.count() == 0


@pytest.mark.parametrize("body", [
    {}, {"mode": "BAD"}, {"mode": "DOCUMENT"}, {"mode": "STUDY_SESSION"}, {"mode": "SUBJECT", "scan_id": 1},
    dict(PLAN, node_ids=[1, 1]), dict(PLAN, node_ids=[1, 2]), dict(PLAN, card_count=True),
    dict(PLAN, card_count=21), dict(PLAN, card_count=0), dict(PLAN, user_id="forged"),
])
def test_bad_selection(client, course, body):
    call(client, course[0], data=body, status=422)


@pytest.mark.parametrize("node_ids,keys", [([1], ["fifo"]), ([2, 1], ["lifo", "fifo"])])
def test_concept_preview_caps_cards_per_node(client, course, node_ids, keys):
    limit = 5 * len(node_ids)
    drafts = [dict(CARD, canonical_key=key, front=f"{key} question {i}")
              for key in keys for i in range(5)]
    with patch.object(AiService, "generate_flashcards", return_value={"cards": drafts}) as generate:
        request = {"mode": "CONCEPT", "node_ids": node_ids, "card_count": limit + 1}
        response = client.post(GENERATE, headers=course[0], json=request)
        assert response.status_code == 422
        assert response.json["code"] == "VALIDATION_ERROR"
        assert "card_count" in response.json["errors"]
        generate.assert_not_called()

        request["card_count"] = limit
        result = call(client, course[0], data=request)
        assert [card["node_id"] for card in result["cards"]] == [node_id for node_id in node_ids for _ in range(5)]
        assert generate.call_args.args[1]["card_count"] == limit
        assert Flashcard.query.count() == 0


def test_lesson_preserves_examples_and_excludes_private_drills(client, course):
    evidence()
    session = db.session.get(StudySession, 1)
    step = dict(session.lesson_content_json["steps"][0], analogy_explanation="Intro\n\n" + "x" * 3990,
                counter_examples=["A worked example", "A contrasting case"])
    session.lesson_content_json = {"version": 2, "steps": [step]}
    db.session.commit()
    with patch.object(AiService, "generate_flashcards", return_value=DRAFT) as generate:
        call(client, course[0], data={"mode": "STUDY_SESSION", "session_id": 1, "card_count": 1})
    lesson = generate.call_args.args[1]["nodes"][0]["lesson"]
    assert lesson == "Intro\n\nA worked example\n\nA contrasting case"


def test_exclusions_cover_each_selected_concept(client, course):
    headers = course[0]
    call(client, headers, BATCH, CONFIRM, status=201)
    for start in (0, 20, 40):
        cards = [dict(CARD, node_id=2, front=f"Other {i}") for i in range(start, start + 20)]
        call(client, headers, BATCH, {"subject_id": 1, "cards": cards}, status=201)
    drafts = [dict(CARD, canonical_key=key, front=f"New {key}") for key in ("fifo", "lifo")]
    with patch.object(AiService, "generate_flashcards", return_value={"cards": drafts}) as generate:
        call(client, headers, data=dict(PLAN, node_ids=[1, 2], card_count=2))
    excluded = generate.call_args.args[1]["exclude_fronts"]
    assert len(excluded) == 50 and excluded[:2] == ["Other 59", "FIFO?"]


def test_invalid_sources_and_changed_context(client, course):
    headers = course[0]
    for mode in ("KNOWLEDGE_GAPS", "MISTAKES", "ROOT_CAUSE"):
        assert call(client, headers, data={"mode": mode}, status=422) == "NO_CONCEPTS"
    call(client, headers, data=dict(PLAN, node_ids=[3]), status=404)
    evidence()
    db.session.get(DocumentScan, 1).status = "PREVIEW"
    db.session.get(StudySession, 1).is_completed = False
    db.session.commit()
    call(client, headers, data={"mode": "DOCUMENT", "scan_id": 1}, status=409)
    call(client, headers, data={"mode": "STUDY_SESSION", "session_id": 1}, status=409)

    def change(config, payload):
        assert not db.session().in_transaction()
        db.session.get(ConceptNode, 1).summary = "Changed"
        db.session.commit()
        return DRAFT

    with patch.object(AiService, "generate_flashcards", side_effect=change):
        assert call(client, headers, status=409) == "FLASHCARD_SOURCE_CHANGED"


def test_access_and_batch_validation(client, course):
    headers = course[0]
    other, _, foreign_id = seed(client.application, "other")
    call(client, headers, BATCH, CONFIRM, status=201)
    for path, method, data in [(GENERATE, "post", PLAN), (BATCH, "post", CONFIRM),
                               (SINGLE, "patch", {"back": "Other"}), (SINGLE, "delete", None)]:
        call(client, {}, path, data, method, 401)
        call(client, other, path, data, method, 403)
    for invalid in (3, foreign_id):
        call(client, headers, BATCH, {"subject_id": 1, "cards": [dict(CARD, front="Valid", node_id=1),
             dict(CARD, front="Bad", node_id=invalid)]}, status=404)
        call(client, headers, SINGLE, {"node_id": invalid}, "patch", 404)
    for invalid in ({}, {"repetitions": 2}, {"back": " "}, {"is_suspended": 1}, {"subject_id": 2}):
        call(client, headers, SINGLE, invalid, "patch", 422)
    for card in (dict(CARD, node_id=1, next_review_at=0), dict(CARD, node_id=1, difficulty=0), CARD):
        call(client, headers, BATCH, {"subject_id": 1, "cards": [card]}, status=422)
    assert Flashcard.query.count() == 1


def test_duplicates_and_quota(client, course):
    headers = course[0]
    duplicate = dict(CARD, node_id=1, front=" fifo? ")
    call(client, headers, BATCH, {"subject_id": 1, "cards": CONFIRM["cards"] + [duplicate]}, status=409)
    assert Flashcard.query.count() == 0
    call(client, headers, BATCH, CONFIRM, status=201)
    call(client, headers, BATCH, {"subject_id": 1, "cards": [duplicate]}, status=409)
    client.application.config["DIAGNOSTIC_QUIZZES_PER_HOUR"] = 1
    with patch.object(AiService, "generate_flashcards", return_value=DRAFT) as generate:
        call(client, headers, status=502)
        assert generate.call_args.args[1]["exclude_fronts"] == [CARD["front"]]
        limited = client.post(GENERATE, headers=headers, json=PLAN)
        assert limited.status_code == 429 and limited.headers["Retry-After"]
        assert generate.call_count == 1
    assert Flashcard.query.count() == 1


def test_upstream_failures(client, course):
    for bad in [None, {"cards": []}, {"cards": [dict(CARD, canonical_key="lifo")]},
                {"cards": [dict(CARD, canonical_key="fifo", difficulty=True)]}, {"cards": DRAFT["cards"] * 2}]:
        with patch.object(AiService, "generate_flashcards", return_value=bad):
            call(client, course[0], status=502)
    with patch("app.services.ai_service.requests.post", side_effect=requests.Timeout):
        call(client, course[0], status=504)
    assert Flashcard.query.count() == 0


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
def test_concurrent_batch_confirmation():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "JWT_SECRET_KEY": "t" * 40}, log_startup=False)
    uid = uuid4().hex
    with app.app_context():
        try:
            headers, path, node_id = seed(app, uid)
            sid = int(path.split("/")[-2])
            db.session.remove()
            barrier = Barrier(2)

            def submit(_):
                barrier.wait(timeout=10)
                return app.test_client().post(BATCH, json={"subject_id": sid, "cards": [dict(CARD, node_id=node_id)]},
                                              headers=headers).status_code

            with ThreadPoolExecutor(2) as pool:
                assert sorted(pool.map(submit, range(2))) == [201, 409]
            assert Flashcard.query.filter_by(user_id=uid).count() == 1
        finally:
            db.session.rollback()
            db.session.execute(db.delete(User).where(User.id == uid))
            db.session.commit()
