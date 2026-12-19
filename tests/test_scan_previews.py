from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.learning import DocumentScan, PendingStorageDeletion, ConceptNode, Subject
from app.services.ai_service import AiService, AiServiceError
from app.services.storage_service import StorageService
from app.utils.datetime_utils import utc_now
from tests.test_graph import _create_user_headers, _presign_scan, client
from tests.test_summaries import DOC

EXTRACT = "/api/v1/ai/documents/extract-graph"
DATA = {"nodes": [{"title": "BFS", "canonical_key": "bfs", "summary": "Queue"}], "edges": [],
        "warnings": ["Check diagram"], "document_summary": DOC, "extracted_markdown": "# BFS",
        "ocr_engine_used": "local", "file_url": "do not save"}


@pytest.fixture()
def scans(client):
    headers = _create_user_headers(client.application, "qa", "qa@example.com")
    sid = client.post("/api/v1/subjects", headers=headers, json={"name": "Graphs"}).json["data"]["id"]
    path = f"/api/v1/subjects/{sid}"
    ids = [_presign_scan(client, headers, sid)["scan_id"] for _ in range(2)]
    with patch.object(StorageService, "head_object", return_value={"content_length": 24}), \
            patch.object(StorageService, "generate_presigned_download_url", return_value="signed") as sign, \
            patch.object(StorageService, "delete_objects", return_value=set()) as delete, \
            patch.object(AiService, "extract_graph", return_value=DATA) as ai:
        yield headers, sid, path, *ids, ai, sign, delete


def test_resume_authoritative_preview_and_atomic_confirm(client, scans):
    h, sid, path, a, _, ai, sign, _ = scans
    url = path + f"/scans/{a}/preview"
    submit = path + "/graph/commit"
    body = {"subject_id": sid, "scan_id": a}
    for payload in [{"scan_id": a}, {"scan_id": a, "nodes": DATA["nodes"]}]:
        assert client.post(submit, headers=h, json=payload).status_code == 409
    before = utc_now()
    result = client.post(EXTRACT, headers=h, json=body).json["data"]
    assert result["status"] == "PREVIEW" and result["document_summary"] == DOC
    scan = db.session.get(DocumentScan, a)
    assert scan.expires_at >= before + timedelta(hours=24)
    assert "file_url" not in scan.preview_data and "document_summary" not in scan.preview_data
    assert client.get(path, headers=h).json["data"]["document_count"] == 0
    assert client.get(path + "/graph", headers=h).json["data"]["scans"] == []
    assert client.get(path + "/summary", headers=h).status_code == 422
    sign.return_value = "new"
    for response in [client.get(url, headers=h), client.post(EXTRACT, headers=h, json=body)]:
        assert response.json["data"] == {**result, "file_url": "new"}
        assert "no-store" in response.headers["Cache-Control"]
    ai.assert_called_once()
    assert client.post(submit, headers=h, json={"scan_id": a, "nodes": DATA["nodes"]}).status_code == 422
    with patch.object(db.session, "commit", side_effect=SQLAlchemyError("conflict")):
        assert client.post(submit, headers=h, json={"scan_id": a}).status_code == 503
    assert scan.status == "PREVIEW" and scan.preview_data and not ConceptNode.query.count()
    assert client.post(submit, headers=h, json={"scan_id": a}).status_code == 200
    assert scan.status == "COMPLETED" and scan.confirmed_at and scan.preview_data is scan.expires_at is None
    assert scan.document_summary == DOC and scan.extracted_markdown == "# BFS"
    assert ConceptNode.query.one().summary == "Queue"
    assert client.get(url, headers=h).status_code == 409
    assert client.post(EXTRACT, headers=h, json=body).status_code == 409
    assert client.post(submit, headers=h, json={"scan_id": a}).status_code == 409


def test_failed_scan_requires_new_upload_and_cancel_skips_graph(client, scans):
    h, sid, path, a, b, ai, _, delete = scans
    assert client.post(EXTRACT, headers=h, json={"subject_id": sid, "scan_id": a}).status_code == 200
    key = db.session.get(DocumentScan, a).storage_key
    subject = db.session.get(Subject, sid)
    subject.summary_dirty = False
    db.session.commit()
    body = {"subject_id": sid, "scan_id": b}
    ai.side_effect = AiServiceError("timeout")
    assert client.post(EXTRACT, headers=h, json=body).status_code == 502
    assert db.session.get(DocumentScan, b).status == "FAILED"
    assert client.get(path + f"/scans/{a}/preview", headers=h).status_code == 200
    delete.assert_not_called()
    ai.side_effect = None
    ai.reset_mock()
    with patch.object(StorageService, "head_object") as head:
        for response in (
            client.post(EXTRACT, headers=h, json=body),
            client.post(path + "/graph/commit", headers=h, json={"scan_id": b}),
            client.get(path + f"/scans/{b}/preview", headers=h),
        ):
            assert response.status_code == 409 and response.json["code"] == "SCAN_FAILED"
        head.assert_not_called()
    ai.assert_not_called()
    assert db.session.get(DocumentScan, b).status == "FAILED"
    c = _presign_scan(client, h, sid)["scan_id"]
    assert client.post(EXTRACT, headers=h, json={"subject_id": sid, "scan_id": c}).status_code == 200
    assert {s.id for s in DocumentScan.query.filter_by(status="PREVIEW")} == {a, c}
    delete.assert_not_called()
    assert client.delete(path + f"/scans/{a}", headers=h).status_code == 200
    assert delete.call_args.args[1] == [key]
    assert client.get(path + f"/scans/{c}/preview", headers=h).status_code == 200
    assert client.delete(path + f"/scans/{c}", headers=h).status_code == 200
    assert client.delete(path + f"/scans/{b}", headers=h).status_code == 200
    assert not DocumentScan.query.count() and not subject.summary_dirty
    assert delete.call_count == 3 and not PendingStorageDeletion.query.count()


