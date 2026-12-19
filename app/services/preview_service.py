"""Stage extraction results separately from the subject's committed graph."""

from marshmallow import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.repositories.graph_repository import GraphRepository
from app.services.graph_errors import GraphServiceError
from app.schemas.graph_schema import GraphCommitRequestSchema, serialize_scan, serialize_user_preview
from app.schemas.summary_schema import DocumentSummarySchema
from app.services.ai_service import AiService, AiServiceError
from app.services.scan_cleanup import SCAN_TTL, download_ttl, expired
from app.services.storage_service import StorageService, StorageServiceError
from app.services.subject_service import SubjectService
from app.utils.datetime_utils import iso_utc, utc_now

MAX_USER_PREVIEWS = 5

DIAGNOSTICS = ("warnings", "total_pages", "pages_processed", "vision_fallback_pages",
               "ocr_engines_used", "ocr_engine_used", "used_vision_fallback")


def _scan(subject_id, scan_id, *, lock=False):
    scan = GraphRepository.lock_scan(scan_id, subject_id) if lock else GraphRepository.get_scan(scan_id)
    if scan is None or scan.subject_id != subject_id:
        raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND")
    if scan.status == "FAILED":
        raise GraphServiceError("Failed document scan cannot be reused", "SCAN_FAILED")
    if expired(scan):
        raise GraphServiceError("Scan expired", "SCAN_EXPIRED")
    return scan


def _preview(subject_id, scan_id):
    scan = _scan(subject_id, scan_id)
    if scan.status != "PREVIEW" or not scan.preview_data:
        raise GraphServiceError("Scan has no active preview", "SCAN_NOT_IN_PREVIEW")
    return scan


def check_preview_capacity(actor_id: str) -> None:
    if GraphRepository.count_preview_slots(actor_id, utc_now()) >= MAX_USER_PREVIEWS:
        raise GraphServiceError(
            f"At most {MAX_USER_PREVIEWS} previews can be open. Confirm or cancel a preview, "
            "or wait for one to expire.", "PREVIEW_LIMIT_REACHED",
        )


def _render(scan, config):
    ttl = download_ttl(scan, config)
    return {
        **scan.preview_data,
        "scan_id": scan.id, "subject_id": scan.subject_id, "document_title": scan.title,
        "status": scan.status, "expires_at": iso_utc(scan.expires_at),
        "document_summary": scan.document_summary, "extracted_markdown": scan.extracted_markdown,
        "file_url": StorageService.generate_presigned_download_url(config, scan.storage_key, expires_in=ttl) if ttl else None,
    }


def get_user_previews(actor_id: str) -> dict:
    rows = GraphRepository.list_user_previews(actor_id, utc_now())
    return {"total": len(rows), "previews": [serialize_user_preview(row) for row in rows]}


def get_previews(subject_id: int, actor_id: str, config: dict, scan_id: int | None = None) -> dict:
    SubjectService.get_subject(subject_id, actor_id)
    if scan_id is None:
        return {"previews": [serialize_scan(s) for s in GraphRepository.list_previews(subject_id, utc_now())]}
    return _render(_preview(subject_id, scan_id), config)


def _validate(scan_id, data):
    if not isinstance(data, dict):
        raise AiServiceError("Invalid extraction response")
    if not data.get("nodes"):
        raise GraphServiceError("No concepts extracted", "NO_CONCEPTS")
    try:
        graph = GraphCommitRequestSchema().load({
            "scan_id": scan_id, "nodes": data["nodes"], "edges": data.get("edges", []),
            "extracted_markdown": data.get("extracted_markdown"),
        })
    except ValidationError as exc:
        raise AiServiceError("AI service returned an invalid graph") from exc
    preview = {key: data[key] for key in DIAGNOSTICS if key in data}
    preview.update(nodes=graph["nodes"], edges=graph["edges"])
    summary = data.get("document_summary")
    if summary is not None:
        try:
            summary = DocumentSummarySchema().load(summary)
        except ValidationError:
            summary = None
            preview.setdefault("warnings", []).append("Invalid document summary; retained the extracted graph")
    return preview, graph["extracted_markdown"] or "", summary


