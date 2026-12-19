from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
import requests
from flask_jwt_extended import create_access_token

from app import create_app
from app.extensions import db
from app.models.auth import AuthSession
from app.models.learning import DocumentScan
from app.models.user import User
from app.services.storage_service import StorageServiceError
from app.utils.datetime_utils import utc_now


@pytest.fixture()
def client():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret",
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes",
            "OTP_HMAC_KEY": "test-otp-key",
            "AI_SERVICE_URL": "http://127.0.0.1:5001",
            "AI_INTERNAL_API_KEY": "shared-internal-key",
            "R2_ENDPOINT_URL": "https://acct.r2.cloudflarestorage.com",
            "R2_ACCESS_KEY_ID": "test-r2-access",
            "R2_SECRET_ACCESS_KEY": "test-r2-secret",
            "R2_BUCKET_NAME": "learngraph-test",
            "R2_REGION": "auto",
        },
        log_startup=False,
    )
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.session.remove()
        db.drop_all()


def _auth_headers(app, user_id="user-ai-1", email="aitester@example.com"):
    with app.app_context():
        ts = utc_now()
        user = User(
            id=user_id,
            full_name="AI Tester",
            email=email,
            auth_provider="EMAIL",
            email_verified_at=ts,
            auth_version=1,
            created_at=ts,
        )
        session = AuthSession(
            id=f"sess-{user_id}",
            user_id=user.id,
            refresh_jti=f"jti-{user_id}",
            auth_version=1,
            expires_at=ts + timedelta(minutes=10),
        )
        db.session.add_all([user, session])
        db.session.commit()
        token = create_access_token(
            identity=user.id,
            additional_claims={"sid": session.id, "av": 1},
        )
        return {"Authorization": f"Bearer {token}"}


def _create_subject_and_scan(client, headers, mime_type="image/png", size_bytes=2048):
    subj_resp = client.post("/api/v1/subjects", headers=headers, json={"name": "Machine Learning"})
    subject_id = subj_resp.get_json()["data"]["id"]
    with patch(
        "app.services.storage_service.StorageService.generate_presigned_upload_url",
        return_value=("https://acct.r2.cloudflarestorage.com/put-url", 300),
    ):
        presign_resp = client.post(
            f"/api/v1/subjects/{subject_id}/scans/presign-upload",
            headers=headers,
            json={
                "document_title": "Bias Slide",
                "filename": "bias.pdf" if mime_type == "application/pdf" else "bias.png",
                "mime_type": mime_type,
                "file_size_bytes": size_bytes,
            },
        )
    assert presign_resp.status_code == 201
    return subject_id, presign_resp.get_json()["data"]["scan_id"]


def _mock_ai_response(status_code=200, body=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = body if body is not None else {
        "success": True,
        "code": "SUCCESS",
        "message": "OK",
        "data": {"nodes": [], "edges": []},
        "errors": None,
        "meta": None,
    }
    return resp


def test_ai_endpoints_require_jwt(client):
    for path in (
        "/api/v1/ai/documents/extract-graph",
        "/api/v1/ai/documents/extract-graph-pdf",
        "/api/v1/ai/graph/layout",
    ):
        resp = client.post(path, json={})
        assert resp.status_code == 401
        assert resp.get_json()["code"] == "UNAUTHORIZED"


def test_extract_graph_validation_error_returns_422(client):
    headers = _auth_headers(client.application)
    resp = client.post(
        "/api/v1/ai/documents/extract-graph",
        headers=headers,
        json={"subject_id": 1},
    )
    assert resp.status_code == 422
    assert resp.get_json()["code"] == "VALIDATION_ERROR"


def test_extract_graph_happy_path_uses_r2_presigned_url(client):
    headers = _auth_headers(client.application)
    subject_id, scan_id = _create_subject_and_scan(client, headers, mime_type="image/png", size_bytes=2048)

    upstream = _mock_ai_response(
        200,
        {
            "success": True,
            "code": "SUCCESS",
            "message": "Extracted",
            "data": {
                "extracted_markdown": "# Bias",
                "ocr_engine_used": "paddleocr_vl",
                "used_vision_fallback": False,
                "nodes": [{"canonical_key": "bias", "title": "Bias", "summary": "Error"}],
                "edges": [],
                "warnings": [],
            },
            "errors": None,
            "meta": None,
        },
    )

    with patch("app.services.storage_service.StorageService.head_object", return_value={"content_length": 2048, "content_type": "image/png"}), \
         patch("app.services.storage_service.StorageService.generate_presigned_download_url", side_effect=[
             "https://acct.r2.cloudflarestorage.com/ai-fetch",
             "https://acct.r2.cloudflarestorage.com/client-view",
         ]), \
         patch("app.services.ai_service.requests.post", return_value=upstream) as mock_post:
        resp = client.post(
            "/api/v1/ai/documents/extract-graph",
            headers=headers,
            json={"subject_id": subject_id, "scan_id": scan_id},
        )

    assert resp.status_code == 200
    body = resp.get_json()
    assert set(body.keys()) == {"success", "code", "message", "data", "errors", "meta"}
    assert body["data"]["scan_id"] == scan_id
    assert body["data"]["file_url"] == "https://acct.r2.cloudflarestorage.com/client-view"
    assert body["data"]["ocr_engine_used"] == "paddleocr_vl"
    assert mock_post.call_args.kwargs["headers"]["X-Internal-Key"] == "shared-internal-key"
    assert mock_post.call_args.args[0] == "http://127.0.0.1:5001/internal/v1/extract-graph"
    assert mock_post.call_args.kwargs["json"]["file_url"] == "https://acct.r2.cloudflarestorage.com/ai-fetch"

    with client.application.app_context():
        assert db.session.get(DocumentScan, scan_id).status == "PREVIEW"


def test_extract_graph_file_not_uploaded_and_oversized_and_failed_status(client):
    headers = _auth_headers(client.application)
    subject_id, scan_id = _create_subject_and_scan(client, headers, mime_type="image/png", size_bytes=2048)

    with patch(
        "app.services.storage_service.StorageService.head_object",
        side_effect=StorageServiceError("Not uploaded", "FILE_NOT_UPLOADED", 400),
    ):
        resp_missing = client.post(
            "/api/v1/ai/documents/extract-graph",
            headers=headers,
            json={"subject_id": subject_id, "scan_id": scan_id},
        )
    assert resp_missing.status_code == 400
    assert resp_missing.get_json()["code"] == "FILE_NOT_UPLOADED"

    with patch(
        "app.services.storage_service.StorageService.head_object",
        return_value={"content_length": 10 * 1024 * 1024, "content_type": "image/png"},
    ):
        resp_large = client.post(
            "/api/v1/ai/documents/extract-graph",
            headers=headers,
            json={"subject_id": subject_id, "scan_id": scan_id},
        )
    assert resp_large.status_code == 413
    assert resp_large.get_json()["code"] == "IMAGE_TOO_LARGE"

    with patch("app.services.storage_service.StorageService.head_object", return_value={"content_length": 2048, "content_type": "image/png"}), \
         patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="https://acct.r2.cloudflarestorage.com/get"), \
         patch("app.services.ai_service.requests.post", side_effect=requests.Timeout("timed out")):
        resp_timeout = client.post(
            "/api/v1/ai/documents/extract-graph",
            headers=headers,
            json={"subject_id": subject_id, "scan_id": scan_id},
        )
    assert resp_timeout.status_code == 504
    assert resp_timeout.get_json()["code"] == "AI_SERVICE_TIMEOUT"

    with client.application.app_context():
        assert db.session.get(DocumentScan, scan_id).status == "FAILED"