def test_failed_pdf_cannot_be_reused_by_either_extraction_route(client, scans):
    h, sid, *_ = scans
    scan_id = _presign_scan(client, h, sid, mime_type="application/pdf")["scan_id"]
    body = {"subject_id": sid, "scan_id": scan_id}
    with patch.object(AiService, "extract_graph_pdf", side_effect=AiServiceError("timeout")) as pdf:
        assert client.post(EXTRACT + "-pdf", headers=h, json=body).status_code == 502
        with patch.object(StorageService, "head_object") as head:
            for url in (EXTRACT, EXTRACT + "-pdf"):
                response = client.post(url, headers=h, json=body)
                assert response.status_code == 409 and response.json["code"] == "SCAN_FAILED"
            head.assert_not_called()
        pdf.assert_called_once()
    assert db.session.get(DocumentScan, scan_id).status == "FAILED"


def test_expiry_and_storage_retry(client, scans):
    h, sid, path, a, b, _, _, delete = scans
    for i in (a, b):
        assert client.post(EXTRACT, headers=h, json={"subject_id": sid, "scan_id": i}).status_code == 200
    scan = db.session.get(DocumentScan, a)
    key = scan.storage_key
    scan.expires_at = utc_now()
    db.session.commit()
    url = path + f"/scans/{a}"
    assert client.get(url, headers=h).status_code == client.get(url + "/preview", headers=h).status_code == 410
    assert client.post(path + "/graph/commit", headers=h, json={"scan_id": a}).status_code == 410
    assert [p["id"] for p in client.get(path + "/scans/previews", headers=h).json["data"]["previews"]] == [b]
    delete.return_value = {key}
    runner = client.application.test_cli_runner()
    assert runner.invoke(args=["scans-cleanup"]).exit_code == 0
    assert db.session.get(DocumentScan, a) is None and db.session.get(DocumentScan, b).status == "PREVIEW"
    job = PendingStorageDeletion.query.one()
    assert job.storage_key == key and job.attempts == 1
    job.next_attempt_at = utc_now()
    db.session.commit()
    delete.return_value = set()
    assert runner.invoke(args=["scans-cleanup"]).exit_code == 0
    assert delete.call_count == 2 and not PendingStorageDeletion.query.count()


def test_owner_scope_and_confirm_during_another_extraction(client, scans):
    h, sid, path, a, b, ai, _, delete = scans
    other = _create_user_headers(client.application, "qb", "qb@example.com")
    assert client.post(EXTRACT, headers=h, json={"subject_id": sid, "scan_id": a}).status_code == 200
    for url in [path + "/scans/previews", path + f"/scans/{a}/preview"]:
        assert client.get(url).status_code == 401
        assert client.get(url, headers=other).status_code == 403
    sid2 = client.post("/api/v1/subjects", headers=h, json={"name": "Other"}).json["data"]["id"]
    assert client.get(f"/api/v1/subjects/{sid2}/scans/{a}/preview", headers=h).status_code == 404

    def confirm_while_processing(config, payload):
        with client.application.app_context():
            other_client = client.application.test_client()
            assert other_client.post(path + "/graph/commit", headers=h, json={"scan_id": a}).status_code == 200
        return DATA

    ai.side_effect = confirm_while_processing
    response = client.post(EXTRACT, headers=h, json={"subject_id": sid, "scan_id": b})
    assert response.status_code == 200
    assert db.session.get(DocumentScan, a).status == "COMPLETED"
    assert db.session.get(DocumentScan, b).status == "PREVIEW"
    delete.assert_not_called()


def test_legacy_extraction_recovery_and_busy_claim(client, scans):
    h, sid, _, a, _, ai, *_ = scans
    scan = db.session.get(DocumentScan, a)
    scan.status = "PROCESSING"
    db.session.commit()
    body = {"subject_id": sid, "scan_id": a}
    assert client.post(EXTRACT, headers=h, json=body).status_code == 409
    ai.assert_not_called()
    scan.expires_at = None
    scan.extracted_markdown = "Original"
    db.session.commit()
    assert client.post(EXTRACT, headers=h, json=body).status_code == 200
    assert scan.status == "PREVIEW" and scan.expires_at and scan.preview_data
    ai.assert_called_once()