def _finish(subject_id, scan_id, data, config):
    preview, markdown, summary = _validate(scan_id, data)
    GraphRepository.lock_subject(subject_id)
    scan = _scan(subject_id, scan_id, lock=True)
    if scan.status != "PROCESSING":
        raise GraphServiceError("Extraction interrupted", "SCAN_STATE_CHANGED")
    scan.status = "PREVIEW"
    scan.preview_data = preview
    scan.extracted_markdown = markdown
    scan.document_summary = summary
    scan.expires_at = utc_now() + SCAN_TTL
    result = _render(scan, config)
    db.session.commit()
    return result


def _require_extractable(scan):
    # Before revision 0006 successful extractions remained PROCESSING without a deadline.
    # They have no saved graph and can be re-extracted from the original upload.
    if scan.status == "PROCESSING" and scan.expires_at is None:
        return
    if scan.status != "PENDING":
        raise GraphServiceError("Scan cannot be extracted", "SCAN_STATE_CHANGED")


def extract_preview(values: dict, actor_id: str, require_pdf: bool, config: dict) -> dict:
    subject_id, scan_id = values["subject_id"], values["scan_id"]
    subject, _, _ = SubjectService.get_subject(subject_id, actor_id)
    scan = _scan(subject_id, scan_id)
    is_pdf = scan.mime_type == "application/pdf"
    if require_pdf and not is_pdf:
        raise GraphServiceError("Request validation failed", "VALIDATION_ERROR",
                                  {"scan_id": ["Scan is not a PDF document"]})
    if scan.status == "PREVIEW":
        return _render(scan, config)
    _require_extractable(scan)
    check_preview_capacity(actor_id)

    key = scan.storage_key
    size = int(StorageService.head_object(config, key).get("content_length", 0))
    if size <= 0:
        raise GraphServiceError("Uploaded document file is empty", "EMPTY_FILE")
    limit = int(config.get("MAX_SCAN_PDF_SIZE_BYTES", 20 * 1024 * 1024) if is_pdf
                else config.get("MAX_SCAN_IMAGE_SIZE_BYTES", 5 * 1024 * 1024))
    if size > limit:
        raise GraphServiceError(f"File size exceeds maximum limit of {limit} bytes",
                                  "FILE_TOO_LARGE" if is_pdf else "IMAGE_TOO_LARGE")

    existing = {item["canonical_key"]: item for item in values["existing_nodes"]}
    for node in GraphRepository.list_nodes_by_subject(subject_id):
        existing.setdefault(node.canonical_key, {"canonical_key": node.canonical_key, "title": node.title})
    payload = {"subject_name": subject.name.strip(), "document_title": scan.title,
               "existing_nodes": list(existing.values())[:500]}
    if not is_pdf:
        payload["mime_type"] = scan.mime_type

    # Serialize admission after R2 HEAD. PROCESSING reserves capacity until the
    # transaction that publishes the preview, fails the scan, or removes it.
    GraphRepository.lock_preview_owner(actor_id)
    scan = _scan(subject_id, scan_id, lock=True)
    _require_extractable(scan)
    check_preview_capacity(actor_id)
    scan.file_size_bytes = size
    scan.status = "PROCESSING"
    scan.expires_at = utc_now() + SCAN_TTL
    db.session.commit()
    try:
        payload["file_url"] = StorageService.generate_presigned_download_url(config, key, expires_in=300)
        extract = AiService.extract_graph_pdf if is_pdf else AiService.extract_graph
        return _finish(subject_id, scan_id, extract(config, payload), config)
    except (AiServiceError, StorageServiceError, GraphServiceError, SQLAlchemyError):
        db.session.rollback()
        current = GraphRepository.lock_scan(scan_id, subject_id)
        if current and current.status == "PROCESSING":
            current.status = "FAILED"
        db.session.commit()
        raise
