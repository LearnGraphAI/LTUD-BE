from datetime import timedelta
from unittest.mock import patch

import pytest
from flask_jwt_extended import create_access_token

from app import create_app
from app.extensions import db
from app.models.auth import AuthSession
from app.models.learning import ConceptNode, DocumentConcept, DocumentScan
from app.models.user import User
from app.services.ai_service import AiServiceError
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
        db.session.connection().exec_driver_sql("PRAGMA foreign_keys=ON")
        db.create_all()
        with patch("app.services.ai_service.AiService.merge_summaries", side_effect=AiServiceError("offline")), \
                patch("app.services.ai_service.AiService.layout_graph", side_effect=AiServiceError("offline")):
            yield app.test_client()
        db.session.remove()
        db.drop_all()


def _create_user_headers(app, user_id: str, email: str):
    with app.app_context():
        ts = utc_now()
        user = User(
            id=user_id,
            full_name=f"User {user_id}",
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
        db.session.add(user)
        db.session.flush()
        db.session.add(session)
        db.session.commit()
        token = create_access_token(
            identity=user.id,
            additional_claims={"sid": session.id, "av": 1},
        )
        return {"Authorization": f"Bearer {token}"}


def _legacy_scan(client, headers, subject_id, *args, **kwargs):
    """Simulate pre-preview uploads for the legacy full graph snapshot tests."""
    data = _presign_scan(client, headers, subject_id, *args, **kwargs)
    db.session.get(DocumentScan, data["scan_id"]).expires_at = None
    db.session.commit()
    return data


def _presign_scan(client, headers, subject_id, title="Slide 1", mime_type="image/png", size=1024):
    with patch(
        "app.services.storage_service.StorageService.generate_presigned_upload_url",
        return_value=("https://acct.r2.cloudflarestorage.com/put-signed", 300),
    ):
        resp = client.post(
            f"/api/v1/subjects/{subject_id}/scans/presign-upload",
            headers=headers,
            json={
                "document_title": title,
                "filename": f"{title}.png",
                "mime_type": mime_type,
                "file_size_bytes": size,
            },
        )
    assert resp.status_code == 201
    return resp.get_json()["data"]


def test_graph_endpoints_require_jwt_and_enforce_ownership(client):
    assert client.get("/api/v1/subjects/1/graph").status_code == 401
    assert client.post("/api/v1/subjects/1/graph/commit", json={}).status_code == 401
    assert client.post("/api/v1/subjects/1/scans/presign-upload", json={}).status_code == 401
    assert client.get("/api/v1/subjects/1/scans/1").status_code == 401
    assert client.delete("/api/v1/subjects/1/scans/1").status_code == 401

    headers_a = _create_user_headers(client.application, "ga", "ga@example.com")
    headers_b = _create_user_headers(client.application, "gb", "gb@example.com")
    subject = client.post("/api/v1/subjects", headers=headers_a, json={"name": "ML"}).get_json()["data"]
    scan_data = _legacy_scan(client, headers_a, subject["id"])

    assert client.get(f"/api/v1/subjects/{subject['id']}/graph", headers=headers_b).status_code == 403
    assert client.get(f"/api/v1/subjects/{subject['id']}/scans/{scan_data['scan_id']}", headers=headers_b).status_code == 403
    assert client.delete(f"/api/v1/subjects/{subject['id']}/scans/{scan_data['scan_id']}", headers=headers_b).status_code == 403
    assert (
        client.post(
            f"/api/v1/subjects/{subject['id']}/graph/commit",
            headers=headers_b,
            json={
                "scan_id": scan_data["scan_id"],
                "nodes": [{"canonical_key": "bias", "title": "Bias", "summary": "Error"}],
            },
        ).status_code
        == 403
    )


def test_commit_and_merge_preserves_mastery_and_enforces_dag(client):
    headers = _create_user_headers(client.application, "gm", "gm@example.com")
    subject = client.post("/api/v1/subjects", headers=headers, json={"name": "Machine Learning"}).get_json()["data"]
    sid = subject["id"]

    scan1 = _legacy_scan(client, headers, sid, title="Stacking.png")
    scan2 = _legacy_scan(client, headers, sid, title="Boosting.png")

    layout_resp_1 = {
        "nodes": [
            {"canonical_key": "ensemble_learning", "pos_x": 0.21, "pos_y": 0.45, "pos_z": 0.62},
            {"canonical_key": "stacking", "pos_x": 0.55, "pos_y": 0.65, "pos_z": 0.33},
        ],
        "edges": [],
        "warnings": [],
    }
    with patch("app.services.graph_service.AiService.layout_graph", return_value=layout_resp_1) as mock_layout, \
         patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="https://acct.r2.cloudflarestorage.com/view-1"):
        res1 = client.post(
            f"/api/v1/subjects/{sid}/graph/commit",
            headers=headers,
            json={
                "scan_id": scan1["scan_id"],
                "extracted_markdown": "# Stacking",
                "nodes": [
                    {
                        "canonical_key": "Ensemble Learning",
                        "title": "Ensemble Learning",
                        "summary": "Combine models.",
                        "category": "Ensemble",
                        "level": 0,
                        "tier": "SECONDARY",
                        "suggested_radius_dp": 5.5,
                        "pos_x": 0.2,
                        "pos_y": 0.4,
                        "pos_z": 0.6,
                    },
                    {"canonical_key": "stacking", "title": "Stacking", "summary": "Meta learner."},
                ],
                "edges": [
                    {"source_canonical_key": "stacking", "target_canonical_key": "ensemble_learning", "relation_type": "PREREQUISITE", "weight": 0.9},
                ],
            },
        )
    assert res1.status_code == 200
    mock_layout.assert_called_once()
    d1 = res1.get_json()["data"]
    assert d1["stats"]["nodes_created"] == 2
    assert d1["stats"]["edges_created"] == 1
    assert d1["scan"]["id"] == scan1["scan_id"]
    assert d1["scan"]["status"] == "COMPLETED"
    assert d1["scan"]["storage_key"] == scan1["storage_key"]
    assert d1["scan"]["file_url"] == "https://acct.r2.cloudflarestorage.com/view-1"
    assert d1["scan"]["extracted_markdown"] == "# Stacking"
    assert d1["scan"]["created_at"].endswith("Z")

    nodes_by_key = {n["canonical_key"]: n for n in d1["nodes"]}
    ens_id = nodes_by_key["ensemble_learning"]["id"]
    ens_doc_id = nodes_by_key["ensemble_learning"]["document_id"]
    assert nodes_by_key["ensemble_learning"]["pos_x"] == 0.21
    assert nodes_by_key["ensemble_learning"]["pos_z"] == 0.62

    with client.application.app_context():
        node_obj = db.session.get(ConceptNode, ens_id)
        node_obj.mastery_status = "MASTERED"
        node_obj.mastery_score = 92
        db.session.commit()

    with patch("app.services.graph_service.AiService.layout_graph", side_effect=AiServiceError("AI down", "SERVICE_UNAVAILABLE", 503)), \
         patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="https://acct.r2.cloudflarestorage.com/view-2"):
        res2 = client.post(
            f"/api/v1/subjects/{sid}/graph/commit",
            headers=headers,
            json={
                "scan_id": scan2["scan_id"],
                "extracted_markdown": "# Boosting",
                "nodes": [
                    {"canonical_key": "ensemble_learning", "title": "Ensemble Learning", "summary": "Updated summary."},
                    {"canonical_key": "boosting", "title": "Boosting", "summary": "Sequential ensemble.", "pos_x": 0.48, "pos_y": 0.38},
                ],
                "edges": [
                    {"source_canonical_key": "boosting", "target_canonical_key": "ensemble_learning", "relation_type": "PART_OF", "weight": 0.95},
                    {"source_canonical_key": "ensemble_learning", "target_canonical_key": "stacking", "relation_type": "PREREQUISITE", "weight": 0.5},
                    {"source_canonical_key": "boosting", "target_canonical_key": "stacking", "relation_type": "RELATED", "weight": 0.8},
                ],
            },
        )
    assert res2.status_code == 200
    d2 = res2.get_json()["data"]
    assert d2["stats"]["nodes_created"] == 1
    assert d2["stats"]["nodes_updated"] == 1
    assert d2["stats"]["total_nodes"] == 3
    assert any("PREREQUISITE cycle" in w for w in d2["warnings"])
    assert any("layout service unavailable" in w for w in d2["warnings"])

    d2_nodes = {n["canonical_key"]: n for n in d2["nodes"]}
    assert d2_nodes["ensemble_learning"]["id"] == ens_id
    assert d2_nodes["ensemble_learning"]["document_id"] == ens_doc_id
    assert d2_nodes["ensemble_learning"]["document_ids"] == [scan1["scan_id"], scan2["scan_id"]]
    assert d2_nodes["ensemble_learning"]["summary"] == "Combine models.\n\nUpdated summary."
    assert any("kept distinct source notes" in w for w in d2["warnings"])
    assert d2_nodes["ensemble_learning"]["mastery_status"] == "MASTERED"
    assert d2_nodes["ensemble_learning"]["mastery_score"] == 92
    assert d2["subject"]["coverage_percent"] == 33

    # Verify GET /subjects/<id>/graph omits extracted_markdown from scans[] and includes file_url
    with patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="https://acct.r2.cloudflarestorage.com/view-graph"):
        get_res = client.get(f"/api/v1/subjects/{sid}/graph", headers=headers)
    assert get_res.status_code == 200
    g = get_res.get_json()["data"]
    assert len(g["nodes"]) == 3
    assert len(g["edges"]) == 3
    assert len(g["scans"]) == 2
    for scan_item in g["scans"]:
        assert "extracted_markdown" not in scan_item
        assert scan_item["file_url"] == "https://acct.r2.cloudflarestorage.com/view-graph"

    # Verify GET /subjects/<id>/scans/<scan_id> includes extracted_markdown + file_url
    with patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="https://acct.r2.cloudflarestorage.com/detail"):
        detail_res = client.get(f"/api/v1/subjects/{sid}/scans/{scan1['scan_id']}", headers=headers)
    assert detail_res.status_code == 200
    detail = detail_res.get_json()["data"]
    assert detail["extracted_markdown"] == "# Stacking"
    source = next(s for s in detail["concepts"] if s["node_id"] == ens_id)
    assert source["source_summary"] == "Combine models."
    assert detail["file_url"] == "https://acct.r2.cloudflarestorage.com/detail"

    # Verify DELETE /subjects/<id>/scans/<scan_id> removes DB row and calls R2 delete
    with patch("app.services.storage_service.StorageService.delete_objects") as mock_del_scan:
        del_scan_res = client.delete(f"/api/v1/subjects/{sid}/scans/{scan1['scan_id']}", headers=headers)
    assert del_scan_res.status_code == 200
    mock_del_scan.assert_called_once()
    assert scan1["storage_key"] in mock_del_scan.call_args.args[1]
    with client.application.app_context():
        assert db.session.get(DocumentScan, scan1["scan_id"]) is None
        node = db.session.get(ConceptNode, ens_id)
        assert node.document_id == scan2["scan_id"]
        assert node.summary == "Updated summary."
        assert node.mastery_score == 92
        assert DocumentConcept.query.filter_by(document_id=scan1["scan_id"]).count() == 0

    # Verify DELETE /subjects/<id> cleans up remaining R2 scan objects
    with patch("app.services.storage_service.StorageService.delete_objects") as mock_del_subj:
        del_subj_res = client.delete(f"/api/v1/subjects/{sid}", headers=headers)
    assert del_subj_res.status_code == 200
    mock_del_subj.assert_called_once()
    assert scan2["storage_key"] in mock_del_subj.call_args.args[1]


