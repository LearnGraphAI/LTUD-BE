from flask import Blueprint, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.controllers.graph_controller import GraphController
from app.utils.response import error_response

graph_bp = Blueprint("graph", __name__)


@graph_bp.get("/scans/previews")
@jwt_required()
def list_user_previews():
    """List and count unexpired previews across the signed-in user's subjects.
    ---
    description: Returns all PREVIEW scans ordered by expiry descending, then scan ID descending.
    tags: [Graph]
    security: [{Bearer: []}]
    responses:
      200: {description: Active previews and total, schema: {$ref: '#/definitions/UserPreviewListEnvelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.user_previews(get_jwt_identity())


@graph_bp.get("/subjects/<int:subject_id>/scans/previews")
@jwt_required()
def list_previews(subject_id):
    """List unexpired previews ordered by expiry descending, then ID descending.
    ---
    tags: [Graph]
    security: [{Bearer: []}]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
    responses:
      200: {description: Active previews, schema: {$ref: '#/definitions/PreviewListEnvelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.previews(subject_id, get_jwt_identity())


@graph_bp.get("/subjects/<int:subject_id>/scans/<int:scan_id>/preview")
@jwt_required()
def get_preview(subject_id, scan_id):
    """Resume the saved extraction with a fresh signed file URL.
    ---
    tags: [Graph]
    security: [{Bearer: []}]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - {name: scan_id, in: path, type: integer, required: true}
    responses:
      200: {description: Saved preview, schema: {$ref: '#/definitions/ExtractionEnvelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: SCAN_FAILED or SCAN_NOT_IN_PREVIEW, schema: {$ref: '#/definitions/Envelope'}}
      410: {description: SCAN_EXPIRED, schema: {$ref: '#/definitions/Envelope'}}
      502: {description: STORAGE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE or SERVICE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.previews(subject_id, get_jwt_identity(), scan_id)


@graph_bp.get("/subjects/<int:subject_id>/scans/<int:scan_id>/summary")
@jwt_required()
def get_document_summary(subject_id, scan_id):
    """Get the scan summary, generating it from stored content if missing.
    ---
    tags: [Graph]
    security: [{Bearer: []}]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - {name: scan_id, in: path, type: integer, required: true}
    responses:
      200: {description: Summary loaded, schema: {$ref: '#/definitions/DocumentSummaryEnvelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: FORBIDDEN, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: SCAN_NOT_COMPLETED or SUMMARY_SOURCE_CHANGED, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: SUMMARY_SOURCE_EMPTY or VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      502: {description: AI_SERVICE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE or SERVICE_UNAVAILABLE or AI_SERVICE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      504: {description: AI_SERVICE_TIMEOUT, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.summary(subject_id, get_jwt_identity(), scan_id)


@graph_bp.get("/subjects/<int:subject_id>/summary")
@jwt_required()
def get_subject_summary(subject_id):
    """Get the cached subject summary or synthesize all completed scans when stale.
    ---
    tags: [Graph]
    security: [{Bearer: []}]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
    responses:
      200: {description: Summary loaded, schema: {$ref: '#/definitions/SubjectSummaryEnvelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: FORBIDDEN, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: SCAN_NOT_COMPLETED or SUMMARY_SOURCE_CHANGED, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: NO_COMPLETED_DOCUMENTS or SUMMARY_SOURCE_EMPTY or VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      502: {description: AI_SERVICE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE or SERVICE_UNAVAILABLE or AI_SERVICE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      504: {description: AI_SERVICE_TIMEOUT, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.summary(subject_id, get_jwt_identity())


@graph_bp.get("/subjects/<int:subject_id>/graph")
@jwt_required()
def get_subject_graph(subject_id):
    """Get the persisted knowledge graph (nodes, edges, scans) for a subject.
    ---
    tags: [Graph]
    security: [{Bearer: []}]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
    responses:
      200: {description: Subject knowledge graph with all source document IDs, schema: {$ref: '#/definitions/GraphEnvelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.get_subject_graph(subject_id, get_jwt_identity())


@graph_bp.post("/subjects/<int:subject_id>/scans/presign-upload")
@jwt_required()
def presign_scan_upload(subject_id):
    """Create a pending scan record and return a presigned R2 PUT URL for direct upload.
    ---
    description: >
      Each account has five slots across subjects. Active previews and in-progress
      extractions each occupy one slot. Presigning alone does not reserve one.
      At capacity, confirm or cancel a preview before requesting a new upload URL.
    tags: [Graph]
    security: [{Bearer: []}]
    consumes: [application/json]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - in: body
        name: body
        required: true
        schema:
          type: object
          additionalProperties: false
          required: [document_title, mime_type, file_size_bytes]
          properties:
            document_title: {type: string, minLength: 1, maxLength: 255, example: Integrals}
            filename: {type: string, minLength: 1, maxLength: 255, x-nullable: true}
            mime_type: {type: string, enum: [image/jpeg, image/jpg, image/png, image/webp, application/pdf]}
            file_size_bytes: {type: integer, minimum: 1, example: 1024}
    responses:
      201: {description: Presigned upload URL generated, schema: {$ref: '#/definitions/PresignScanEnvelope'}}
      400: {description: Invalid JSON body, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: PREVIEW_LIMIT_REACHED, schema: {$ref: '#/definitions/Envelope'}}
      413: {description: IMAGE_TOO_LARGE or FILE_TOO_LARGE, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      502: {description: STORAGE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: SERVICE_UNAVAILABLE or DATABASE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return GraphController.presign_scan_upload(subject_id, get_jwt_identity(), payload)


@graph_bp.get("/subjects/<int:subject_id>/scans/<int:scan_id>")
@jwt_required()
def get_scan_detail(subject_id, scan_id):
    """Get full scan details including extracted_markdown and presigned file_url.
    ---
    tags: [Graph]
    security: [{Bearer: []}]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - {name: scan_id, in: path, type: integer, required: true}
    responses:
      410: {description: SCAN_EXPIRED, schema: {$ref: '#/definitions/Envelope'}}
      200: {description: Scan detail with original concept notes, schema: {$ref: '#/definitions/ScanDetailEnvelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.get_scan_detail(subject_id, scan_id, get_jwt_identity())


@graph_bp.patch("/subjects/<int:subject_id>/scans/<int:scan_id>")
@jwt_required()
def rename_scan(subject_id, scan_id):
    """Update the display title of a confirmed image or PDF.
    ---
    tags: [Graph]
    security: [{Bearer: []}]
    consumes: [application/json]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - {name: scan_id, in: path, type: integer, required: true}
      - in: body
        name: body
        required: true
        schema:
          type: object
          additionalProperties: false
          required: [document_title]
          properties:
            document_title: {type: string, minLength: 1, maxLength: 255, example: Integrals}
    responses:
      200: {description: Document title updated, schema: {$ref: '#/definitions/ScanRenamedEnvelope'}}
      400: {description: INVALID_REQUEST, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: FORBIDDEN, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: SCAN_NOT_COMPLETED, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return GraphController.rename_scan(subject_id, scan_id, get_jwt_identity(), payload)


@graph_bp.delete("/subjects/<int:subject_id>/scans/<int:scan_id>")
@jwt_required()
def delete_scan(subject_id, scan_id):
    """Cancel an unfinished scan or remove a confirmed document and recalculate the graph.
    ---
    description: >
      Canceling a draft leaves the graph and subject summary unchanged.
      For confirmed documents, restore shared notes and weights from remaining scans. Remove unstudied concepts
      without sources and archive those with history. R2 cleanup follows the database commit.
    tags: [Graph]
    security: [{Bearer: []}]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - {name: scan_id, in: path, type: integer, required: true}
    responses:
      200: {description: Scan deleted, schema: {$ref: '#/definitions/ScanDeletedEnvelope'}}
      503: {description: DATABASE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.delete_scan(subject_id, scan_id, get_jwt_identity())


@graph_bp.post("/subjects/<int:subject_id>/graph/commit")
@jwt_required()
def commit_subject_graph(subject_id):
    """Confirm the saved preview and merge its sources into the current subject graph.
    ---
    description: Submit only scan_id. Preview must be unexpired and owned by the caller.
    tags: [Graph]
    security: [{Bearer: []}]
    consumes: [application/json]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [scan_id]
          additionalProperties: false
          example: {scan_id: 7}
          properties:
            scan_id: {type: integer, minimum: 1}
    responses:
      409: {description: SCAN_FAILED or SCAN_NOT_IN_PREVIEW, schema: {$ref: '#/definitions/Envelope'}}
      410: {description: SCAN_EXPIRED, schema: {$ref: '#/definitions/Envelope'}}
      200: {description: Merged graph with per-commit flashcard_generation status and fallback warnings, schema: {$ref: '#/definitions/GraphCommitEnvelope'}}
      400: {description: Invalid JSON body, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return GraphController.commit_graph(subject_id, get_jwt_identity(), payload)
