from marshmallow import RAISE, Schema, fields, validate, validates, ValidationError

from app.utils.datetime_utils import iso_utc
from app.schemas.summary_schema import DocumentSummarySchema

ALLOWED_RELATION_TYPES = ("PREREQUISITE", "PART_OF", "RELATED")
ALLOWED_SCAN_UPLOAD_MIME_TYPES = ("image/jpeg", "image/jpg", "image/png", "image/webp", "application/pdf")


class PresignScanUploadRequestSchema(Schema):
    class Meta:
        unknown = RAISE

    document_title = fields.String(required=True, validate=validate.Length(min=1, max=255))
    filename = fields.String(allow_none=True, load_default=None, validate=validate.Length(min=1, max=255))
    mime_type = fields.String(required=True, validate=validate.OneOf(ALLOWED_SCAN_UPLOAD_MIME_TYPES))
    file_size_bytes = fields.Integer(required=True, validate=validate.Range(min=1))


class RenameScanRequestSchema(Schema):
    document_title = fields.String(required=True, validate=validate.Length(min=1, max=255))

    @validates("document_title")
    def validate_title(self, value, **kwargs):
        if not value.strip() or "\x00" in value:
            raise ValidationError("Document title must contain text and cannot contain null characters.")


class CommitNodeSchema(Schema):
    class Meta:
        unknown = RAISE

    canonical_key = fields.String(required=True, validate=validate.Length(min=1, max=128))
    title = fields.String(required=True, validate=validate.Length(min=1, max=255))
    # Up to 10 PDF pages can each contribute a 2,000-character concept note.
    summary = fields.String(required=True, validate=validate.Length(min=1, max=22000))
    formula_latex = fields.String(allow_none=True, load_default=None, validate=validate.Length(max=2000))
    category = fields.String(allow_none=True, load_default=None, validate=validate.Length(max=120))
    level = fields.Integer(allow_none=True, load_default=None)
    tier = fields.String(allow_none=True, load_default=None)
    suggested_radius_dp = fields.Float(allow_none=True, load_default=None)
    pos_x = fields.Float(load_default=0.5, validate=validate.Range(min=0.0, max=1.0))
    pos_y = fields.Float(load_default=0.5, validate=validate.Range(min=0.0, max=1.0))
    pos_z = fields.Float(load_default=0.5, validate=validate.Range(min=0.0, max=1.0))

    @validates("summary")
    def validate_summary(self, value, **kwargs):
        if not value.strip():
            raise ValidationError("Summary cannot be blank.")


class CommitEdgeSchema(Schema):
    class Meta:
        unknown = RAISE

    source_canonical_key = fields.String(required=True, validate=validate.Length(min=1, max=128))
    target_canonical_key = fields.String(required=True, validate=validate.Length(min=1, max=128))
    relation_type = fields.String(load_default="PREREQUISITE", validate=validate.OneOf(ALLOWED_RELATION_TYPES))
    weight = fields.Float(load_default=1.0, validate=validate.Range(min=0.0, max=1.0))


class SubmitPreviewSchema(Schema):
    scan_id = fields.Integer(strict=True, required=True, validate=validate.Range(min=1))


class GraphCommitRequestSchema(Schema):
    class Meta:
        unknown = RAISE

    scan_id = fields.Integer(required=True, validate=validate.Range(min=1))
    document_title = fields.String(allow_none=True, load_default=None, validate=validate.Length(min=1, max=255))
    extracted_markdown = fields.String(allow_none=True, load_default="")
    document_summary = fields.Nested(DocumentSummarySchema, allow_none=True)
    nodes = fields.List(fields.Nested(CommitNodeSchema), required=True, validate=validate.Length(min=1, max=500))
    edges = fields.List(fields.Nested(CommitEdgeSchema), load_default=list, validate=validate.Length(max=2000))
    recompute_layout = fields.Boolean(load_default=True)


def serialize_user_preview(row) -> dict:
    return {
        "id": row.id,
        "subject_id": row.subject_id,
        "subject_name": row.subject_name,
        "title": row.title,
        "mime_type": row.mime_type,
        "status": row.status,
        "created_at": iso_utc(row.created_at),
        "expires_at": iso_utc(row.expires_at),
    }


def serialize_scan(scan, file_url: str | None = None, include_markdown: bool = False) -> dict:
    payload = {
        "id": scan.id,
        "subject_id": scan.subject_id,
        "title": scan.title,
        "storage_key": scan.storage_key,
        "file_url": file_url,
        "mime_type": scan.mime_type,
        "file_size_bytes": scan.file_size_bytes,
        "original_filename": scan.original_filename,
        "status": scan.status,
        "expires_at": iso_utc(scan.expires_at),
        "confirmed_at": iso_utc(scan.confirmed_at),
        "created_at": iso_utc(scan.created_at),
    }
    if include_markdown:
        payload["extracted_markdown"] = scan.extracted_markdown
        payload["document_summary"] = scan.document_summary
    return payload


def serialize_source(source) -> dict:
    return {
        "node_id": source.node_id,
        "source_summary": source.source_summary,
        "source_formula_latex": source.source_formula_latex,
        "created_at": iso_utc(source.created_at),
    }


def serialize_node(node, metrics: dict | None = None, document_ids: list[int] | None = None) -> dict:
    m = metrics or {}
    return {
        "id": node.id,
        "subject_id": node.subject_id,
        "document_id": node.document_id,
        "document_ids": document_ids or [],
        "canonical_key": node.canonical_key,
        "title": node.title,
        "summary": node.summary,
        "formula_latex": node.formula_latex,
        "mastery_status": node.mastery_status,
        "mastery_score": node.mastery_score,
        "pos_x": node.pos_x,
        "pos_y": node.pos_y,
        "pos_z": node.pos_z,
        "level": m.get("level", 0),
        "tier": m.get("tier", "MUTED"),
        "suggested_radius_dp": m.get("suggested_radius_dp", 3.8),
        "last_reviewed_at": iso_utc(node.last_reviewed_at),
        "next_review_at": iso_utc(node.next_review_at),
        "created_at": iso_utc(node.created_at),
    }


def serialize_edge(edge, key_by_id: dict[int, str] | None = None) -> dict:
    keys = key_by_id or {}
    return {
        "id": edge.id,
        "subject_id": edge.subject_id,
        "source_node_id": edge.source_node_id,
        "target_node_id": edge.target_node_id,
        "source_canonical_key": keys.get(edge.source_node_id),
        "target_canonical_key": keys.get(edge.target_node_id),
        "relation_type": edge.relation_type,
        "weight": edge.weight,
    }