def test_source_snapshots_retries_and_reanalysis(client):
    headers = _create_user_headers(client.application, "sources", "sources@example.com")
    sid = client.post("/api/v1/subjects", headers=headers, json={"name": "Graphs"}).json["data"]["id"]
    first, second, third = [_legacy_scan(client, headers, sid, title=str(i))["scan_id"] for i in range(3)]
    url = f"/api/v1/subjects/{sid}"

    def save(scan_id, summary, formula=None, key="Đồ thị"):
        response = client.post(f"{url}/graph/commit", headers=headers, json={
            "scan_id": scan_id, "recompute_layout": False,
            "nodes": [{"canonical_key": key, "title": key, "summary": summary, "formula_latex": formula}],
        })
        assert response.status_code == 200
        return response.json["data"]["nodes"][0]

    with patch("app.services.ai_service.AiService.merge_summaries") as merge, \
            patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="signed"):
        merge.return_value = {"concepts": [{"canonical_key": "do_thi", "summary": "Vertices and edges."}]}
        assert save(first, "Vertices", "V")["document_ids"] == [first]
        merge.assert_not_called()
        node = save(second, "Edges", "E", "do_thi")
        assert node["summary"] == "Vertices and edges."
        assert node["document_ids"] == [first, second]
        assert node["formula_latex"] == "V"
        assert save(second, "Edges", "E", "do_thi") == node
        merge.assert_called_once()
        assert merge.call_args.args[1]["concepts"] == [{"canonical_key": "do_thi", "summaries": ["Vertices", "Edges"]}]
        detail = client.get(f"{url}/scans/{second}", headers=headers).json["data"]["concepts"]
        assert len(detail) == 1 and detail[0]["source_formula_latex"] == "E"
        assert detail[0]["source_summary"] == "Edges"
        assert DocumentConcept.query.count() == 2

        merge.return_value = {"concepts": [{"canonical_key": "wrong", "summary": "Unrelated"}]}
        assert save(third, "Weights")["summary"] == "Vertices\n\nEdges\n\nWeights"
        assert merge.call_args.args[1]["concepts"][0]["summaries"] == ["Vertices", "Edges", "Weights"]
        assert save(second, "Arcs", "A")["summary"] == "Vertices\n\nArcs\n\nWeights"
        assert DocumentConcept.query.count() == 3
        assert save(third, "Stack", key="stack")["document_ids"] == [first, second]
        assert client.get(f"{url}/graph", headers=headers).json["data"]["nodes"][0]["summary"] == "Vertices\n\nArcs"
        with patch("app.services.storage_service.StorageService.delete_objects"):
            assert client.delete(f"{url}/scans/{first}", headers=headers).status_code == 200
            remaining = client.get(f"{url}/graph", headers=headers).json["data"]["nodes"][0]
            assert remaining["formula_latex"] == "A" and remaining["summary"] == "Arcs"
            assert client.delete(f"{url}/scans/{second}", headers=headers).status_code == 200
            remaining_nodes = client.get(f"{url}/graph", headers=headers).json["data"]["nodes"]
            assert [n["canonical_key"] for n in remaining_nodes] == ["stack"]
            assert db.session.get(ConceptNode, node["id"]) is None