def test_short_lived_preview_urls_and_subject_deletion(client, scans):
    h, sid, path, a, _, ai, sign, delete = scans
    body = {"subject_id": sid, "scan_id": a}
    assert client.post(EXTRACT, headers=h, json=body).status_code == 200
    scan = db.session.get(DocumentScan, a)
    scan.expires_at = utc_now() + timedelta(seconds=45)
    db.session.commit()
    for suffix in ("", "/preview"):
        assert client.get(f"{path}/scans/{a}{suffix}", headers=h).status_code == 200
        assert 0 < sign.call_args.kwargs["expires_in"] <= 45
    keys = {s.storage_key for s in DocumentScan.query.all()}
    delete.side_effect = TimeoutError()
    assert client.delete(path, headers=h).status_code == 200
    assert {j.storage_key for j in PendingStorageDeletion.query.all()} == keys
    assert not DocumentScan.query.count()
    ai.assert_called_once()


def test_invalid_graph_leaves_other_previews_untouched(client, scans):
    h, sid, path, a, b, ai, _, delete = scans
    assert client.post(EXTRACT, headers=h, json={"subject_id": sid, "scan_id": a}).status_code == 200
    ai.return_value = {"nodes": [], "edges": []}
    response = client.post(EXTRACT, headers=h, json={"subject_id": sid, "scan_id": b})
    assert response.status_code == 422 and response.json["code"] == "NO_CONCEPTS"
    assert client.get(f"{path}/scans/{a}/preview", headers=h).status_code == 200
    delete.assert_not_called()


USER_PREVIEWS = "/api/v1/scans/previews"


def test_user_previews_require_jwt_and_return_empty_list(client, scans):
    h, *_ = scans
    assert client.get(USER_PREVIEWS).status_code == 401
    assert client.get(USER_PREVIEWS, headers={"Authorization": "Bearer invalid"}).status_code == 401
    response = client.get(USER_PREVIEWS, headers=h)
    assert response.status_code == 200
    assert set(response.json) == {"success", "code", "message", "data", "errors", "meta"}
    assert response.json["data"] == {"total": 0, "previews": []}
    assert "no-store" in response.headers["Cache-Control"]


def test_user_previews_across_subjects_are_private_and_current(client, scans):
    h, sid, path, a, b, ai, sign, _ = scans
    other = _create_user_headers(client.application, "other", "other@example.com")
    sid2, foreign_sid = [
        client.post("/api/v1/subjects", headers=headers, json={"name": name}).json["data"]["id"]
        for headers, name in [(h, "Calculus"), (other, "Private")]
    ]
    c = _presign_scan(client, h, sid2, title="Integrals", mime_type="application/pdf")["scan_id"]
    foreign = _presign_scan(client, other, foreign_sid)["scan_id"]
    with patch.object(AiService, "extract_graph_pdf", return_value=DATA):
        for headers, subject, scan in [(h, sid, a), (h, sid, b), (h, sid2, c), (other, foreign_sid, foreign)]:
            body = {"subject_id": subject, "scan_id": scan}
            assert client.post(EXTRACT, headers=headers, json=body).status_code == 200

    now = utc_now()
    for scan, hours in [(a, 2), (b, 0), (c, 2)]:
        db.session.get(DocumentScan, scan).expires_at = now + timedelta(hours=hours)
    for state in ("PROCESSING", "FAILED"):
        scan = _presign_scan(client, h, sid)["scan_id"]
        db.session.get(DocumentScan, scan).status = state
    db.session.commit()
    ai.reset_mock()
    sign.reset_mock()
    data = client.get(USER_PREVIEWS, headers=h, query_string={"user_id": "other"}).json["data"]
    assert data["total"] == len(data["previews"]) == 2
    assert [(p["id"], p["subject_id"], p["subject_name"]) for p in data["previews"]] == [
        (c, sid2, "Calculus"), (a, sid, "Graphs")
    ]
    item = data["previews"][0]
    assert item["status"] == "PREVIEW" and item["title"] == "Integrals" and item["mime_type"] == "application/pdf"
    assert item["expires_at"].endswith("Z") and item["created_at"].endswith("Z")
    assert not {"storage_key", "file_url", "extracted_markdown", "document_summary", "preview_data"} & item.keys()
    ai.assert_not_called()
    sign.assert_not_called()
    private = client.get(USER_PREVIEWS, headers=other).json["data"]
    assert private["total"] == 1 and private["previews"][0]["id"] == foreign
    assert client.post(path + "/graph/commit", headers=h, json={"scan_id": a}).status_code == 200
    remaining = client.get(USER_PREVIEWS, headers=h).json["data"]
    assert remaining == {"total": 1, "previews": [item]}
    assert client.delete(f"/api/v1/subjects/{sid2}/scans/{c}", headers=h).status_code == 200
    assert client.get(USER_PREVIEWS, headers=h).json["data"] == {"total": 0, "previews": []}
