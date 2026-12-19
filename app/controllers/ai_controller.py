from flask import current_app
from marshmallow import ValidationError

from app.extensions import db
from app.repositories.graph_repository import GraphRepository
from app.schemas.ai_schema import ExtractGraphRequestSchema, LayoutGraphRequestSchema
from app.services.ai_service import AiService, AiServiceError
from app.services.storage_service import StorageService, StorageServiceError
from app.services.subject_service import SubjectService, SubjectServiceError
from app.utils.response import error_response, success_response


def _resolve_subject_context(subject_id: int, actor_id: str | None, client_existing: list[dict]):
    if actor_id is None:
        raise SubjectServiceError("Authorization required", "UNAUTHORIZED", 401)

    subject, _doc_count, _gap_count = SubjectService.get_subject(subject_id, actor_id)
    merged: dict[str, dict] = {}
    for item in client_existing:
        merged[item["canonical_key"]] = item

    for node in GraphRepository.list_nodes_by_subject(subject_id):
        merged.setdefault(
            node.canonical_key,
            {"canonical_key": node.canonical_key, "title": node.title},
        )

    return subject.name.strip(), list(merged.values())[:500]


def _extract_from_scan(payload, actor_id: str | None = None, require_pdf: bool = False):
    try:
        values = ExtractGraphRequestSchema().load(payload)
    except ValidationError as exc:
        return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)

    subject_id = values["subject_id"]
    scan_id = values["scan_id"]

    try:
        resolved_name, merged_existing = _resolve_subject_context(
            subject_id,
            actor_id,
            values.get("existing_nodes", []),
        )
    except SubjectServiceError as exc:
        return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

    scan = GraphRepository.get_scan(scan_id)
    if scan is None or scan.subject_id != subject_id:
        return error_response("Document scan was not found", "SCAN_NOT_FOUND", 404)
    if scan.status == "FAILED":
        return error_response("Failed document scan cannot be reused", "SCAN_FAILED", 409)

    is_pdf = scan.mime_type == "application/pdf"
    if require_pdf and not is_pdf:
        return error_response(
            "Request validation failed",
            "VALIDATION_ERROR",
            422,
            {"scan_id": ["Scan is not a PDF document"]},
        )

    try:
        meta = StorageService.head_object(current_app.config, scan.storage_key)
    except StorageServiceError as exc:
        return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

    actual_size = int(meta.get("content_length", 0))
    if actual_size <= 0:
        return error_response("Uploaded document file is empty", "EMPTY_FILE", 400)

    max_bytes = (
        int(current_app.config.get("MAX_SCAN_PDF_SIZE_BYTES", 20 * 1024 * 1024))
        if is_pdf
        else int(current_app.config.get("MAX_SCAN_IMAGE_SIZE_BYTES", 5 * 1024 * 1024))
    )
    if actual_size > max_bytes:
        err_code = "FILE_TOO_LARGE" if is_pdf else "IMAGE_TOO_LARGE"
        return error_response(f"File size exceeds maximum limit of {max_bytes} bytes", err_code, 413)

    scan.file_size_bytes = actual_size
    scan.status = "PROCESSING"
    db.session.commit()

    try:
        ai_fetch_url = StorageService.generate_presigned_download_url(
            current_app.config,
            scan.storage_key,
            expires_in=300,
        )
        download_url = StorageService.generate_presigned_download_url(
            current_app.config,
            scan.storage_key,
        )
    except StorageServiceError as exc:
        scan.status = "FAILED"
        db.session.commit()
        return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

    upstream_payload = {
        "subject_name": resolved_name,
        "document_title": scan.title,
        "file_url": ai_fetch_url,
        "existing_nodes": merged_existing,
    }
    if not is_pdf:
        upstream_payload["mime_type"] = scan.mime_type

    try:
        if is_pdf:
            data = AiService.extract_graph_pdf(current_app.config, upstream_payload)
        else:
            data = AiService.extract_graph(current_app.config, upstream_payload)
    except AiServiceError as exc:
        scan.status = "FAILED"
        db.session.commit()
        return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

    result = dict(data) if isinstance(data, dict) else {"result": data}
    result["scan_id"] = scan.id
    result["file_url"] = download_url

    return success_response(
        data=result,
        message="PDF knowledge graph extracted successfully" if is_pdf else "Knowledge graph extracted successfully",
        code="SUCCESS",
        status_code=200,
    )


class AiController:
    @staticmethod
    def extract_graph(payload, actor_id: str | None = None):
        return _extract_from_scan(payload, actor_id=actor_id, require_pdf=False)

    @staticmethod
    def extract_graph_pdf(payload, actor_id: str | None = None):
        return _extract_from_scan(payload, actor_id=actor_id, require_pdf=True)

    @staticmethod
    def layout_graph(payload):
        try:
            values = LayoutGraphRequestSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)

        try:
            data = AiService.layout_graph(current_app.config, values)
        except AiServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

        return success_response(
            data=data,
            message="Knowledge graph layout computed successfully",
            code="SUCCESS",
            status_code=200,
        )
