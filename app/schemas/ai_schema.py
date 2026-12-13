from marshmallow import RAISE, Schema, fields, validate

ALLOWED_RELATION_TYPES = ("PREREQUISITE", "PART_OF", "RELATED")


class ExistingNodeSchema(Schema):
    class Meta:
        unknown = RAISE

    canonical_key = fields.Str(required=True, validate=validate.Length(min=1, max=128))
    title = fields.Str(required=True, validate=validate.Length(min=1, max=255))


class ExtractGraphRequestSchema(Schema):
    class Meta:
        unknown = RAISE

    subject_id = fields.Int(required=True, validate=validate.Range(min=1))
    scan_id = fields.Int(required=True, validate=validate.Range(min=1))
    existing_nodes = fields.List(
        fields.Nested(ExistingNodeSchema),
        load_default=list,
        validate=validate.Length(max=500),
    )


class LayoutNodeSchema(Schema):
    class Meta:
        unknown = RAISE

    canonical_key = fields.Str(required=True, validate=validate.Length(min=1, max=128))
    pos_x = fields.Float(allow_none=True, load_default=None, validate=validate.Range(min=0.0, max=1.0))
    pos_y = fields.Float(allow_none=True, load_default=None, validate=validate.Range(min=0.0, max=1.0))
    pos_z = fields.Float(allow_none=True, load_default=None, validate=validate.Range(min=0.0, max=1.0))


class LayoutEdgeSchema(Schema):
    class Meta:
        unknown = RAISE

    source_canonical_key = fields.Str(required=True, validate=validate.Length(min=1, max=128))
    target_canonical_key = fields.Str(required=True, validate=validate.Length(min=1, max=128))
    relation_type = fields.Str(
        load_default="PREREQUISITE",
        validate=validate.OneOf(ALLOWED_RELATION_TYPES),
    )
    weight = fields.Float(load_default=1.0, validate=validate.Range(min=0.0, max=1.0))


class LayoutGraphRequestSchema(Schema):
    class Meta:
        unknown = RAISE

    nodes = fields.List(
        fields.Nested(LayoutNodeSchema),
        required=True,
        validate=validate.Length(min=1, max=1000),
    )
    edges = fields.List(
        fields.Nested(LayoutEdgeSchema),
        load_default=list,
        validate=validate.Length(max=5000),
    )