def test_identical_and_duplicate_notes_keep_each_scan_without_ai(client):
    headers = _create_user_headers(client.application, "dup", "dup@example.com")
    sid = client.post("/api/v1/subjects", headers=headers, json={"name": "Graphs"}).json["data"]["id"]
    first, second = [_legacy_scan(client, headers, sid)["scan_id"] for _ in range(2)]
    notes = [{"canonical_key": key, "title": "Đồ thị", "summary": text}
             for key, text in [("Đồ thị", "A"), ("do_thi", "B"), ("do_thi", "A")]]
    with patch("app.services.ai_service.AiService.merge_summaries") as merge:
        for scan_id in (first, second):
            response = client.post(f"/api/v1/subjects/{sid}/graph/commit", headers=headers, json={
                "scan_id": scan_id, "recompute_layout": False, "nodes": notes,
            })
            assert response.status_code == 200
        merge.assert_not_called()
        nodes = response.json["data"]["nodes"]
        assert len(nodes) == 1 and nodes[0]["summary"] == "A\n\nB"
        assert nodes[0]["document_ids"] == [first, second]


def test_source_commit_rollback_and_subject_isolation(client):
    from sqlalchemy.exc import SQLAlchemyError

    headers = _create_user_headers(client.application, "txn", "txn@example.com")
    a, b = [client.post("/api/v1/subjects", headers=headers, json={"name": name}).json["data"]["id"]
            for name in ("A", "B")]
    scan_id = _legacy_scan(client, headers, a)["scan_id"]
    payload = {"scan_id": scan_id, "recompute_layout": False,
               "nodes": [{"canonical_key": "graph", "title": "Graph", "summary": "Notes"}]}
    assert client.post(f"/api/v1/subjects/{b}/graph/commit", headers=headers, json=payload).status_code == 404
    with patch.object(db.session, "commit", side_effect=SQLAlchemyError("failure")):
        assert client.post(f"/api/v1/subjects/{a}/graph/commit", headers=headers, json=payload).status_code == 503
    assert DocumentConcept.query.count() == ConceptNode.query.count() == 0
    assert db.session.get(DocumentScan, scan_id).status == "PENDING"


