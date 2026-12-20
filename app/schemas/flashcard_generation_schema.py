"""Strict writable fields for previews, confirmation and edits."""

from marshmallow import Schema, ValidationError, fields, post_load, validate, validates_schema

from app.schemas.diagnostic_schema import identifier, text_field

MODES = ("DOCUMENT", "SUBJECT", "CONCEPT", "KNOWLEDGE_GAPS", "MISTAKES", "ROOT_CAUSE", "STUDY_SESSION")
CARD_LIMIT = 20
AUTO_CARD_LIMIT = 5
CONCEPT_CARD_LIMIT = 5


class GenerateCards(Schema):
    mode = fields.String(required=True, validate=validate.OneOf(MODES))
    card_count = fields.Integer(strict=True, load_default=5, validate=validate.Range(min=1, max=CARD_LIMIT))
    node_ids = fields.List(identifier(), validate=validate.Length(min=1, max=CARD_LIMIT))
    scan_id = identifier()
    session_id = identifier()

    @validates_schema
    def check_scope(self, data, **kwargs):
        selector = {"CONCEPT": "node_ids", "DOCUMENT": "scan_id", "STUDY_SESSION": "session_id"}.get(data["mode"])
        if set(data) - {"mode", "card_count"} != ({selector} if selector else set()):
            raise ValidationError(f"Expected only {selector} for this mode." if selector else "Unexpected selector.")
        ids = data.get("node_ids", [])
        if len(ids) != len(set(ids)) or len(ids) > data["card_count"]:
            raise ValidationError("Use distinct IDs, at most card_count.", "node_ids")
        if data["mode"] == "CONCEPT" and data["card_count"] > CONCEPT_CARD_LIMIT * len(ids):
            raise ValidationError(f"Request at most {CONCEPT_CARD_LIMIT} cards per concept.", "card_count")


class CardText(Schema):
    front = text_field(2000)
    back = text_field(5000)
    difficulty = fields.Integer(strict=True, required=True, validate=validate.Range(min=1, max=3))

    @post_load
    def trim(self, data, **kwargs):
        for key in ("front", "back"):
            if key in data:
                data[key] = data[key].strip()
        return data


class DraftCard(CardText):
    canonical_key = text_field(128)


class GeneratedCards(Schema):
    cards = fields.List(fields.Nested(DraftCard), required=True, validate=validate.Length(min=1, max=CARD_LIMIT))


class SelectedCard(CardText):
    node_id = identifier(required=True)


class ConfirmCards(Schema):
    subject_id = identifier(required=True)
    cards = fields.List(fields.Nested(SelectedCard), required=True, validate=validate.Length(min=1, max=CARD_LIMIT))


class EditCard(CardText):
    node_id = identifier(allow_none=True)
    is_suspended = fields.Raw()

    @validates_schema
    def check_edit(self, data, **kwargs):
        if not data:
            raise ValidationError("Provide at least one change.")
        if "is_suspended" in data and type(data["is_suspended"]) is not bool:
            raise ValidationError("Expected a boolean.", "is_suspended")
