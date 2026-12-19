"""Check the public graph contract against actual responses, without calling R2 or AI."""

from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft4Validator, FormatChecker

from app.services.ai_service import AiService
from tests.test_ai_proxy import _mock_ai_response
from tests.test_graph import _create_user_headers, _presign_scan, client
from tests.test_scan_previews import EXTRACT, USER_PREVIEWS, scans
from tests.test_summaries import synthesize


ENVELOPE = {"success", "code", "message", "data", "errors", "meta"}


def _json_schema(value):
    # Swagger 2 represents nullable properties with an extension to draft 4.
    if isinstance(value, list):
        return [_json_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    schema = {key: _json_schema(item) for key, item in value.items()}
    if schema.get("x-nullable") and "type" in schema:
        schema["type"] = [schema["type"], "null"]
    return schema


def test_graph_operations_are_protected_and_documented(client, scans):
    _, sid, _, scan_id, *_ = scans
    other = _create_user_headers(client.application, "other", "other@example.org")
    assert client.get("/apidocs/").status_code == 200
    spec = client.get("/apispec_1.json").json
    contract = (Path(__file__).parents[1] / "docs/project/API_CONTRACT.md").read_text(encoding="utf8")
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            if not {"Graph", "AI"}.intersection(operation.get("tags", [])):
                continue
            assert f"{method.upper()} `{path.removeprefix('/api/v1')}`" in contract
            assert operation["security"] == [{"Bearer": []}]
            assert "401" in operation["responses"]
            for status, response in operation["responses"].items():
                name = response["schema"]["$ref"].split("/")[-1]
                assert name in spec["definitions"]
                if int(status) >= 400:
                    assert name == "Envelope"
            url = path.format(subject_id=sid, scan_id=scan_id)
            response = client.open(url, method=method.upper())
            assert response.status_code == 401 and set(response.json) == ENVELOPE
            assert response.json["data"] is response.json["meta"] is None
            if method == "get" and "{subject_id}" in path:
                forbidden = client.get(url, headers=other)
                assert forbidden.status_code == 403 and forbidden.json["code"] == "FORBIDDEN"
                assert forbidden.json["data"] is None


def test_real_responses_match_generated_schemas(client, scans):
    headers, sid, _, scan_id, _, ai, *_ = scans
    paths = client.get("/apispec_1.json").json
    definitions = _json_schema(paths["definitions"])
    prefix = "/api/v1/subjects/{subject_id}"
    scan = prefix + "/scans/{scan_id}"

    def check(method, path, payload=None):
        url = path.format(subject_id=sid, scan_id=scan_id)
        response = client.open(url, method=method, headers=headers, json=payload)
        assert response.status_code in (200, 201), response.json
        assert response.is_json and set(response.json) == ENVELOPE
        assert response.json["success"] is True and response.json["errors"] is None
        operation = paths["paths"][path][method.lower()]
        schema = operation["responses"][str(response.status_code)]["schema"]
        validator = Draft4Validator({**schema, "definitions": definitions}, format_checker=FormatChecker())
        validator.validate(response.json)
        result = response.json["data"]
        if result is not None:
            name = schema["$ref"].split("/")[-1]
            documented = definitions[name]["allOf"][1]["properties"]["data"]["properties"]
            assert result.keys() <= documented.keys()
        return result

    with patch("app.services.storage_service.StorageService.generate_presigned_upload_url",
               return_value=("https://example.org/upload", 300)):
        check("POST", prefix + "/scans/presign-upload",
              {"document_title": "BFS", "mime_type": "image/png", "file_size_bytes": 1024})
    ai.return_value = {**ai.return_value, "nodes": [
        *ai.return_value["nodes"], {"canonical_key": "queue", "title": "Queue", "summary": "FIFO"},
    ], "edges": [{"source_canonical_key": "queue", "target_canonical_key": "bfs"}]}
    check("POST", EXTRACT, {"scan_id": scan_id, "subject_id": sid})
    pdf_id = _presign_scan(client, headers, sid, mime_type="application/pdf")["scan_id"]
    pdf = {**ai.return_value, "total_pages": 2, "pages_processed": 2, "vision_fallback_pages": [],
           "ocr_engines_used": ["local"], "document_summary": None}
    with patch.object(AiService, "extract_graph_pdf", return_value=pdf):
        check("POST", EXTRACT + "-pdf", {"scan_id": pdf_id, "subject_id": sid})
    layout = {"nodes": [{"canonical_key": "bfs", "pos_x": 0.5, "pos_y": 0.5, "pos_z": 0.5,
                         "level": 0, "tier": "PRIMARY", "suggested_radius_dp": 5.0}], "edges": [], "warnings": []}
    with patch.object(AiService, "layout_graph", return_value=layout):
        check("POST", "/api/v1/ai/graph/layout", {"nodes": [{"canonical_key": "bfs"}]})
    check("GET", USER_PREVIEWS)
    check("GET", prefix + "/scans/previews")
    check("GET", scan + "/preview")
    check("POST", prefix + "/graph/commit", {"scan_id": scan_id})
    check("GET", prefix + "/graph")
    check("GET", scan)
    assert check("GET", scan + "/summary")["cached"] is True
    with patch.object(AiService, "summarize_subject", side_effect=synthesize):
        assert check("GET", prefix + "/summary")["cached"] is False
        assert check("GET", prefix + "/summary")["cached"] is True
    assert check("DELETE", scan) is None


def test_nested_validation_and_upstream_errors_are_safe(client, scans):
    headers, sid, _, scan_id, *_ = scans
    payload = {"subject_id": sid, "scan_id": scan_id}
    invalid = client.post(EXTRACT, headers=headers, json={**payload, "existing_nodes": [{}]})
    assert invalid.status_code == 422
    assert set(invalid.json["errors"]) == {"existing_nodes.0.canonical_key", "existing_nodes.0.title"}
    assert all(isinstance(messages, list) for messages in invalid.json["errors"].values())

    pdf = _presign_scan(client, headers, sid, mime_type="application/pdf")["scan_id"]
    upstream = _mock_ai_response(503, {"success": False, "code": "AI_SERVICE_ERROR",
                                       "message": "private diagnostic", "errors": ["internal details"]})
    with patch("app.services.ai_service.requests.post", return_value=upstream):
        failed = client.post(EXTRACT + "-pdf", headers=headers, json={**payload, "scan_id": pdf})
    assert failed.status_code == 503 and failed.json["code"] == "AI_SERVICE_ERROR"
    assert set(failed.json) == ENVELOPE and failed.json["success"] is False
    assert failed.json["errors"] is failed.json["data"] is failed.json["meta"] is None
    assert "private diagnostic" not in failed.json["message"]