def test_ai_extract_graph_auto_loads_subject_existing_nodes(client):
    headers_a = _create_user_headers(client.application, "ctx-a", "ctxa@example.com")
    headers_b = _create_user_headers(client.application, "ctx-b", "ctxb@example.com")
    subject = client.post("/api/v1/subjects", headers=headers_a, json={"name": "Machine Learning"}).get_json()["data"]
    sid = subject["id"]

    scan1 = _legacy_scan(client, headers_a, sid, title="Slide 1")
    scan2 = _legacy_scan(client, headers_a, sid, title="Slide 2")

    client.post(
        f"/api/v1/subjects/{sid}/graph/commit",
        headers=headers_a,
        json={
            "scan_id": scan1["scan_id"],
            "recompute_layout": False,
            "nodes": [{"canonical_key": "bias", "title": "Bias", "summary": "Error"}],
        },
    )

    forbidden_res = client.post(
        "/api/v1/ai/documents/extract-graph",
        headers=headers_b,
        json={"subject_id": sid, "scan_id": scan2["scan_id"]},
    )
    assert forbidden_res.status_code == 403

    with patch("app.services.storage_service.StorageService.head_object", return_value={"content_length": 1024, "content_type": "image/png"}), \
         patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="https://acct.r2.cloudflarestorage.com/slide2"), \
         patch("app.controllers.ai_controller.AiService.extract_graph", return_value={"nodes": [{"title": "X", "summary": "Text", "canonical_key": "x"}], "edges": []}) as mock_extract:
        ok_res = client.post(
            "/api/v1/ai/documents/extract-graph",
            headers=headers_a,
            json={"subject_id": sid, "scan_id": scan2["scan_id"]},
        )
    assert ok_res.status_code == 200
    forwarded_payload = mock_extract.call_args.args[1]
    assert "subject_id" not in forwarded_payload
    assert forwarded_payload["subject_name"] == "Machine Learning"
    assert forwarded_payload["file_url"] == "https://acct.r2.cloudflarestorage.com/slide2"
    assert forwarded_payload["existing_nodes"] == [{"canonical_key": "bias", "title": "Bias"}]


