from flask import Blueprint, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.controllers.ai_controller import AiController
from app.utils.response import error_response

ai_bp = Blueprint("ai", __name__)


@ai_bp.post("/ai/documents/extract-graph")
@jwt_required()
def extract_graph():
    """Extract a knowledge graph from a scan stored in Cloudflare R2 via the AI microservice.
    ---
    tags: [AI]
    security: [{Bearer: []}]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [subject_id, scan_id]
          properties:
            subject_id: {type: integer}
            scan_id: {type: integer}
            existing_nodes:
              type: array
              items:
                type: object
                required: [canonical_key, title]
                properties:
                  canonical_key: {type: string}
                  title: {type: string}
    responses:
      200: {description: Preview valid for 24 hours with optional document summary, schema: {$ref: '#/definitions/ExtractionEnvelope'}}
      400: {description: INVALID_REQUEST, EMPTY_FILE, or FILE_NOT_UPLOADED, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: SCAN_FAILED or PREVIEW_LIMIT_REACHED (five per account) or SCAN_STATE_CHANGED, schema: {$ref: '#/definitions/Envelope'}}
      410: {description: SCAN_EXPIRED}
      413: {description: IMAGE_TOO_LARGE or FILE_TOO_LARGE, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR or UNREADABLE_DOCUMENT, schema: {$ref: '#/definitions/Envelope'}}
      502: {description: AI_SERVICE_ERROR or STORAGE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: SERVICE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
      504: {description: AI_SERVICE_TIMEOUT, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return AiController.extract_graph(payload, actor_id=get_jwt_identity())


@ai_bp.post("/ai/documents/extract-graph-pdf")
@jwt_required()
def extract_graph_pdf():
    """Extract a unified knowledge graph from a PDF scan stored in Cloudflare R2 via the AI microservice.
    ---
    tags: [AI]
    security: [{Bearer: []}]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [subject_id, scan_id]
          properties:
            subject_id: {type: integer}
            scan_id: {type: integer}
            existing_nodes:
              type: array
              items:
                type: object
                required: [canonical_key, title]
                properties:
                  canonical_key: {type: string}
                  title: {type: string}
    responses:
      200: {description: PDF preview valid for 24 hours with optional document summary, schema: {$ref: '#/definitions/ExtractionEnvelope'}}
      400: {description: INVALID_REQUEST, EMPTY_FILE, or FILE_NOT_UPLOADED, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: SCAN_FAILED or PREVIEW_LIMIT_REACHED (five per account) or SCAN_STATE_CHANGED, schema: {$ref: '#/definitions/Envelope'}}
      410: {description: SCAN_EXPIRED}
      413: {description: FILE_TOO_LARGE, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR or UNREADABLE_DOCUMENT, schema: {$ref: '#/definitions/Envelope'}}
      502: {description: AI_SERVICE_ERROR or STORAGE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: SERVICE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
      504: {description: AI_SERVICE_TIMEOUT, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return AiController.extract_graph_pdf(payload, actor_id=get_jwt_identity())


@ai_bp.post("/ai/graph/layout")
@jwt_required()
def layout_graph():
    """Recompute warm-start 3D coordinates for a merged subject graph via the AI microservice.
    ---
    tags: [AI]
    security: [{Bearer: []}]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [nodes]
          properties:
            nodes:
              type: array
              items:
                type: object
                required: [canonical_key]
                properties:
                  canonical_key: {type: string}
                  pos_x: {type: number, x-nullable: true}
                  pos_y: {type: number, x-nullable: true}
                  pos_z: {type: number, x-nullable: true}
            edges:
              type: array
              items:
                type: object
                required: [source_canonical_key, target_canonical_key]
                properties:
                  source_canonical_key: {type: string}
                  target_canonical_key: {type: string}
                  relation_type: {type: string, default: PREREQUISITE}
                  weight: {type: number, default: 1.0}
    responses:
      200: {description: Layout computed, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      502: {description: AI_SERVICE_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: SERVICE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
      504: {description: AI_SERVICE_TIMEOUT, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return AiController.layout_graph(payload)
