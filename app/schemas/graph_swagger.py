"""Swagger 2 definitions shared by scan, graph and summary routes."""


def ref(name):
    return {"$ref": f"#/definitions/{name}"}


def array(item, **limits):
    return {"type": "array", "items": item, **limits}


def obj(properties, *, optional=()):
    return {"type": "object", "properties": properties,
            "required": [key for key in properties if key not in optional]}


def envelope(data):
    return {"allOf": [ref("Envelope"), obj({"data": data})]}


TEXT = {"type": "string"}
INTEGER = {"type": "integer"}
NUMBER = {"type": "number"}
BOOL = {"type": "boolean"}
TIME = ref("UtcTimestamp")
NULL_TIME = {"type": "string", "format": "date-time", "x-nullable": True,
             "example": "2026-12-18T08:30:00.000Z"}
NULL_TEXT = {**TEXT, "x-nullable": True}
NOTE = {**TEXT, "minLength": 1, "maxLength": 1000}
TITLE = {**TEXT, "minLength": 1, "maxLength": 255}
KEY = {**TEXT, "minLength": 1, "maxLength": 128}
ID = {**INTEGER, "minimum": 1}
POSITION = {**NUMBER, "minimum": 0, "maximum": 1}

DOCUMENT = obj({
    "overview": {**NOTE, "example": "BFS visits vertices by level."},
    "key_points": array(NOTE, minItems=1, maxItems=12),
    "important_formulas": array(obj({"name": TITLE, "latex": NOTE}), maxItems=10),
    "key_takeaways": array(NOTE, minItems=1, maxItems=8),
})
SUBJECT = obj({
    "overview": {**NOTE, "example": "Graph traversal"},
    "topics": array(obj({"title": TITLE, "concepts": array(TITLE, minItems=1, maxItems=20)}),
                    minItems=1, maxItems=20),
    "key_takeaways": array(NOTE, minItems=1, maxItems=12),
    "source_document_ids": {**array(ID, minItems=1, maxItems=500), "example": [101, 102]},
})
SCAN = {
    "id": ID, "subject_id": ID, "title": TEXT, "mime_type": TEXT, "created_at": TIME,
    "storage_key": TEXT, "file_url": NULL_TEXT, "file_size_bytes": {**INTEGER, "x-nullable": True},
    "original_filename": NULL_TEXT, "expires_at": NULL_TIME, "confirmed_at": NULL_TIME,
    "status": {**TEXT, "enum": ["PENDING", "PROCESSING", "PREVIEW", "COMPLETED", "FAILED"]},
}
CONTENT = {**SCAN, "document_summary": ref("NullableDocumentSummary"), "extracted_markdown": NULL_TEXT}
PREVIEW = {"status": {**TEXT, "enum": ["PREVIEW"]}, "expires_at": TIME}
USER_PREVIEW = obj({
    **PREVIEW, "id": ID, "subject_id": ID, "subject_name": {**TEXT, "example": "Calculus"},
    "title": {**TEXT, "example": "Integrals"}, "mime_type": TEXT, "created_at": TIME,
})
SOURCE = obj({"node_id": ID, "source_summary": TEXT, "source_formula_latex": NULL_TEXT, "created_at": TIME})
NODE = {
    "canonical_key": KEY, "title": TEXT, "summary": TEXT, "formula_latex": NULL_TEXT,
    "pos_x": POSITION, "pos_y": POSITION, "pos_z": POSITION,
}
EDGE = {
    "source_canonical_key": KEY, "target_canonical_key": KEY,
    "relation_type": {**TEXT, "enum": ["PREREQUISITE", "PART_OF", "RELATED"]},
    "weight": {**NUMBER, "minimum": 0, "maximum": 1},
}
GRAPH = {
    "subject": ref("Subject"), "nodes": array(ref("SavedNode")), "edges": array(ref("SavedEdge")),
}
DIAGNOSTICS = {
    "total_pages": INTEGER, "pages_processed": INTEGER, "vision_fallback_pages": array(INTEGER),
    "ocr_engines_used": array(TEXT), "ocr_engine_used": TEXT, "used_vision_fallback": BOOL,
    "warnings": array(TEXT),
}

