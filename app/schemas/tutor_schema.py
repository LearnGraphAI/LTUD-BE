"""Writable fields, AI response validation and public projections for tutoring."""

from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from app.schemas.diagnostic_schema import MAX_ID, identifier, text_field
from app.utils.datetime_utils import iso_utc

MODES = ("SOCRATIC", "EXPLAIN", "DOCUMENT_QA", "MISTAKE_REVIEW", "KNOWLEDGE_GAP", "STUDY_SESSION", "PRACTICE")
SELECTORS = {"DOCUMENT_QA": "scan_id", "MISTAKE_REVIEW": "attempt_id", "STUDY_SESSION": "session_id"}


class Rename(Schema):
    title = text_field(255)


class CreateConversation(Schema):
    subject_id = identifier(required=True)
    title = text_field(255)
    mode = fields.String(load_default="SOCRATIC", validate=validate.OneOf(MODES))
    node_id = identifier()
    scan_id = identifier()
    attempt_id = identifier()
    session_id = identifier()

    @validates_schema
    def scope(self, values, **kwargs):
        keys = set(values) - {"subject_id", "title", "mode"}
        expected = SELECTORS.get(values["mode"])
        if expected and keys != {expected}:
            raise ValidationError(f"Provide only {expected} for this mode.", expected)
        if not expected and keys - {"node_id"}:
            raise ValidationError("Only an optional node_id is supported for this mode.")


class SendMessage(Schema):
    content = text_field()


class Page(Schema):
    page = fields.Integer(load_default=1, validate=validate.Range(min=1, max=1000000))
    limit = fields.Integer(load_default=20, validate=validate.Range(min=1, max=100))


class ConversationPage(Page):
    subject_id = fields.Integer(validate=validate.Range(min=1, max=MAX_ID))


class TutorReply(Schema):
    content = text_field()
    practice_action = fields.String(validate=validate.OneOf(("NEW", "HINT", "CORRECT", "PARTIAL", "INCORRECT")))
    insufficient_context = fields.Raw(required=True)
    source_ids = fields.List(fields.String(validate=validate.Length(max=3)), required=True,
                             validate=validate.Length(max=4))

    @validates_schema
    def check_reply(self, values, **kwargs):
        ids = values["source_ids"]
        flag = values["insufficient_context"]
        if type(flag) is not bool or bool(ids) == flag or len(ids) != len(set(ids)):
            raise ValidationError("Inconsistent citations.")


def conversation_data(row) -> dict:
    return {"id": row.id, "subject_id": row.subject_id, "mode": row.mode, "title": row.title,
            "scope": row.scope, "created_at": iso_utc(row.created_at), "updated_at": iso_utc(row.updated_at)}


def message_data(row) -> dict:
    return {"id": row.id, "conversation_id": row.conversation_id, "role": row.role, "content": row.content,
            "sources": row.sources, "insufficient_context": row.insufficient_context, "created_at": iso_utc(row.created_at)}
