"""Run manually with python -m tests.live_scan_previews against a disposable DB and live AI/R2."""

import logging
import os
from pathlib import Path
from threading import Thread
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

import requests
from werkzeug.serving import make_server

from app import create_app
from app.extensions import db
from app.models.learning import DocumentScan, PendingStorageDeletion
from app.services.ai_service import AiService
from app.services.storage_service import StorageService, StorageServiceError
from app.utils.datetime_utils import utc_now
from tests.test_graph import _create_user_headers


def signature(graph):
    nodes = sorted((n["canonical_key"], n["title"], n["summary"], n["formula_latex"], n["document_ids"])
                   for n in graph["nodes"])
    edges = sorted((e["source_canonical_key"], e["target_canonical_key"], e["relation_type"], e["weight"])
                   for e in graph["edges"])
    return nodes, edges


def exercise(app, url, uid, keys):
    auth = _create_user_headers(app, uid, uid + "@example.com")

    def call(method, path, body=None, status=200):
        response = requests.request(method, url + path, headers=auth, json=body, timeout=360)
        assert response.status_code == status, (path, response.status_code, response.json().get("code"))
        return response.json()["data"]

    sid = call("POST", "/subjects", {"name": "Tích phân"}, 201)["id"]
    base = f"/subjects/{sid}"
    extract = "/ai/documents/extract-graph-pdf"

    def get(path, status=200):
        return call("GET", base + path, status=status)

    def missing(key):
        try:
            StorageService.head_object(app.config, key)
        except StorageServiceError as exc:
            assert exc.code == "FILE_NOT_UPLOADED"
            return
        raise AssertionError("Object still exists")

    def upload(i, file):
        data = file.read_bytes()
        s = call("POST", base + "/scans/presign-upload", {
            "document_title": f"Tích phân phần {i}", "filename": file.name,
            "mime_type": "application/pdf", "file_size_bytes": len(data),
        }, 201)
        assert s["storage_key"].startswith(f"users/{uid}/")
        keys.append(s["storage_key"])
        assert requests.put(s["upload_url"], data=data, headers=s["upload_headers"], timeout=50).ok
        print("R2 PUT", file.name, s["scan_id"])
        return s["scan_id"]

    def summary(ids):
        result = get("/summary")
        assert result["subject_summary"]["source_document_ids"] == ids
        print("Subject Summary", ids, "cached", result["cached"])
        assert get("/summary")["cached"]

    ids = []
    files = [Path("../LTUD-AI/docs/document_test/pdf") / f"Tich_phan_trang_{part}.pdf"
             for part in ("01-10", "11-20")]
    for i, file in enumerate(files, 1):
        scan = upload(i, file)
        path = f"/scans/{scan}"
        body = {"subject_id": sid, "scan_id": scan}
        call("POST", base + "/graph/commit", {"scan_id": scan}, 409)
        start = monotonic()
        result = call("POST", extract, body)
        print("Preview", round(monotonic() - start, 1), result["status"], result["pages_processed"],
              result["ocr_engines_used"], result["vision_fallback_pages"], len(result["nodes"]),
              len(result["edges"]), len(result["warnings"]), bool(result["document_summary"]))
        assert result["pages_processed"] == 10 and result["status"] == "PREVIEW"
        assert [p["id"] for p in get("/scans/previews")["previews"]] == [scan]
        for resumed in [get(path + "/preview"), call("POST", extract, body)]:
            for key in ["nodes", "edges", "extracted_markdown", "document_summary", "expires_at"]:
                assert resumed[key] == result[key], key
        get(path + "/summary", 409)
        graph = get("/graph")
        assert len(graph["scans"]) == len(ids)
        if ids:
            assert signature(graph) == first
            assert get("/summary")["cached"]
            summary(ids)
        else:
            assert not graph["nodes"]
            get("/summary", 422)
        print("Resume and isolation OK")
        completed = call("POST", base + "/graph/commit", {"scan_id": scan})
        assert completed["scan"]["status"] == "COMPLETED" and completed["scan"]["confirmed_at"]
        call("POST", base + "/graph/commit", {"scan_id": scan}, 409)
        assert not get("/scans/previews")["previews"]
        assert get(path + "/summary")["document_summary"]
        ids.append(scan)
        graph = get("/graph")
        assert {s["id"] for s in graph["scans"]} == set(ids)
        print("Graph", len(graph["nodes"]), len(graph["edges"]),
              sum(len(n["document_ids"]) > 1 for n in graph["nodes"]))
        if i == 1:
            first = signature(graph)
        summary(ids)

    call("DELETE", base + path)
    missing(keys[1])
    current = signature(get("/graph"))
    print("After delete", len(current[0]), len(current[1]), "matches first", current == first)
    assert current == first
    summary(ids[:1])

    # Replay the second PDF's actual extraction to avoid paying for duplicate calls.
    with patch.object(AiService, "extract_graph_pdf", return_value=result):
        prev = upload(3, files[-1])
        call("POST", extract, dict(subject_id=sid, scan_id=prev))
        call("DELETE", base + f"/scans/{prev}")
        get(f"/scans/{prev}", 404)
        missing(keys[-1])
        exp = upload(4, files[-1])
        assert exp != prev
        call("POST", extract, dict(subject_id=sid, scan_id=exp))
        with app.app_context():
            db.session.get(DocumentScan, exp).expires_at = utc_now()
            db.session.commit()
        get(f"/scans/{exp}/preview", 410)
        call("POST", base + "/graph/commit", dict(scan_id=exp), 410)
        assert app.test_cli_runner().invoke(args=["scans-cleanup"]).exit_code == 0
        get(f"/scans/{exp}", 404)
        missing(keys[-1])
        assert signature(get("/graph")) == first and get("/summary")["cached"]
        print("Replayed AI output: cancellation, new scan, expiry, R2 removal OK")
    call("DELETE", base)
    missing(keys[0])
    with app.app_context():
        assert not PendingStorageDeletion.query.filter(PendingStorageDeletion.storage_key.in_(keys)).count()
    keys.clear()
    print("E2E PASS")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    if os.environ.get("LIVE_SCAN_TEST") != "disposable":
        raise SystemExit("Set LIVE_SCAN_TEST=disposable and TEST_DATABASE_URL to a dedicated test DB.")
    app = create_app(dict(TESTING=True, SQLALCHEMY_DATABASE_URI=os.environ["TEST_DATABASE_URL"],
                          SECRET_KEY=uuid4().hex, JWT_SECRET_KEY=uuid4().hex, OTP_HMAC_KEY=uuid4().hex),
                     log_startup=False)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    keys = []
    try:
        exercise(app, f"http://127.0.0.1:{server.server_port}/api/v1", "preview-e2e-" + uuid4().hex, keys)
    finally:
        server.shutdown()
        if keys:
            print("Remaining R2 cleanup failures", len(StorageService.delete_objects(app.config, keys)))
