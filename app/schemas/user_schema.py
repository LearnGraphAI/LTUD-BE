from urllib.parse import urlparse
from app.utils.datetime_utils import iso_utc

from marshmallow import RAISE, Schema, ValidationError, fields, validate, validates, validates_schema


def _normalize_optional_text(value: str | None, label: str, max_length: int) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > max_length:
        raise ValidationError(f"{label} must be at most {max_length} characters")
    return trimmed


class UserCreateSchema(Schema):
    class Meta:
        unknown = RAISE

    id = fields.String(required=True, validate=validate.Length(min=1, max=255))
    full_name = fields.String(required=True, validate=validate.Length(min=1, max=255))
    avatar_url = fields.String(allow_none=True, load_default=None)
    university = fields.String(allow_none=True, load_default=None)
    major = fields.String(allow_none=True, load_default=None)


class UserUpdateSchema(Schema):
    class Meta:
        unknown = RAISE

    full_name = fields.String(validate=validate.Length(min=1, max=255))
    avatar_url = fields.String(allow_none=True)
    university = fields.String(allow_none=True)
    major = fields.String(allow_none=True)


class UserMeUpdateSchema(Schema):
    """Validation schema for authenticated profile updates via PUT /users/me."""

    class Meta:
        unknown = RAISE

    full_name = fields.String()
    avatar_url = fields.String(allow_none=True)
    university = fields.String(allow_none=True)
    major = fields.String(allow_none=True)

    @validates("full_name")
    def validate_full_name(self, value, **kwargs):
        trimmed = value.strip()
        if not trimmed or len(trimmed) > 255:
            raise ValidationError("Full name must contain 1-255 characters")

    @validates("avatar_url")
    def validate_avatar_url(self, value, **kwargs):
        normalized = _normalize_optional_text(value, "Avatar URL", 2048)
        if normalized is None:
            return
        if any(ch.isspace() for ch in normalized):
            raise ValidationError("Avatar URL must not contain whitespace")
        parsed = urlparse(normalized)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise ValidationError("Avatar URL must be a valid http or https URL")

    @validates("university")
    def validate_university(self, value, **kwargs):
        _normalize_optional_text(value, "University", 255)

    @validates("major")
    def validate_major(self, value, **kwargs):
        _normalize_optional_text(value, "Major", 255)

    @validates_schema
    def validate_non_empty_payload(self, data, **kwargs):
        if not data:
            raise ValidationError("At least one writable field is required")

    def load(self, data, *, many=None, partial=None, unknown=None):
        result = super().load(data, many=many, partial=partial, unknown=unknown)
        if "full_name" in result:
            result["full_name"] = result["full_name"].strip()
        if "avatar_url" in result:
            result["avatar_url"] = _normalize_optional_text(result["avatar_url"], "Avatar URL", 2048)
        if "university" in result:
            result["university"] = _normalize_optional_text(result["university"], "University", 255)
        if "major" in result:
            result["major"] = _normalize_optional_text(result["major"], "Major", 255)
        return result


def serialize_user(user):
    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "avatar_url": user.avatar_url,
        "university": user.university,
        "major": user.major,
        "auth_provider": user.auth_provider,
        "created_at": iso_utc(user.created_at),
    }
