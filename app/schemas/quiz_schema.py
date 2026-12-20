from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from app.schemas.diagnostic_schema import MAX_ID, HistoryPage, TYPES, identifier, text_field

SOURCES = ("SUBJECT", "DOCUMENT", "CONCEPT", "KNOWLEDGE_GAPS")
STATES = ("NOT_STARTED", "IN_PROGRESS", "COMPLETED")


class PracticeQuiz(Schema):
    source_type = fields.String(required=True, validate=validate.OneOf(SOURCES))
    scan_id = identifier()
    node_ids = fields.List(identifier(), validate=validate.Length(min=1, max=50))
    question_count = fields.Integer(strict=True, load_default=5, validate=validate.OneOf((5, 10)))
    difficulty = fields.Integer(strict=True, load_default=2, validate=validate.Range(min=1, max=3))
    question_types = fields.List(fields.String(validate=validate.OneOf(TYPES)),
                                 load_default=lambda: list(TYPES), validate=validate.Length(min=1, max=2))

    @validates_schema
    def scope(self, data, **kwargs):
        if (("scan_id" in data) != (data["source_type"] == "DOCUMENT")
                or ("node_ids" in data) != (data["source_type"] == "CONCEPT")):
            raise ValidationError("Only DOCUMENT requires scan_id and only CONCEPT requires node_ids.")
        for key in ("node_ids", "question_types"):
            if len(data.get(key, [])) != len(set(data.get(key, []))):
                raise ValidationError("Duplicates are not allowed.", key)


class RenameQuiz(Schema):
    title = text_field(200)


class LibraryPage(HistoryPage):
    status = fields.String(validate=validate.OneOf(STATES))


class GlobalLibraryPage(LibraryPage):
    subject_id = fields.Integer(validate=validate.Range(min=1, max=MAX_ID))
