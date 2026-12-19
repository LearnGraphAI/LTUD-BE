from unittest.mock import patch

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.flashcard import Flashcard
from app.models.learning import (
    ConceptEdge, ConceptNode, DiagnosticQuestion, DocumentConcept, DocumentEdge, DocumentScan,
    QuizAttempt, StudySession, Subject,
)
from app.repositories.analytics_repository import AnalyticsRepository
from app.repositories.flashcard_repository import FlashcardRepository
from app.repositories.graph_repository import GraphRepository
from app.repositories.subject_repository import SubjectRepository
from app.services.ai_service import AiService
from app.services.storage_service import StorageService
from app.utils.datetime_utils import utc_now
from tests.test_graph import client, _create_user_headers, _legacy_scan


@pytest.fixture
def course(client):
    headers = _create_user_headers(client.application, "learner", "learner@example.com")
    sid = client.post("/api/v1/subjects", headers=headers, json={"name": "Algorithms"}).json["data"]["id"]
    first, second = [_legacy_scan(client, headers, sid, title=str(i))["scan_id"] for i in range(2)]
    with patch.object(StorageService, "generate_presigned_download_url", return_value="signed"), \
            patch.object(StorageService, "delete_objects") as cleanup:
        yield headers, sid, first, second, cleanup


def node(key, note=None, formula=None, title=None):
    return {"canonical_key": key, "title": title or key, "summary": note or key, "formula_latex": formula}


def edge(a, b, weight=1.0):
    return {"source_canonical_key": a, "target_canonical_key": b, "weight": weight}


def save(client, course, scan, nodes, edges=()):
    headers, sid, *_ = course
    response = client.post(f"/api/v1/subjects/{sid}/graph/commit", headers=headers, json={
        "scan_id": scan, "nodes": nodes, "edges": edges, "recompute_layout": False,
    })
    assert response.status_code == 200
    return response.json["data"]


def graph(client, course):
    headers, sid, *_ = course
    return client.get(f"/api/v1/subjects/{sid}/graph", headers=headers).json["data"]


def remove(client, course, scan):
    headers, sid, *_ = course
    return client.delete(f"/api/v1/subjects/{sid}/scans/{scan}", headers=headers)


def test_delete_second_restores_first_and_drops_unstudied_nodes(client, course):
    _, sid, first, second, cleanup = course
    baseline = save(client, course, first, [node("a", "original", "A"), node("b")], [edge("a", "b", 0.4)])
    a = db.session.get(ConceptNode, baseline["nodes"][0]["id"])
    a.mastery_status, a.mastery_score = "MASTERED", 93
    db.session.commit()
    added = save(client, course, second,
                 [node("a", "extra", "X", "renamed"), node("b"), node("c")],
                 [edge("a", "b", 0.9), edge("a", "b", 0.6), edge("b", "c")])
    assert added["subject"]["coverage_percent"] == 33
    assert added["edges"][0]["weight"] == 0.9
    assert DocumentEdge.query.count() == 3
    subject = db.session.get(Subject, sid)
    subject.subject_summary = {"overview": "stale"}
    subject.summary_dirty = False
    subject.summary_updated_at = utc_now()
    db.session.commit()
    coords = [{"canonical_key": k, "pos_x": 0.3, "pos_y": y, "pos_z": 0.7} for k, y in [("a", 0.3), ("b", 0.6)]]
    with patch.object(AiService, "layout_graph", return_value={"nodes": coords}) as layout:
        assert remove(client, course, second).status_code == 200
        layout.assert_called_once()
        payload = layout.call_args.args[1]
        assert [item["canonical_key"] for item in payload["nodes"]] == ["a", "b"]
        assert payload["edges"] == [{**edge("a", "b", 0.4), "relation_type": "PREREQUISITE"}]
    result = graph(client, course)
    assert result["edges"] == baseline["edges"]
    assert result["subject"]["coverage_percent"] == 50
    assert len(result["nodes"]) == ConceptNode.query.count() == 2
    restored = result["nodes"][0]
    assert restored["document_ids"] == [first]
    assert (restored["title"], restored["summary"], restored["formula_latex"]) == ("a", "original", "A")
    assert restored["mastery_score"] == 93 and restored["pos_z"] == 0.7
    assert subject.summary_dirty and subject.subject_summary is None and subject.summary_updated_at is None
    assert DocumentEdge.query.one().document_id == first
    assert DocumentConcept.query.count() == 2
    cleanup.assert_called_once()