def test_extract_graph_pdf_routing_and_non_pdf_rejection(client):
    headers = _auth_headers(client.application)
    subject_id, img_scan_id = _create_subject_and_scan(client, headers, mime_type="image/png", size_bytes=1024)
    pdf_subject_id, pdf_scan_id = _create_subject_and_scan(client, headers, mime_type="application/pdf", size_bytes=4096)

    resp_wrong = client.post(
        "/api/v1/ai/documents/extract-graph-pdf",
        headers=headers,
        json={"subject_id": subject_id, "scan_id": img_scan_id},
    )
    assert resp_wrong.status_code == 422
    assert resp_wrong.get_json()["code"] == "VALIDATION_ERROR"

    upstream = _mock_ai_response(
        200,
        {
            "success": True,
            "code": "SUCCESS",
            "message": "OK",
            "data": {"total_pages": 2, "pages_processed": 2, "nodes": [{"canonical_key": "a", "title": "A", "summary": "Text"}], "edges": []},
            "errors": None,
            "meta": None,
        },
    )
    with patch("app.services.storage_service.StorageService.head_object", return_value={"content_length": 4096, "content_type": "application/pdf"}), \
         patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="https://acct.r2.cloudflarestorage.com/pdf"), \
         patch("app.services.ai_service.requests.post", return_value=upstream) as mock_post:
        resp_ok = client.post(
            "/api/v1/ai/documents/extract-graph-pdf",
            headers=headers,
            json={"subject_id": pdf_subject_id, "scan_id": pdf_scan_id},
        )
    assert resp_ok.status_code == 200
    assert resp_ok.get_json()["data"]["total_pages"] == 2
    assert resp_ok.get_json()["data"]["scan_id"] == pdf_scan_id
    assert mock_post.call_args.args[0] == "http://127.0.0.1:5001/internal/v1/extract-graph-pdf"


def test_layout_graph_happy_path(client):
    headers = _auth_headers(client.application)
    upstream = _mock_ai_response(
        200,
        {
            "success": True,
            "code": "SUCCESS",
            "message": "OK",
            "data": {"nodes": [{"canonical_key": "bias", "pos_x": 0.5, "pos_y": 0.5, "pos_z": 0.5}], "edges": []},
            "errors": None,
            "meta": None,
        },
    )
    with patch("app.services.ai_service.requests.post", return_value=upstream) as mock_post:
        resp = client.post(
            "/api/v1/ai/graph/layout",
            headers=headers,
            json={"nodes": [{"canonical_key": "bias"}]},
        )
    assert resp.status_code == 200
    assert resp.get_json()["data"]["nodes"][0]["canonical_key"] == "bias"
    assert mock_post.call_args.args[0] == "http://127.0.0.1:5001/internal/v1/layout-graph"
