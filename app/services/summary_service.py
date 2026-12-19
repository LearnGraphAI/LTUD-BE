"""Generate from committed sources on demand. Do not hold database locks during AI calls."""

from marshmallow import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.learning import DocumentScan, Subject
from app.repositories.graph_repository import GraphRepository
from app.services.graph_errors import GraphServiceError
from app.schemas.summary_schema import DocumentSummarySchema, SubjectSummarySchema
from app.services.ai_service import AiService, AiServiceError
from app.services.subject_service import SubjectService, SubjectServiceError
from app.utils.datetime_utils import iso_utc, utc_now


def _owned(subject_id: int, actor_id: str) -> Subject:
    return SubjectService.get_subject(subject_id, actor_id)[0]


def _scan(subject_id: int, scan_id: int) -> DocumentScan:
    scan = GraphRepository.get_scan(scan_id)
    if scan is None or scan.subject_id != subject_id:
        raise GraphServiceError("Document scan was not found", "SCAN_NOT_FOUND")
    if scan.status != "COMPLETED":
        raise GraphServiceError("Commit the scan first", "SCAN_NOT_COMPLETED")
    return scan


def _source(scan: DocumentScan) -> dict:
    markdown = (scan.extracted_markdown or "").strip()
    if not markdown:
        notes = GraphRepository.list_sources(scan.subject_id, scan.id)
        markdown = "\n\n".join(
            "\n".join(filter(None, (note.source_summary, note.source_formula_latex))) for note in notes
        ).strip()
    if not markdown:
        raise GraphServiceError("No readable scan content", "SUMMARY_SOURCE_EMPTY",
                                  {"scan_id": [str(scan.id)]})
    return {"document_title": scan.title, "extracted_markdown": markdown}


def _validated(data: dict, key: str, schema) -> dict:
    try:
        return schema.load(data.get(key) if isinstance(data, dict) else None)
    except ValidationError as exc:
        raise AiServiceError("AI service returned an invalid summary") from exc


def _changed() -> GraphServiceError:
    return GraphServiceError("Source material changed during generation. Retry the request.",
                               "SUMMARY_SOURCE_CHANGED")


def _document(subject_id: int, scan_id: int, actor_id: str, config: dict) -> dict:
    _owned(subject_id, actor_id)
    scan = _scan(subject_id, scan_id)
    if scan.document_summary is not None:
        return {"scan_id": scan_id, "document_summary": scan.document_summary, "cached": True}

    source = _source(scan)
    db.session.rollback()
    result = AiService.summarize_document(config, source)
    summary = _validated(result, "document_summary", DocumentSummarySchema())
    GraphRepository.lock_subject(subject_id)
    subject = _owned(subject_id, actor_id)
    scan = _scan(subject_id, scan_id)
    if source != _source(scan):
        raise _changed()
    if scan.document_summary is not None:
        return {"scan_id": scan_id, "document_summary": scan.document_summary, "cached": True}
    scan.document_summary = summary
    subject.invalidate_summary()
    db.session.commit()
    return {"scan_id": scan_id, "document_summary": summary, "cached": False}


def _snapshot(subject: Subject) -> dict:
    return {
        "subject_name": subject.name,
        "documents": [
            {"document_id": scan.id, "document_title": scan.title, "document_summary": scan.document_summary}
            for scan in GraphRepository.completed_scans(subject.id)
        ],
    }


def _subject_result(subject: Subject, cached: bool) -> dict:
    return {"subject_id": subject.id, "subject_summary": subject.subject_summary,
            "summary_updated_at": iso_utc(subject.summary_updated_at), "cached": cached}


def _subject(subject_id: int, actor_id: str, config: dict) -> dict:
    subject = _owned(subject_id, actor_id)
    if not subject.summary_dirty and subject.subject_summary is not None:
        return _subject_result(subject, True)

    source = _snapshot(subject)
    if not source["documents"]:
        raise GraphServiceError("No completed documents", "NO_COMPLETED_DOCUMENTS",
                                  {"subject_id": ["Commit at least one document first"]})
    if len(source["documents"]) > 500:
        raise GraphServiceError("Subject exceeds summary limit", "VALIDATION_ERROR",
                                  {"subject_id": ["At most 500 completed documents are supported"]})
    for doc in source["documents"]:
        if doc["document_summary"] is None:
            # Persist successful backfills even if a later document or the final synthesis fails.
            data = _document(subject_id, doc["document_id"], actor_id, config)
            doc["document_summary"] = data["document_summary"]

    db.session.rollback()
    result = AiService.summarize_subject(config, source)
    summary = _validated(result, "subject_summary", SubjectSummarySchema())
    if summary["source_document_ids"] != [doc["document_id"] for doc in source["documents"]]:
        raise AiServiceError("Unexpected subject summary sources")

    GraphRepository.lock_subject(subject_id)
    subject = _owned(subject_id, actor_id)
    if _snapshot(subject) != source:
        raise _changed()
    if not subject.summary_dirty and subject.subject_summary is not None:
        return _subject_result(subject, True)
    subject.subject_summary = summary
    subject.summary_updated_at = utc_now()
    subject.summary_dirty = False
    response = _subject_result(subject, False)
    db.session.commit()
    return response


def get_summary(subject_id: int, actor_id: str, config: dict, scan_id: int | None = None) -> dict:
    try:
        if scan_id is not None:
            return _document(subject_id, scan_id, actor_id, config)
        return _subject(subject_id, actor_id, config)
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise GraphServiceError("Database unavailable", "DATABASE_UNAVAILABLE") from exc
    except (AiServiceError, SubjectServiceError, GraphServiceError):
        db.session.rollback()
        raise