def test_failed_scan_cannot_be_extracted_or_committed(client):
    headers = _create_user_headers(client.application, "failed-scan", "failed@example.com")
    subject = client.post(
        "/api/v1/subjects", headers=headers, json={"name": "Machine Learning"}
    ).get_json()["data"]
    subject_id = subject["id"]
    scan = _presign_scan(client, headers, subject_id, title="Failed image")

    with client.application.app_context():
        saved_scan = db.session.get(DocumentScan, scan["scan_id"])
        saved_scan.status = "FAILED"
        db.session.commit()

    with patch("app.services.storage_service.StorageService.head_object") as head_object:
        extraction = client.post(
            "/api/v1/ai/documents/extract-graph",
            headers=headers,
            json={"subject_id": subject_id, "scan_id": scan["scan_id"]},
        )
    assert extraction.status_code == 409
    assert extraction.json["code"] == "SCAN_FAILED"
    head_object.assert_not_called()

    commit = client.post(
        f"/api/v1/subjects/{subject_id}/graph/commit",
        headers=headers,
        json={
            "scan_id": scan["scan_id"],
            "nodes": [{"canonical_key": "bias", "title": "Bias", "summary": "Error"}],
        },
    )
    assert commit.status_code == 409
    assert commit.json["code"] == "SCAN_FAILED"
    with client.application.app_context():
        assert db.session.get(DocumentScan, scan["scan_id"]).status == "FAILED"
        assert ConceptNode.query.filter_by(subject_id=subject_id).count() == 0


