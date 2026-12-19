from unittest.mock import patch

import pytest

from app.extensions import db
from app.models.learning import DocumentScan, Subject
from app.services.ai_service import AiService, AiServiceError
from tests.test_graph import client, _create_user_headers, _legacy_scan


DOC = {"overview": "BFS", "key_points": ["Visit in levels"], "important_formulas": [],
       "key_takeaways": ["Use a queue"]}


def synthesize(config, payload):
    ids = [doc["document_id"] for doc in payload["documents"]]
    return {"subject_summary": {
        "overview": "Graph theory", "topics": [{"title": "Traversal", "concepts": ["BFS"]}],
        "key_takeaways": ["Explore by level"], "source_document_ids": ids,
    }}


@pytest.fixture()
def course(client):
    headers = _create_user_headers(client.application, "study", "study@example.com")
    sid = client.post("/api/v1/subjects", headers=headers, json={"name": "Graph theory"}).json["data"]["id"]
    first, second = [_legacy_scan(client, headers, sid, title=str(i))["scan_id"] for i in range(2)]
    with patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="signed"):
        yield headers, f"/api/v1/subjects/{sid}", first, second


def commit(client, course, scan, **kwargs):
    headers, path, *_ = course
    return client.post(path + "/graph/commit", headers=headers, json={
        "scan_id": scan, "recompute_layout": False, "nodes": [
            {"title": "BFS", "canonical_key": "bfs", "summary": "Queue"}], **kwargs,
    })


def test_scan_to_subject_cache_and_invalidation(client, course):
    headers, path, first, second = course
    sid = int(path.split("/")[-1])
    url = path + "/summary"
    with patch("app.services.storage_service.StorageService.head_object", return_value={"content_length": 23}), \
            patch.object(AiService, "extract_graph", return_value={"document_summary": DOC, "extracted_markdown": "# BFS",
                                                         "nodes": [{"title": "BFS", "canonical_key": "bfs", "summary": "Queue"}]}):
        response = client.post("/api/v1/ai/documents/extract-graph", headers=headers,
                               json={"subject_id": sid, "scan_id": first})
        assert response.json["data"]["document_summary"] == DOC
    assert client.get(url, headers=headers).status_code == 422
    assert client.post(path + "/graph/commit", headers=headers, json={"scan_id": first}).json["data"]["scan"]["document_summary"] == DOC
    assert client.get(f"{path}/scans/{first}", headers=headers).json["data"]["document_summary"] == DOC
    with patch.object(AiService, "summarize_subject", side_effect=synthesize) as generate, \
            patch.object(AiService, "summarize_document") as doc:
        data = client.get(url, headers=headers).json["data"]
        assert data["subject_summary"]["source_document_ids"] == [first]
        assert data["cached"] is False and data["summary_updated_at"].endswith("Z")
        assert client.post(path + "/graph/commit", headers=headers, json={"scan_id": first}).status_code == 409
        assert client.get(url, headers=headers).json["data"]["cached"] is True
        generate.assert_called_once()
        assert commit(client, course, second, document_summary={**DOC, "overview": "DFS"}).status_code == 200
        assert db.session.get(Subject, sid).summary_dirty
        assert client.get(url, headers=headers).json["data"]["subject_summary"]["source_document_ids"] == [first, second]
        assert generate.call_count == 2
        assert generate.call_args.args[1]["documents"][0]["document_summary"] == DOC
        assert commit(client, course, second, document_summary={**DOC, "overview": "Dijkstra"}).status_code == 200
        assert client.get(url, headers=headers).json["data"]["cached"] is False
        assert generate.call_args.args[1]["documents"][1]["document_summary"]["overview"] == "Dijkstra"
        with patch("app.services.storage_service.StorageService.delete_objects"):
            assert client.delete(f"{path}/scans/{first}", headers=headers).status_code == 200
            assert client.get(url, headers=headers).json["data"]["subject_summary"]["source_document_ids"] == [second]
            assert client.delete(f"{path}/scans/{second}", headers=headers).status_code == 200
            assert client.get(url, headers=headers).json["code"] == "NO_COMPLETED_DOCUMENTS"
        doc.assert_not_called()