GRAPH_DEFINITIONS = {
    "LayoutEnvelope": envelope(obj({
        "nodes": array(obj({"canonical_key": KEY, "level": INTEGER, "tier": TEXT,
                            "suggested_radius_dp": NUMBER, "pos_x": POSITION, "pos_y": POSITION, "pos_z": POSITION})),
        "edges": array(ref("PreviewEdge")), "warnings": array(TEXT),
    })),
    "ExtractGraphRequest": {
        **obj({"subject_id": ID, "scan_id": ID,
               "existing_nodes": array(obj({"canonical_key": KEY, "title": TITLE}), maxItems=500)},
              optional=("existing_nodes",)),
        "additionalProperties": False, "example": {"subject_id": 3, "scan_id": 7},
    },
    "PresignScanEnvelope": envelope(obj({
        "scan_id": ID, "storage_key": TEXT, "upload_url": {**TEXT, "example": "https://example.org/upload"},
        "upload_method": {**TEXT, "enum": ["PUT"]}, "upload_headers": obj({"Content-Type": TEXT}),
        "expires_in": {**INTEGER, "example": 300, "description": "Seconds"},
    })),
    "DocumentSummary": DOCUMENT,
    "NullableDocumentSummary": {**DOCUMENT, "x-nullable": True},
    "SubjectSummary": SUBJECT,
    "DocumentSummaryEnvelope": envelope(obj({
        "scan_id": ID, "cached": BOOL, "document_summary": ref("DocumentSummary"),
    })),
    "SubjectSummaryEnvelope": envelope(obj({
        "subject_id": ID, "cached": BOOL, "summary_updated_at": TIME, "subject_summary": ref("SubjectSummary"),
    })),
    "UserPreviewListEnvelope": envelope(obj({
        "total": {**INTEGER, "minimum": 0, "example": 1}, "previews": array(USER_PREVIEW),
    })),
    "PreviewListEnvelope": envelope(obj({"previews": array(obj({**SCAN, **PREVIEW}))})),
    "ExtractionEnvelope": envelope(obj({
        **PREVIEW, "subject_id": ID, "scan_id": ID, "document_title": TEXT, "file_url": NULL_TEXT,
        "document_summary": ref("NullableDocumentSummary"), "extracted_markdown": TEXT,
        "nodes": array(ref("PreviewNode"), minItems=1, maxItems=500),
        "edges": array(ref("PreviewEdge"), maxItems=2000), **DIAGNOSTICS,
    }, optional=DIAGNOSTICS)),
    "PreviewNode": obj({
        **NODE, "summary": {**TEXT, "maxLength": 22000}, "category": NULL_TEXT, "tier": NULL_TEXT,
        "level": {**INTEGER, "x-nullable": True}, "suggested_radius_dp": {**NUMBER, "x-nullable": True},
    }),
    "PreviewEdge": obj(EDGE),
    "SavedNode": obj({
        **NODE, "id": ID, "subject_id": ID, "document_id": {**INTEGER, "x-nullable": True},
        "document_ids": {**array(ID), "example": [7, 8]}, "mastery_status": TEXT, "mastery_score": INTEGER,
        "level": INTEGER, "tier": TEXT, "suggested_radius_dp": NUMBER,
        "last_reviewed_at": NULL_TIME, "next_review_at": NULL_TIME, "created_at": TIME,
    }),
    "SavedEdge": obj({**EDGE, "id": ID, "subject_id": ID, "source_node_id": ID, "target_node_id": ID}),
    "Scan": obj(SCAN),
    "ScanDetailEnvelope": envelope(obj({**CONTENT, "concepts": array(SOURCE)})),
    "ScanRenamedEnvelope": {
        **envelope(obj({"id": ID, "subject_id": ID, "title": TITLE})),
        "example": {"success": True, "code": "SUCCESS", "message": "Document title updated",
                    "data": {"id": 7, "subject_id": 3, "title": "Integrals"}, "errors": None, "meta": None},
    },
    "GraphEnvelope": envelope(obj({**GRAPH, "scans": array(ref("Scan"))})),
    "GraphCommitEnvelope": envelope(obj({
        **GRAPH, "scan": obj(CONTENT), "warnings": array(TEXT),
        "flashcard_generation": obj({
            "job_id": {**ID, "x-nullable": True},
            "status": {**TEXT, "enum": ["PENDING", "SKIPPED"]},
            "total_nodes": INTEGER,
            "reason": {**NULL_TEXT, "description": "NO_NEW_NODES when skipped, otherwise null"},
        }),
        "stats": obj({"nodes_created": INTEGER, "nodes_updated": INTEGER, "edges_created": INTEGER,
                      "total_nodes": INTEGER, "total_edges": INTEGER}),
    })),
    "ScanDeletedEnvelope": {**envelope({"x-nullable": True, "description": "Always null"}),
                            "example": {"success": True, "code": "SUCCESS", "message": "Document scan deleted",
                                        "data": None, "errors": None, "meta": None}},
}
