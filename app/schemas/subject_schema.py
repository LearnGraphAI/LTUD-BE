import re
from app.utils.datetime_utils import iso_utc
from marshmallow import RAISE, Schema, ValidationError, fields, validates, validates_schema


HEX_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _normalize_optional_text(value: str | None, label: str, max_length: int) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > max_length:
        raise ValidationError(f"{label} must be at most {max_length} characters")
    return trimmed


class _BaseSubjectSchema(Schema):
    class Meta:
        unknown = RAISE

    name = fields.String()
    code = fields.String(allow_none=True)
    description = fields.String(allow_none=True)
    color_hex = fields.String()
    coverage_percent = fields.Integer(strict=True)

    @validates("name")
    def validate_name(self, value, **kwargs):
        trimmed = value.strip()
        if not trimmed or len(trimmed) > 255:
            raise ValidationError("Subject name must contain 1-255 characters")

    @validates("code")
    def validate_code(self, value, **kwargs):
        _normalize_optional_text(value, "Subject code", 64)

    @validates("description")
    def validate_description(self, value, **kwargs):
        _normalize_optional_text(value, "Description", 2000)

    @validates("color_hex")
    def validate_color_hex(self, value, **kwargs):
        if not HEX_COLOR_PATTERN.fullmatch(value.strip()):
            raise ValidationError("Color hex must match #RRGGBB")

    @validates("coverage_percent")
    def validate_coverage_percent(self, value, **kwargs):
        if not 0 <= value <= 100:
            raise ValidationError("Coverage percent must be between 0 and 100")

    def _normalize_fields(self, result: dict) -> dict:
        if "name" in result:
            result["name"] = result["name"].strip()
        if "code" in result:
            result["code"] = _normalize_optional_text(result["code"], "Subject code", 64)
        if "description" in result:
            result["description"] = _normalize_optional_text(result["description"], "Description", 2000)
        if "color_hex" in result:
            result["color_hex"] = result["color_hex"].strip().upper()
        return result


class SubjectCreateSchema(_BaseSubjectSchema):
    name = fields.String(required=True)
    code = fields.String(allow_none=True, load_default=None)
    description = fields.String(allow_none=True, load_default=None)
    color_hex = fields.String(load_default="#4F46E5")
    coverage_percent = fields.Integer(strict=True, load_default=0)

    def load(self, data, *, many=None, partial=None, unknown=None):
        return self._normalize_fields(super().load(data, many=many, partial=partial, unknown=unknown))


class SubjectUpdateSchema(_BaseSubjectSchema):
    @validates_schema
    def validate_non_empty(self, data, **kwargs):
        if not data:
            raise ValidationError("At least one writable field is required")

    def load(self, data, *, many=None, partial=None, unknown=None):
        return self._normalize_fields(super().load(data, many=many, partial=partial, unknown=unknown))


def serialize_subject(subject, document_count: int = 0, gap_count: int = 0) -> dict:
    return {
        "id": subject.id,
        "user_id": subject.user_id,
        "name": subject.name,
        "code": subject.code,
        "description": subject.description,
        "color_hex": subject.color_hex,
        "coverage_percent": subject.coverage_percent,
        "document_count": int(document_count),
        "gap_count": int(gap_count),
        "created_at": iso_utc(subject.created_at),
        "updated_at": iso_utc(subject.updated_at),
    }
