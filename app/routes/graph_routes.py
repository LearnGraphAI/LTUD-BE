from flask import Blueprint, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.controllers.graph_controller import GraphController
from app.utils.response import error_response

graph_bp = Blueprint("graph", __name__)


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
      200: {description: Subject knowledge graph, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.get_subject_graph(subject_id, get_jwt_identity())


@graph_bp.post("/subjects/<int:subject_id>/scans/presign-upload")
@jwt_required()
def presign_scan_upload(subject_id):
    """Create a pending scan record and return a presigned R2 PUT URL for direct upload.
    ---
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
          required: [document_title, mime_type, file_size_bytes]
          properties:
            document_title: {type: string}
            filename: {type: string, x-nullable: true}
            mime_type: {type: string}
            file_size_bytes: {type: integer}
    responses:
      201: {description: Presigned upload URL generated, schema: {$ref: '#/definitions/Envelope'}}
      400: {description: Invalid JSON body, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      413: {description: IMAGE_TOO_LARGE or FILE_TOO_LARGE, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: SERVICE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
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
      200: {description: Scan detail loaded, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.get_scan_detail(subject_id, scan_id, get_jwt_identity())


@graph_bp.delete("/subjects/<int:subject_id>/scans/<int:scan_id>")
@jwt_required()
def delete_scan(subject_id, scan_id):
    """Delete a document scan record and its object in Cloudflare R2.
    ---
    tags: [Graph]
    security: [{Bearer: []}]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - {name: scan_id, in: path, type: integer, required: true}
    responses:
      200: {description: Scan deleted, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND or SCAN_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
    """
    return GraphController.delete_scan(subject_id, scan_id, get_jwt_identity())


@graph_bp.post("/subjects/<int:subject_id>/graph/commit")
@jwt_required()
def commit_subject_graph(subject_id):
    """Persist and merge a previewed knowledge graph into a subject, then recompute 3D layout.
    ---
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
          required: [scan_id, nodes]
          properties:
            scan_id: {type: integer}
            document_title: {type: string, x-nullable: true}
            extracted_markdown: {type: string, x-nullable: true}
            recompute_layout: {type: boolean, default: true}
            nodes:
              type: array
              items:
                type: object
                required: [canonical_key, title, summary]
                properties:
                  canonical_key: {type: string}
                  title: {type: string}
                  summary: {type: string}
                  formula_latex: {type: string, x-nullable: true}
                  pos_x: {type: number}
                  pos_y: {type: number}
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
      200: {description: Graph committed and merged, schema: {$ref: '#/definitions/Envelope'}}
      400: {description: Invalid JSON body, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing or invalid JWT, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: SUBJECT_NOT_FOUND, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: SCAN_FAILED, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return GraphController.commit_graph(subject_id, get_jwt_identity(), payload)
