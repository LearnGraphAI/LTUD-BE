"""Figma 05.1–05.5 integration tests. Only the AI and storage boundaries are mocked."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from jsonschema import Draft4Validator
from sqlalchemy.exc import SQLAlchemyError

from app import create_app
from app.extensions import db
from app.models.flashcard import Flashcard, FlashcardGenerationJob as Job, FlashcardReview
from app.models.learning import ConceptNode
from app.models.user import User
from app.repositories import flashcard_job_repository as jobs
from app.services import flashcard_worker as worker
from app.services.ai_service import AiService, AiServiceError
from app.utils.datetime_utils import utc_now
from tests.test_diagnostics import course, seed
from tests.test_graph import client, _create_user_headers
from tests.test_graph_contract import _json_schema
from tests.test_scan_previews import DATA, EXTRACT, scans

REVIEWS = "/api/v1/reviews"
OVERVIEW = REVIEWS + "/overview"
HISTORY = REVIEWS + "/history"
REMINDER = REVIEWS + "/reminder"
STATUS = "/api/v1/subjects/1/flashcards/generation-status"
CARDS = "/api/v1/flashcards"
SETTINGS = {"enabled": True, "time": "21:00", "timezone": "Asia/Ho_Chi_Minh"}


def make_card(client, h, sid=1, nid=1):
    r = client.post(CARDS, headers=h, json={"node_id": nid, "subject_id": sid, "front": "Q", "back": "A"})
    assert r.status_code == 201
    return r.json["data"]["id"]


def review(client, h, cid, **kwargs):
    return client.post(f"{REVIEWS}/{cid}/submit", headers=h, json={"quality": 4, **kwargs})


def generate(config, payload):
    assert not db.session().in_transaction()
    assert payload["mode"] == "AUTO_GRAPH" and "card_count" not in payload
    return {"cards": [dict(canonical_key=n["canonical_key"], front=n["title"] + "?",
                           back="Explanation", difficulty=2) for n in payload["nodes"]]}


def test_commit_queues_only_new_concepts_and_auto_saves(client, scans):
    h, sid, path, a, b, extract, *_ = scans
    assert client.get(STATUS, headers=h).json["data"]["status"] == "IDLE"
    commit = path + "/graph/commit"
    with patch.object(AiService, "generate_flashcards", side_effect=generate) as ai:
        for scan in [a, b]:
            if scan == b:
                extract.return_value = dict(DATA, nodes=DATA["nodes"] + [
                    {"title": "DFS", "canonical_key": "dfs", "summary": "Stack"}])
            assert client.post(EXTRACT, headers=h, json={"scan_id": scan, "subject_id": sid}).status_code == 200
            if scan == a:
                with patch.object(db.session, "commit", side_effect=SQLAlchemyError()):
                    assert client.post(commit, headers=h, json={"scan_id": scan}).status_code == 503
                assert not Job.query.count()
            assert client.post(commit, headers=h, json={"scan_id": scan}).status_code == 200
            assert client.post(commit, headers=h, json={"scan_id": scan}).status_code == 409
            assert client.get(STATUS, headers=h).json["data"]["status"] == "PENDING"
            assert ai.call_count == (0 if scan == a else 1)
            assert worker.run_once(client.application.config)
            status = client.get(STATUS, headers=h).json["data"]
            assert status["status"] == "COMPLETED" and status["total_nodes"] == status["generated_cards"] == 1
        assert not worker.run_once(client.application.config)
        assert ai.call_count == 2
    cards = client.get(REVIEWS + "/due", headers=h).json["data"]
    assert {c["node_title"] for c in cards} == {"BFS", "DFS"}
    assert all(c["subject_name"] == "Graphs" and c["source_type"] == "AUTO_GRAPH" for c in cards)
    assert Flashcard.query.count() == 2


def test_commit_status_is_specific_to_saved_preview(client, scans):
    h, sid, path, a, b, *_ = scans
    for scan in (a, b):
        assert client.post(EXTRACT, headers=h, json={"scan_id": scan, "subject_id": sid}).status_code == 200
        r = client.post(path + "/graph/commit", headers=h, json={"scan_id": scan})
        assert r.status_code == 200
        status = r.json["data"]["flashcard_generation"]
        if scan == a:
            job_id = Job.query.one().id
            assert status == {"status": "PENDING", "total_nodes": 1, "job_id": job_id, "reason": None}
            with patch.object(AiService, "generate_flashcards", side_effect=generate):
                assert worker.run_once(client.application.config)
        else:
            assert status == {"status": "SKIPPED", "total_nodes": 0, "job_id": None, "reason": "NO_NEW_NODES"}
            assert not worker.run_once(client.application.config)
    assert Job.query.count() == 1
    assert client.get(STATUS, headers=h).json["data"]["status"] == "COMPLETED"
    jobs.enqueue(sid, [1], utc_now())
    db.session.commit()
    assert client.get(STATUS, headers=h).json["data"]["status"] == "PENDING"
    targeted = client.get(STATUS + f"?job_id={job_id}", headers=h)
    assert targeted.json["data"]["status"] == "COMPLETED"
    assert targeted.json["data"]["job_id"] == job_id
    other = client.post("/api/v1/subjects", headers=h, json={"name": "Other"}).json["data"]["id"]
    miss = client.get(STATUS.replace("subjects/1", f"subjects/{other}") + f"?job_id={job_id}", headers=h)
    assert miss.status_code == 404 and miss.json["code"] == "FLASHCARD_JOB_NOT_FOUND"
    stranger = _create_user_headers(client.application, "stranger", "stranger@example.test")
    assert client.get(STATUS + f"?job_id={job_id}", headers=stranger).status_code == 403
    for query in ("job_id=0", "job_id=9999999999999999999999", "job_id=1&job_id=2", "unknown=1"):
        assert client.get(STATUS + "?" + query, headers=h).status_code == 422


def test_reclaim_retry_and_partial_progress(client, course):
    h = course[0]
    cfg = client.application.config
    jobs.enqueue(1, [1, 2, 3], utc_now())
    db.session.commit()
    old = worker._claim(cfg)
    assert worker._claim(cfg) is None
    job = Job.query.one()
    job.available_at = utc_now() - timedelta(seconds=1)
    db.session.commit()
    with patch.object(AiService, "generate_flashcards", side_effect=AiServiceError("timeout")):
        assert worker.run_once(cfg)
        assert not worker.run_once(cfg)
    worker._checkpoint(old, [])
    job = Job.query.one()
    assert job.attempts == 1 and job.processed_nodes == 0
    job.available_at = utc_now() - timedelta(seconds=1)
    db.session.commit()
    with patch.object(AiService, "generate_flashcards", side_effect=generate):
        assert worker.run_once(cfg)
        assert client.get(STATUS, headers=h).json["data"]["processed_nodes"] == 1
        assert worker.run_once(cfg)
    status = client.get(STATUS, headers=h).json["data"]
    assert status["status"] == "PARTIALLY_COMPLETED"
    assert status["generated_cards"] == 2 and status["failed_nodes"] == 1


def test_worker_quota_batching_and_relink(client, course):
    h = course[0]
    cfg = client.application.config
    cfg["DIAGNOSTIC_QUIZZES_PER_HOUR"] = 0
    jobs.enqueue(1, [1, 2], utc_now())
    db.session.commit()
    with patch.object(AiService, "generate_flashcards", side_effect=generate) as ai:
        worker.run_once(cfg)
        ai.assert_not_called()
        job = Job.query.one()
        assert job.attempts == 0 and job.available_at > utc_now()
        cfg["DIAGNOSTIC_QUIZZES_PER_HOUR"] = 60
        job.available_at = utc_now()
        db.session.commit()
        worker.run_once(cfg)
        assert ai.call_count == 1 and Flashcard.query.count() == 2
    edited = client.patch(CARDS + "/1", headers=h, json={"node_id": 2}).json["data"]
    assert edited["node_title"] == "lifo"
    assert db.session.get(Flashcard, 1).generation_job_id is None


def adaptive_cards(config, payload):
    result = generate(config, payload)
    return {"cards": [dict(c, front=f"{c['front']} {i}") for c in result["cards"]
                      for i in range(5 if c["canonical_key"] == "fifo" else 1)]}


def test_auto_graph_crud_and_independent_schedule(client, course):
    h = course[0]
    job_id = jobs.enqueue(1, [1, 2], utc_now())
    db.session.commit()
    with patch.object(AiService, "generate_flashcards", side_effect=adaptive_cards):
        assert worker.run_once(client.application.config)
        assert not worker.run_once(client.application.config)
    original = client.get(STATUS, headers=h).json["data"]
    assert original == dict(status="COMPLETED", job_id=job_id, processed_nodes=2, total_nodes=2,
                            failed_nodes=0, generated_cards=6)
    assert {c.generation_slot for c in Flashcard.query.filter_by(node_id=1)} == {1, 2, 3, 4, 5}
    manual = make_card(client, h)
    assert len(client.get(CARDS + "?node_id=1", headers=h).json["data"]) == 6
    url = f"{CARDS}?subject_id=1&node_id=1&job_id={job_id}"
    result = client.get(url + "&limit=2", headers=h).json
    assert result["meta"]["pagination"]["total_items"] == 5
    first, second = result["data"]
    assert first["source_type"] == "AUTO_GRAPH" and manual not in (first["id"], second["id"])
    path = f"{CARDS}/{first['id']}"
    assert client.get(path, headers=h).json["data"] == first
    assert client.get(path).status_code == 401
    other = _create_user_headers(client.application, "guest2", "guest2@example.test")
    assert client.get(CARDS + f"?job_id={job_id}", headers=other).json["data"] == []
    for method in ("GET", "PATCH", "DELETE"):
        res = client.open(path, method=method, headers=other, json={"back": "bad"} if method == "PATCH" else None)
        assert res.status_code == 403
    assert review(client, h, first["id"]).status_code == 200
    before = client.get(path, headers=h).json["data"]
    change = {"front": "New question", "back": "New answer", "difficulty": 3, "is_suspended": True}
    updated = client.patch(path, headers=h, json=change).json["data"]
    assert updated.items() >= change.items()
    assert updated["repetitions"] == before["repetitions"] == 1
    assert updated["next_review_at"] == before["next_review_at"]
    assert client.get(path, headers=h).json["data"] == updated
    assert client.get(f"{CARDS}/{second['id']}", headers=h).json["data"] == second
    assert client.delete(path, headers=h).status_code == 200
    assert client.get(path, headers=h).status_code == 404
    assert len(client.get(url, headers=h).json["data"]) == 4
    assert client.get(STATUS, headers=h).json["data"] == original


def test_partial_job_counts_nodes_separately_from_cards(client, course):
    jobs.enqueue(1, [1, 3], utc_now())  # one active node and one archived
    db.session.commit()
    with patch.object(AiService, "generate_flashcards", side_effect=adaptive_cards):
        assert worker.run_once(client.application.config)
    status = client.get(STATUS, headers=course[0]).json["data"]
    assert status["status"] == "PARTIALLY_COMPLETED"
    assert status["processed_nodes"] == 2 and status["failed_nodes"] == 1 and status["generated_cards"] == 5


@pytest.mark.parametrize("keys", [["fifo"], ["fifo"] * 6 + ["lifo"], ["fifo", "alien"]])
def test_worker_rejects_invalid_node_coverage(client, course, keys):
    jobs.enqueue(1, [1, 2], utc_now())
    db.session.commit()
    cards = [dict(canonical_key=key, front=f"Question {i}", back="Answer", difficulty=1)
             for i, key in enumerate(keys)]
    with patch.object(AiService, "generate_flashcards", return_value={"cards": cards}):
        assert worker.run_once(client.application.config)
    job = Job.query.one()
    assert job.attempts == 1 and job.processed_nodes == job.generated_cards == job.failed_nodes == 0
    assert not Flashcard.query.count()


def test_multi_card_batch_limit_and_filter_validation(client, course):
    listing = client.get("/apispec_1.json").json["paths"][CARDS]["get"]
    assert {"job_id", "node_id"} <= {p["name"] for p in listing["parameters"]}
    db.session.add_all(ConceptNode(subject_id=1, title=key, canonical_key=key, summary="Note", created_at=utc_now())
                       for key in ("first", "second", "third"))
    jobs.enqueue(1, [1, 2, 4, 5, 6], utc_now())
    db.session.commit()
    with patch.object(AiService, "generate_flashcards", side_effect=adaptive_cards) as ai:
        assert worker.run_once(client.application.config)
        assert worker.run_once(client.application.config)
        assert [len(c.args[1]["nodes"]) for c in ai.call_args_list] == [4, 1]
    assert Job.query.one().generated_cards == 9
    for query in ("node_id=0", "node_id=abc", "job_id=2&job_id=3", "job_id=99999999999999999999"):
        assert client.get(CARDS + "?" + query, headers=course[0]).status_code == 422
    assert client.get(CARDS + "/0", headers=course[0]).status_code == 422


def test_stale_worker_result_rejected_and_bounded_retries(client, course):
    jobs.enqueue(1, [1], utc_now())
    db.session.commit()

    def stale(config, payload):
        result = generate(config, payload)
        db.session.get(ConceptNode, 1).summary = uuid4().hex
        db.session.commit()
        return result

    with patch.object(AiService, "generate_flashcards", side_effect=stale):
        for _ in range(worker.MAX_ATTEMPTS):
            Job.query.one().available_at = utc_now() - timedelta(seconds=1)
            db.session.commit()
            assert worker.run_once(client.application.config)
    assert Job.query.one().status == "FAILED" and not Flashcard.query.count()


def test_review_guards_replay_and_rollback(client, course):
    h = course[0]
    cid = make_card(client, h)
    other = make_card(client, h, nid=None)
    for key in ("", "a b", "x" * 129, None):
        assert review(client, h, cid, request_id=key).status_code == 422
    with patch.object(db.session, "commit", side_effect=SQLAlchemyError()):
        assert review(client, h, cid, request_id="one").status_code == 503
    assert not FlashcardReview.query.count() and not db.session.get(Flashcard, cid).repetitions
    first = review(client, h, cid, request_id="one")
    assert first.status_code == 200
    assert review(client, h, cid, request_id="one").json == first.json
    assert review(client, h, cid, request_id="one", quality=2).status_code == 409
    assert review(client, h, other, request_id="one").status_code == 409
    assert review(client, h, cid).json["code"] == "FLASHCARD_NOT_DUE"
    db.session.get(Flashcard, other).is_suspended = True
    db.session.get(ConceptNode, 1).is_archived = True
    db.session.commit()
    assert review(client, h, other).json["code"] == "FLASHCARD_SUSPENDED"
    assert review(client, h, cid).json["code"] == "NODE_ARCHIVED"
    assert FlashcardReview.query.count() == 1
    assert db.session.get(Flashcard, cid).interval_days == 1


def test_calendar_and_history(client, course):
    h = course[0]
    now = datetime(2026, 12, 20, 16, 30, tzinfo=timezone.utc)
    assert not client.get(REMINDER, headers=h).json["data"]["enabled"]
    assert client.put(REMINDER, headers=h, json=SETTINGS).json["data"] == SETTINGS
    cards = [make_card(client, h) for _ in range(7)]
    for cid, minutes in zip(cards, [-4, -3, -2, 10, 30, 1470, 20000]):
        db.session.get(Flashcard, cid).next_review_at = now + timedelta(minutes=minutes)
    db.session.commit()
    with patch("app.services.flashcard_service.utc_now", return_value=now), \
            patch("app.services.review_service.utc_now", return_value=now):
        assert review(client, h, cards[0]).status_code == 200
        assert review(client, h, cards[1]).status_code == 200
        info = client.get(OVERVIEW + "?subject_id=1", headers=h).json["data"]
        assert info["due_count"] == info["later_today"] == 1
        assert info["reviewed_today"] == 2
        assert info["due_cards"][0]["node_title"] == "fifo"
        assert info["upcoming"] == [{"date": "2026-12-21", "count": 3}, {"date": "2026-12-22", "count": 1}]
        events = client.get(HISTORY + "?limit=1&page=2&subject_id=1", headers=h).json
        assert events["meta"]["pagination"]["total_items"] == 2
        assert events["data"][0]["flashcard_id"] == cards[0]
    with patch("app.services.review_service.utc_now", return_value=now + timedelta(minutes=30)):
        info = client.get(OVERVIEW, headers=h).json["data"]
        assert info["reviewed_today"] == 0 and info["due_count"] == 3
    off = dict(SETTINGS, enabled=False)
    assert client.put(REMINDER, headers=h, json=off).json["data"] == off
    assert client.get(REMINDER, headers=h).json["data"] == off


def test_today_review_lists_and_saves_through_local_midnight(client, course):
    h = course[0]
    now = datetime(2026, 12, 20, 16, 30, tzinfo=timezone.utc)
    cutoff = datetime(2026, 12, 20, 17, tzinfo=timezone.utc)
    assert client.put(REMINDER, headers=h, json=SETTINGS).status_code == 200
    overdue, due_now, later, tomorrow, suspended = [make_card(client, h) for _ in range(5)]
    for card_id, due_at in zip((overdue, due_now, later, tomorrow, suspended),
                               (now - timedelta(days=1), now, cutoff - timedelta(milliseconds=1), cutoff, now)):
        db.session.get(Flashcard, card_id).next_review_at = due_at
    db.session.get(Flashcard, suspended).is_suspended = True
    db.session.commit()

    due = REVIEWS + "/due?subject_id=1"
    today = due + "&include_later_today=true"
    other = _create_user_headers(client.application, "other", "other@example.test")
    with patch("app.services.flashcard_service.utc_now", return_value=now):
        spec = client.get("/apispec_1.json").json["paths"]
        due_params = spec[REVIEWS + "/due"]["get"]["parameters"]
        submit_params = spec[REVIEWS + "/{flashcard_id}/submit"]["post"]["parameters"]
        assert any(field["name"] == "include_later_today" and field["type"] == "boolean" for field in due_params)
        assert next(field for field in submit_params if field["in"] == "body")["schema"]["properties"][
            "include_later_today"]["type"] == "boolean"
        assert client.get(today).status_code == 401
        assert client.get(today, headers=other).status_code == 403
        assert review(client, other, later, include_later_today=True).status_code == 403
        assert client.get(due + "&include_later_today=1", headers=h).status_code == 422
        for invalid in ("true", 1, None):
            assert review(client, h, later, include_later_today=invalid).status_code == 422
        for url in (due, due + "&include_later_today=false"):
            assert [entry["id"] for entry in client.get(url, headers=h).json["data"]] == [overdue, due_now]

        first_page = client.get(today + "&limit=2", headers=h).json
        assert [entry["id"] for entry in first_page["data"]] == [overdue, due_now]
        assert first_page["meta"]["pagination"]["total_items"] == 3
        assert first_page["meta"]["pagination"]["has_next"]
        assert [entry["id"] for entry in client.get(today + "&limit=2&page=2", headers=h).json["data"]] == [later]

        assert review(client, h, later).json["code"] == "FLASHCARD_NOT_DUE"
        assert review(client, h, tomorrow, include_later_today=True).json["code"] == "FLASHCARD_NOT_DUE"
        assert review(client, h, suspended, include_later_today=True).json["code"] == "FLASHCARD_SUSPENDED"
        for card_id in (overdue, due_now, later):
            result = review(client, h, card_id, include_later_today=True)
            assert result.status_code == 200
            assert result.json["data"]["review"]["reviewed_at"] == "2026-12-20T16:30:00.000Z"
            assert result.json["data"]["flashcard"]["next_review_at"] == "2026-12-21T16:30:00.000Z"
        assert client.get(today, headers=h).json["data"] == []
        assert FlashcardReview.query.count() == 3


def test_today_review_does_not_requeue_on_a_25_hour_day(client, course):
    h = course[0]
    now = datetime(2026, 11, 1, 4, 15, tzinfo=timezone.utc)
    assert client.put(REMINDER, headers=h, json=SETTINGS | {
        "enabled": False, "timezone": "America/New_York",
    }).status_code == 200
    cid = make_card(client, h)
    db.session.get(Flashcard, cid).next_review_at = datetime(2026, 11, 2, 4, 30, tzinfo=timezone.utc)
    db.session.commit()
    with patch("app.services.flashcard_service.utc_now", return_value=now):
        queue = REVIEWS + "/due?include_later_today=true"
        assert [entry["id"] for entry in client.get(queue, headers=h).json["data"]] == [cid]
        result = review(client, h, cid, include_later_today=True)
        assert result.status_code == 200
        assert result.json["data"]["review"]["next_review_at"] == "2026-11-02T05:00:00.000Z"
        assert client.get(queue, headers=h).json["data"] == []
        assert review(client, h, cid, include_later_today=True).json["code"] == "FLASHCARD_NOT_DUE"
        assert FlashcardReview.query.count() == 1


def test_scope_validation_and_swagger(client, course):
    h = course[0]
    other = _create_user_headers(client.application, "other", "other@example.test")
    spec = client.get("/apispec_1.json").json
    defs = _json_schema(spec["definitions"])
    cid = make_card(client, h)
    assert review(client, h, cid).status_code == 200
    for url, method in [(REMINDER, "put"), (REMINDER, "get"), (HISTORY, "get"),
                        (OVERVIEW, "get"), (STATUS, "get")]:
        path = url.replace("/subjects/1/", "/subjects/{subject_id}/")
        assert client.open(url, method=method).status_code == 401
        result = client.open(url, method=method, headers=h, json=SETTINGS if method == "put" else None)
        assert result.status_code == 200 and "no-store" in result.headers["Cache-Control"]
        operation = spec["paths"][path][method]
        Draft4Validator({**operation["responses"]["200"]["schema"], "definitions": defs}).validate(result.json)
    for url in (STATUS, OVERVIEW + "?subject_id=1", HISTORY + "?subject_id=1"):
        assert client.get(url, headers=other).status_code == 403
    assert not client.get(REMINDER, headers=other).json["data"]["enabled"]
    assert client.get(HISTORY, headers=other).json["data"] == []
    for bad in ({"enabled": 1}, {"timezone": "../bad"}, {"timezone": "Mars/A"}, {"time": "22:00"}, {"user_id": "x"}):
        assert client.put(REMINDER, headers=h, json=SETTINGS | bad).status_code == 422
    for url in (HISTORY + "?limit=101", OVERVIEW + "?subject_id=0", HISTORY + "?page=2&page=3"):
        assert client.get(url, headers=h).status_code == 422


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
def test_concurrent_submit_and_workers():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "JWT_SECRET_KEY": "t" * 40}, log_startup=False)
    uid = uuid4().hex
    with app.app_context():
        try:
            h, path, nid = seed(app, uid)
            sid = int(path.split("/")[-2])
            c = app.test_client()
            cid = make_card(c, h, sid, nid)
            jobs.enqueue(sid, [nid], utc_now())
            db.session.commit()
            db.session.remove()
            barrier = Barrier(2)

            def submit(_):
                barrier.wait(timeout=10)
                return review(app.test_client(), h, cid, request_id="retry").status_code

            def process(_):
                with app.app_context():
                    barrier.wait(timeout=10)
                    return worker.run_once(app.config)

            with ThreadPoolExecutor(2) as pool:
                assert list(pool.map(submit, range(2))) == [200, 200]
                with patch.object(AiService, "generate_flashcards", side_effect=generate) as ai:
                    assert sorted(pool.map(process, range(2))) == [False, True]
                    assert ai.call_count == 1
            assert FlashcardReview.query.filter_by(user_id=uid).count() == 1
            assert Flashcard.query.filter_by(user_id=uid, source_type="AUTO_GRAPH").count() == 1
            info = c.get(OVERVIEW, headers=h).json["data"]
            assert info["reviewed_today"] == info["due_count"] == 1
            assert info["upcoming"][0]["count"] == 1
        finally:
            db.session.rollback()
            db.session.execute(db.delete(User).where(User.id == uid))
            db.session.commit()