def test_missing_document_backfilled_once_and_replaced_on_new_markdown(client, course):
    headers, path, scan, _ = course
    url = f"{path}/scans/{scan}/summary"
    assert commit(client, course, scan, extracted_markdown="# Intro").status_code == 200
    with patch.object(AiService, "summarize_document", return_value={"document_summary": DOC}) as doc, \
            patch.object(AiService, "summarize_subject", side_effect=synthesize):
        assert client.get(path + "/summary", headers=headers).status_code == 200
        assert doc.call_args.args[1]["extracted_markdown"] == "# Intro"
        assert client.get(url, headers=headers).json["data"]["cached"]
        assert commit(client, course, scan, extracted_markdown="# New").json["data"]["scan"]["document_summary"] is None
        assert client.get(url, headers=headers).json["data"]["cached"] is False
        assert doc.call_count == 2
        assert doc.call_args.args[1]["extracted_markdown"] == "# New"


def test_rename_and_note_only_rescan_invalidate_cached_results(client, course):
    headers, path, scan, _ = course
    assert commit(client, course, scan).status_code == 200
    with patch.object(AiService, "summarize_document", return_value={"document_summary": DOC}) as doc, \
            patch.object(AiService, "summarize_subject", side_effect=synthesize) as subject:
        assert client.get(path + "/summary", headers=headers).status_code == 200
        assert client.put(path, headers=headers, json={"name": "Algorithms"}).status_code == 200
        assert not client.get(path + "/summary", headers=headers).json["data"]["cached"]
        assert subject.call_args.args[1]["subject_name"] == "Algorithms"
        doc.assert_called_once()
        assert commit(client, course, scan, nodes=[
            {"canonical_key": "bfs", "title": "BFS", "summary": "Visit by levels"}
        ]).status_code == 200
        assert not client.get(path + "/summary", headers=headers).json["data"]["cached"]
        assert doc.call_args.args[1]["extracted_markdown"] == "Visit by levels"


def test_access_and_validation(client, course):
    headers, path, scan, _ = course
    other = _create_user_headers(client.application, "other", "other@example.com")
    url = f"{path}/scans/{scan}/summary"
    for endpoint in [url, path + "/summary"]:
        assert client.get(endpoint).status_code == 401
        assert client.get(endpoint, headers=other).status_code == 403
    assert client.get(url, headers=headers).status_code == 409
    assert client.get(f"{path}/scans/999/summary", headers=headers).status_code == 404
    assert commit(client, course, scan, document_summary={"overview": "wrong"}).status_code == 422
    assert commit(client, course, scan, document_summary={**DOC, "overview": " "}).status_code == 422


def test_invalid_upstream_and_concurrent_changes_never_cache_incomplete_results(client, course):
    headers, path, scan, _ = course
    assert commit(client, course, scan).status_code == 200
    url = path + "/summary"
    with patch.object(AiService, "summarize_document", return_value={"document_summary": DOC}) as doc, \
            patch.object(AiService, "summarize_subject", side_effect=AiServiceError("offline")):
        assert client.get(url, headers=headers).status_code == 502
        assert doc.call_args.args[1]["extracted_markdown"] == "Queue"
        assert db.session.get(DocumentScan, scan).document_summary == DOC
    with patch.object(AiService, "summarize_subject", return_value={"subject_summary": {}}):
        assert client.get(url, headers=headers).status_code == 502

    def concurrent_edit(config, payload):
        db.session.get(DocumentScan, scan).document_summary = {**DOC, "overview": "Changed"}
        db.session.commit()
        return synthesize(config, payload)

    with patch.object(AiService, "summarize_subject", side_effect=concurrent_edit):
        response = client.get(url, headers=headers)
        assert response.status_code == 409 and response.json["code"] == "SUMMARY_SOURCE_CHANGED"
        subject = db.session.get(Subject, int(path.split("/")[-1]))
        assert subject.summary_dirty and subject.subject_summary is None
