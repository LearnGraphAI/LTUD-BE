from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from marshmallow import Schema, ValidationError, fields, validate, validates

from app.schemas.diagnostic_schema import MAX_ID

HOURS = ("08:00", "20:00", "21:00")


class Reminder(Schema):
    enabled = fields.Raw(required=True)
    time = fields.String(required=True, validate=validate.OneOf(HOURS))
    timezone = fields.String(required=True, validate=validate.Length(min=1, max=100))

    @validates("enabled")
    def check_enabled(self, value, **kwargs):
        if type(value) is not bool:
            raise ValidationError("Expected a boolean.")

    @validates("timezone")
    def check_timezone(self, value, **kwargs):
        try:
            if not value.isascii() or "\\" in value or ":" in value:
                raise ValueError
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise ValidationError("Expected an IANA timezone.") from exc


class GenerationScope(Schema):
    job_id = fields.Integer(validate=validate.Range(min=1, max=MAX_ID))


class ReviewScope(Schema):
    subject_id = fields.Integer(validate=validate.Range(min=1, max=MAX_ID))


class HistoryScope(ReviewScope):
    page = fields.Integer(load_default=1, validate=validate.Range(min=1, max=1000000))
    limit = fields.Integer(load_default=20, validate=validate.Range(min=1, max=100))
