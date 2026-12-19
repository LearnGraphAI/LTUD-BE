from marshmallow import Schema, ValidationError, fields, validate


def _text(limit: int = 1000) -> fields.String:
    def check(value: str) -> None:
        if not value.strip() or "\x00" in value:
            raise ValidationError("Expected non-blank text without null characters.")

    return fields.String(required=True, validate=[validate.Length(max=limit), check])


class FormulaSchema(Schema):
    name = _text(255)
    latex = _text()


class DocumentSummarySchema(Schema):
    overview = _text()
    key_points = fields.List(_text(), required=True, validate=validate.Length(min=1, max=12))
    important_formulas = fields.List(fields.Nested(FormulaSchema), required=True, validate=validate.Length(max=10))
    key_takeaways = fields.List(_text(), required=True, validate=validate.Length(min=1, max=8))


class TopicSchema(Schema):
    title = _text(255)
    concepts = fields.List(_text(255), required=True, validate=validate.Length(min=1, max=20))


class SubjectSummarySchema(Schema):
    overview = _text()
    topics = fields.List(fields.Nested(TopicSchema), required=True, validate=validate.Length(min=1, max=20))
    key_takeaways = fields.List(_text(), required=True, validate=validate.Length(min=1, max=12))
    source_document_ids = fields.List(fields.Integer(strict=True), required=True, validate=validate.Length(min=1, max=500))