def test_rescan_replaces_edges_even_when_both_endpoints_survive(client, course):
    _, _, first, second, _ = course
    nodes = [node("a"), node("b"), node("c")]
    save(client, course, first, nodes, [edge("a", "b", 0.2)])
    for _ in range(2):
        save(client, course, second, nodes, [edge("a", "b", 0.8), edge("b", "c")])
    assert DocumentEdge.query.count() == 3
    result = save(client, course, second, nodes, [edge("a", "b", 0.1), edge("c", "b")])
    assert [(e["source_canonical_key"], e["target_canonical_key"], e["weight"]) for e in result["edges"]] == [
        ("a", "b", 0.2), ("c", "b", 1.0)
    ]
    assert remove(client, course, second).status_code == 200
    assert len(graph(client, course)["nodes"]) == 3
    assert ConceptEdge.query.one().weight == 0.2
    assert DocumentEdge.query.one().document_id == first


def test_archived_nodes_keep_reviews_and_reactivate_on_new_source(client, course):
    headers, sid, first, second, _ = course
    save(client, course, first, [node("base")])
    added = save(client, course, second, [node(k) for k in ("gap", "quiz", "cause", "session", "card", "unused")],
                 [edge("base", "gap"), edge("quiz", "session")])
    ids = {n["canonical_key"]: n["id"] for n in added["nodes"]}
    gap = db.session.get(ConceptNode, ids["gap"])
    gap.mastery_status, gap.mastery_score = "GAP", 12
    gap.last_reviewed_at = utc_now()
    q = DiagnosticQuestion(node_id=ids["quiz"], question_text="?", correct_answer="A", explanation="Reason")
    db.session.add(q)
    db.session.flush()
    db.session.add_all([
        QuizAttempt(node_id=ids["quiz"], question_id=q.id, user_answer="B", is_correct=False,
                    root_cause_node_id=ids["cause"], timestamp=utc_now()),
        StudySession(subject_id=sid, target_node_ids_json=[ids["session"]], lesson_content_json={},
                     is_completed=True, created_at=utc_now()),
        Flashcard(user_id="learner", subject_id=sid, node_id=ids["card"], front="F", back="B",
                  next_review_at=utc_now(), created_at=utc_now(), updated_at=utc_now()),
    ])
    db.session.commit()
    assert remove(client, course, second).status_code == 200
    result = graph(client, course)
    assert [n["canonical_key"] for n in result["nodes"]] == ["base"]
    assert result["edges"] == [] and result["subject"]["gap_count"] == 0
    assert db.session.get(ConceptNode, ids["unused"]) is None
    assert {n.canonical_key for n in ConceptNode.query.filter_by(is_archived=True)} == {
        "gap", "quiz", "cause", "session", "card"
    }
    assert QuizAttempt.query.one().root_cause_node_id == ids["cause"]
    assert Flashcard.query.one().node_id == ids["card"]
    assert FlashcardRepository.list_due("learner", utc_now(), 0, 10)[1] == 0
    assert AnalyticsRepository.weak_concepts("learner") == []
    assert AnalyticsRepository.search_concepts("learner", "%gap%", 10) == []
    assert [n.canonical_key for n in AnalyticsRepository.concept_nodes_for_user("learner")] == ["base"]
    assert [n.canonical_key for n in GraphRepository.list_nodes_by_subject(sid)] == ["base"]
    assert SubjectRepository.get_with_stats(sid)[2] == 0
    third = _legacy_scan(client, headers, sid, title="Return")["scan_id"]
    result = save(client, course, third, [node("gap", "fresh")])
    revived = next(n for n in result["nodes"] if n["canonical_key"] == "gap")
    assert revived["id"] == ids["gap"] and revived["mastery_score"] == 12
    assert revived["document_ids"] == [third] and revived["summary"] == "fresh"
    assert revived["last_reviewed_at"] is not None and result["edges"] == []


def test_removal_rolls_back_sources_and_never_deletes_object_on_failure(client, course):
    _, _, first, _, cleanup = course
    save(client, course, first, [node("x"), node("y")], [edge("x", "y")])
    with patch.object(db.session, "commit", side_effect=SQLAlchemyError("failed")):
        assert remove(client, course, first).status_code == 503
    cleanup.assert_not_called()
    assert db.session.get(DocumentScan, first)
    assert ConceptNode.query.count() == DocumentConcept.query.count() == 2
    assert ConceptEdge.query.count() == DocumentEdge.query.count() == 1
    assert remove(client, course, first).status_code == 200
    result = graph(client, course)
    assert result["nodes"] == result["edges"] == [] and result["subject"]["coverage_percent"] == 0
