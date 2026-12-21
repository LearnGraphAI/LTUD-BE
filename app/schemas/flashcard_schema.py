from marshmallow import RAISE, Schema, ValidationError, fields, validate, validates
from app.utils.datetime_utils import iso_utc


def _validate_nonblank(value: str, label: str, max_length: int) -> str:
    trimmed = value.strip()
    if not trimmed or len(trimmed) > max_length:
        raise ValidationError(f"{label} must contain 1-{max_length} characters")
    return trimmed


class FlashcardCreateSchema(Schema):
    class Meta:
        unknown = RAISE

    subject_id = fields.Integer(required=True, strict=True)
    node_id = fields.Integer(allow_none=True, strict=True, load_default=None)
    front = fields.String(required=True)
    back = fields.String(required=True)
    difficulty = fields.Integer(strict=True, load_default=2)
    is_suspended = fields.Boolean(truthy={True}, falsy={False}, load_default=False)

    @validates("subject_id")
    def validate_subject_id(self, value, **kwargs):
        if value <= 0:
            raise ValidationError("subject_id must be a positive integer")

    @validates("node_id")
    def validate_node_id(self, value, **kwargs):
        if value is not None and value <= 0:
            raise ValidationError("node_id must be a positive integer")

    @validates("front")
    def validate_front(self, value, **kwargs):
        _validate_nonblank(value, "Front", 2000)

    @validates("back")
    def validate_back(self, value, **kwargs):
        _validate_nonblank(value, "Back", 5000)

    @validates("difficulty")
    def validate_difficulty(self, value, **kwargs):
        if value not in (1, 2, 3):
            raise ValidationError("Difficulty must be 1 (easy), 2 (medium), or 3 (hard)")

    def load(self, data, *, many=None, partial=None, unknown=None):
        result = super().load(data, many=many, partial=partial, unknown=unknown)
        result["front"] = result["front"].strip()
        result["back"] = result["back"].strip()
        return result


class ReviewSubmitSchema(Schema):
    class Meta:
        unknown = RAISE

    quality = fields.Integer(required=True, strict=True)
    request_id = fields.String(validate=validate.Regexp(r"^[A-Za-z0-9._:-]{1,128}\Z"))
    include_later_today = fields.Raw(load_default=False)

    @validates("include_later_today")
    def validate_include_later_today(self, value, **kwargs):
        if type(value) is not bool:
            raise ValidationError("Expected a boolean.")

    @validates("quality")
    def validate_quality(self, value, **kwargs):
        if not 0 <= value <= 5:
            raise ValidationError("Quality must be an integer between 0 and 5")


def serialize_flashcard(card) -> dict:
    return {
        "id": card.id,
        "user_id": card.user_id,
        "subject_id": card.subject_id,
        "subject_name": card.subject_name,
        "node_title": card.node_title,
        "source_type": card.source_type,
        "node_id": card.node_id,
        "front": card.front,
        "back": card.back,
        "difficulty": card.difficulty,
        "is_suspended": bool(card.is_suspended),
        "repetitions": card.repetitions,
        "interval_days": card.interval_days,
        "ease_factor": card.ease_factor,
        "lapses": card.lapses,
        "last_reviewed_at": iso_utc(card.last_reviewed_at),
        "next_review_at": iso_utc(card.next_review_at),
        "created_at": iso_utc(card.created_at),
        "updated_at": iso_utc(card.updated_at),
    }