def test_commit_warm_start_sends_old_positions_and_null_for_new_nodes(client):
    headers = _create_user_headers(client.application, "ws-u", "wsu@example.com")
    subject = client.post("/api/v1/subjects", headers=headers, json={"name": "Machine Learning"}).get_json()["data"]
    sid = subject["id"]

    scan1 = _legacy_scan(client, headers, sid, title="Slide 1")
    scan2 = _legacy_scan(client, headers, sid, title="Slide 2")

    captured_payloads = []

    def _fake_layout(_config, payload):
        captured_payloads.append(payload)
        if len(captured_payloads) == 1:
            return {
                "nodes": [
                    {"canonical_key": "ensemble_learning", "pos_x": 0.21, "pos_y": 0.45, "pos_z": 0.62},
                    {"canonical_key": "stacking", "pos_x": 0.55, "pos_y": 0.65, "pos_z": 0.33},
                ],
                "edges": [],
                "warnings": [],
            }
        return {
            "nodes": [
                {"canonical_key": "ensemble_learning", "pos_x": 0.22, "pos_y": 0.46, "pos_z": 0.61},
                {"canonical_key": "stacking", "pos_x": 0.54, "pos_y": 0.64, "pos_z": 0.34},
                {"canonical_key": "boosting", "pos_x": 0.35, "pos_y": 0.50, "pos_z": 0.72},
            ],
            "edges": [],
            "warnings": [],
        }

    with patch("app.services.graph_service.AiService.layout_graph", side_effect=_fake_layout), \
         patch("app.services.storage_service.StorageService.generate_presigned_download_url", return_value="https://acct.r2.cloudflarestorage.com/view"):
        res1 = client.post(
            f"/api/v1/subjects/{sid}/graph/commit",
            headers=headers,
            json={
                "scan_id": scan1["scan_id"],
                "nodes": [
                    {"canonical_key": "ensemble_learning", "title": "Ensemble Learning", "summary": "Combine", "pos_x": 0.2, "pos_y": 0.4, "pos_z": 0.6},
                    {"canonical_key": "stacking", "title": "Stacking", "summary": "Meta", "pos_x": 0.5, "pos_y": 0.6, "pos_z": 0.3},
                ],
            },
        )
        assert res1.status_code == 200

        res2 = client.post(
            f"/api/v1/subjects/{sid}/graph/commit",
            headers=headers,
            json={
                "scan_id": scan2["scan_id"],
                "nodes": [
                    {"canonical_key": "ensemble_learning", "title": "Ensemble Learning", "summary": "Combine updated"},
                    {"canonical_key": "boosting", "title": "Boosting", "summary": "Sequential", "pos_x": 0.48, "pos_y": 0.38, "pos_z": 0.71},
                ],
            },
        )
        assert res2.status_code == 200

    first_nodes = {n["canonical_key"]: n for n in captured_payloads[0]["nodes"]}
    assert (first_nodes["ensemble_learning"]["pos_x"], first_nodes["ensemble_learning"]["pos_y"], first_nodes["ensemble_learning"]["pos_z"]) == (None, None, None)
    assert (first_nodes["stacking"]["pos_x"], first_nodes["stacking"]["pos_y"], first_nodes["stacking"]["pos_z"]) == (None, None, None)

    second_nodes = {n["canonical_key"]: n for n in captured_payloads[1]["nodes"]}
    assert (second_nodes["ensemble_learning"]["pos_x"], second_nodes["ensemble_learning"]["pos_y"], second_nodes["ensemble_learning"]["pos_z"]) == (0.21, 0.45, 0.62)
    assert (second_nodes["stacking"]["pos_x"], second_nodes["stacking"]["pos_y"], second_nodes["stacking"]["pos_z"]) == (0.55, 0.65, 0.33)
    assert (second_nodes["boosting"]["pos_x"], second_nodes["boosting"]["pos_y"], second_nodes["boosting"]["pos_z"]) == (None, None, None)


def test_scans_cleanup_removes_stale_pending_processing_and_failed_scans(client):
    headers = _create_user_headers(client.application, "cln-u", "clnu@example.com")
    subject = client.post("/api/v1/subjects", headers=headers, json={"name": "Cleanup Subject"}).get_json()["data"]
    sid = subject["id"]

    fresh_dt = utc_now()
    stale_dt = fresh_dt - timedelta(hours=25)

    with client.application.app_context():
        rows = [
            DocumentScan(subject_id=sid, title="stale-pending", storage_key="k/pending.png", status="PENDING", created_at=stale_dt),
            DocumentScan(subject_id=sid, title="stale-processing", storage_key="k/processing.png", status="PROCESSING", created_at=stale_dt),
            DocumentScan(subject_id=sid, title="stale-failed", storage_key="k/failed.png", status="FAILED", created_at=stale_dt),
            DocumentScan(subject_id=sid, title="stale-completed", storage_key="k/completed.png", status="COMPLETED", created_at=stale_dt),
            DocumentScan(subject_id=sid, title="fresh-processing", storage_key="k/fresh.png", status="PROCESSING", created_at=fresh_dt),
        ]
        db.session.add_all(rows)
        db.session.commit()
        ids = {r.title: r.id for r in rows}

    runner = client.application.test_cli_runner()
    with patch("app.services.storage_service.StorageService.delete_objects") as mock_del:
        result = runner.invoke(args=["scans-cleanup"])

    assert result.exit_code == 0
    mock_del.assert_called_once()
    deleted_keys = set(mock_del.call_args.args[1])
    assert deleted_keys == {"k/pending.png", "k/processing.png", "k/failed.png"}

    with client.application.app_context():
        assert db.session.get(DocumentScan, ids["stale-pending"]) is None
        assert db.session.get(DocumentScan, ids["stale-processing"]) is None
        assert db.session.get(DocumentScan, ids["stale-failed"]) is None
        assert db.session.get(DocumentScan, ids["stale-completed"]) is not None
        assert db.session.get(DocumentScan, ids["fresh-processing"]) is not None
