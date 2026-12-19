"""Account-wide preview capacity, including concurrent admission across subjects."""

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

import pytest

from app import create_app
from app.extensions import db
from app.models.learning import DocumentScan
from app.models.user import User
from app.services.ai_service import AiService, AiServiceError
from app.services.storage_service import StorageService
from app.utils.datetime_utils import utc_now
from tests.test_graph import client, _create_user_headers, _presign_scan
from tests.test_scan_previews import DATA, EXTRACT, USER_PREVIEWS, scans


def _subject(client, headers, name):
    return client.post("/api/v1/subjects", headers=headers, json={"name": name}).json["data"]["id"]


def _upload(client, headers, sid):
    return client.post(f"/api/v1/subjects/{sid}/scans/presign-upload", headers=headers, json={
        "document_title": "New", "file_size_bytes": 1024, "mime_type": "image/png",
    })


def _extract(client, headers, sid, scan):
    return client.post(EXTRACT, headers=headers, json={"subject_id": sid, "scan_id": scan})


def _fill(client, headers, sid, count):
    ids = []
    for _ in range(count):
        scan = _presign_scan(client, headers, sid)["scan_id"]
        assert _extract(client, headers, sid, scan).status_code == 200
        ids.append(scan)
    return ids


def _blocked(response):
    assert response.status_code == 409
    assert response.json["code"] == "PREVIEW_LIMIT_REACHED"
    assert response.json["success"] is False and response.json["data"] is None


def test_limit_across_subjects_blocks_new_upload_and_existing_pdf_before_storage_or_ai(client, scans):
    h, sid, _, a, _, ai, _, _ = scans
    sid2 = _subject(client, h, "Calculus")
    pdf = _presign_scan(client, h, sid2, mime_type="application/pdf")["scan_id"]
    old = _fill(client, h, sid, 3)[0]
    _fill(client, h, sid2, 2)
    assert client.get(USER_PREVIEWS, headers=h).json["data"]["total"] == 5
    before = DocumentScan.query.count()
    with patch.object(StorageService, "generate_presigned_upload_url") as sign, \
            patch.object(StorageService, "head_object") as head, patch.object(AiService, "extract_graph_pdf") as pdf_ai:
        _blocked(_upload(client, h, sid2))
        _blocked(_extract(client, h, sid, a))
        _blocked(client.post(EXTRACT + "-pdf", headers=h, json={"subject_id": sid2, "scan_id": pdf}))
        assert _extract(client, h, sid, old).status_code == 200
        sign.assert_not_called()
        head.assert_not_called()
        pdf_ai.assert_not_called()
    assert ai.call_count == 5 and DocumentScan.query.count() == before
    assert db.session.get(DocumentScan, a).status == "PENDING"
    other = _create_user_headers(client.application, "independent", "independent@example.com")
    _fill(client, other, _subject(client, other, "Other"), 1)


@pytest.mark.parametrize("action", ["confirm", "cancel", "expire"])
def test_free_capacity_without_waiting_for_cleanup(client, scans, action):
    h, sid, path, a, b, *_ = scans
    old = _fill(client, h, sid, 5)[0]
    _blocked(_extract(client, h, sid, a))
    if action == "confirm":
        assert client.post(path + "/graph/commit", headers=h, json={"scan_id": old}).status_code == 200
    elif action == "cancel":
        assert client.delete(f"{path}/scans/{old}", headers=h).status_code == 200
    else:
        db.session.get(DocumentScan, old).expires_at = utc_now()
        db.session.commit()
    assert _extract(client, h, sid, a).status_code == 200
    _blocked(_extract(client, h, sid, b))
    assert client.get(USER_PREVIEWS, headers=h).json["data"]["total"] == 5


def test_cancel_then_start_a_fresh_scan_at_capacity(client, scans):
    h, sid, path, _, _, ai, _, delete = scans
    old, *kept = _fill(client, h, sid, 5)
    with patch.object(StorageService, "generate_presigned_upload_url", return_value=("signed", 300)) as sign:
        _blocked(_upload(client, h, sid))
        assert client.delete(f"{path}/scans/{old}", headers=h).status_code == 200
        upload = _upload(client, h, sid)
        sign.assert_called_once()
    assert upload.status_code == 201
    new = upload.json["data"]["scan_id"]
    assert new != old
    assert _extract(client, h, sid, new).status_code == 200
    assert ai.call_count == 6
    delete.assert_called_once()
    data = client.get(USER_PREVIEWS, headers=h).json["data"]
    assert data["total"] == 5 and {p["id"] for p in data["previews"]} == {*kept, new}
    _blocked(_upload(client, h, sid))


def test_failed_or_expired_processing_releases_reservation(client, scans):
    h, sid, _, a, b, ai, *_ = scans
    _fill(client, h, sid, 4)
    ai.side_effect = AiServiceError("offline")
    assert _extract(client, h, sid, a).status_code == 502
    ai.side_effect = None
    fresh = _presign_scan(client, h, sid)["scan_id"]
    pending = db.session.get(DocumentScan, b)
    pending.status = "PROCESSING"
    db.session.commit()
    failed = _extract(client, h, sid, a)
    assert failed.status_code == 409 and failed.json["code"] == "SCAN_FAILED"
    _blocked(_extract(client, h, sid, fresh))
    pending.expires_at = utc_now()
    db.session.commit()
    assert _extract(client, h, sid, fresh).status_code == 200


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL test URL not set")
def test_concurrent_last_slot_is_reserved_before_ai():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
                      "SECRET_KEY": uuid4().hex, "JWT_SECRET_KEY": uuid4().hex, "OTP_HMAC_KEY": uuid4().hex},
                     log_startup=False)
    uid = uuid4().hex
    headers = _create_user_headers(app, uid, uid + "@example.com")
    client = app.test_client()
    both_ready = Barrier(2, timeout=10)
    release_ai = Event()

    def simultaneous_uploads(*args):
        both_ready.wait()
        return {"content_length": 24}

    def slow_ai(*args):
        assert release_ai.wait(15)
        return DATA

    try:
        with patch.object(StorageService, "head_object", return_value={"content_length": 24}) as head, \
                patch.object(StorageService, "generate_presigned_download_url", return_value="signed"), \
                patch.object(AiService, "extract_graph", return_value=DATA) as ai:
            subjects = [_subject(client, headers, name) for name in ("A", "B")]
            _fill(client, headers, subjects[0], 4)
            requests = [(sid, _presign_scan(client, headers, sid)["scan_id"]) for sid in subjects]
            ai.reset_mock()
            ai.side_effect = slow_ai
            head.side_effect = simultaneous_uploads
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [pool.submit(_extract, app.test_client(), headers, *pair) for pair in requests]
                try:
                    _blocked(next(as_completed(results, timeout=12)).result())
                finally:
                    release_ai.set()
                assert sorted(f.result().status_code for f in results) == [200, 409]
            ai.assert_called_once()
            assert client.get(USER_PREVIEWS, headers=headers).json["data"]["total"] == 5
    finally:
        with app.app_context():
            db.session.execute(db.delete(User).where(User.id == uid))
            db.session.commit()
