from flask import Blueprint, request
from flask_jwt_extended import jwt_required

from app.controllers.subject_controller import SubjectController
from app.utils.response import error_response


subject_bp = Blueprint("subjects", __name__)


def _query_int(name: str, default: int, minimum: int, maximum: int | None = None) -> int:
    raw = request.args.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value < minimum or (maximum is not None and value > maximum):
        bound = f"between {minimum} and {maximum}" if maximum else f"at least {minimum}"
        raise ValueError(f"{name} must be {bound}")
    return value


def _require_json_object():
    if not request.is_json:
        return None, error_response("JSON content type required", "INVALID_REQUEST", 400)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None, error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return payload, None


@subject_bp.route("/subjects", methods=["GET"])
@jwt_required()
def list_subjects():
    """List user-owned subjects with document counts, coverage %, gap counts, and dashboard summary.
    ---
    tags: [Subjects]
    security: [{Bearer: []}]
    produces: [application/json]
    parameters:
      - {name: page, in: query, type: integer, required: false, default: 1, minimum: 1}
      - {name: limit, in: query, type: integer, required: false, default: 20, minimum: 1, maximum: 100}
      - {name: search, in: query, type: string, required: false, description: Optional filter by name or code}
      - {name: sort, in: query, type: string, required: false, default: updated_at_desc, enum: [updated_at_desc, updated_at_asc, name_asc, name_desc, coverage_desc]}
    responses:
      200: {description: Paginated subject list with dashboard summary in meta, schema: {$ref: '#/definitions/SubjectListEnvelope'}}
      401: {description: Missing, invalid, expired, or revoked JWT, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Invalid query parameters, schema: {$ref: '#/definitions/Envelope'}}
    """
    try:
        page = _query_int("page", 1, 1)
        limit = _query_int("limit", 20, 1, 100)
    except ValueError as exc:
        return error_response("Invalid query parameters", "VALIDATION_ERROR", 422, {"query": [str(exc)]})

    search_raw = request.args.get("search")
    search = search_raw.strip() if isinstance(search_raw, str) and search_raw.strip() else None
    if search and len(search) > 100:
        return error_response("Invalid query parameters", "VALIDATION_ERROR", 422, {"search": ["Search query must be at most 100 characters"]})
    sort = (request.args.get("sort") or "updated_at_desc").strip()
    return SubjectController.list_subjects(page, limit, search, sort)


@subject_bp.route("/subjects/<int:subject_id>", methods=["GET"])
@jwt_required()
def get_subject(subject_id: int):
    """Get a single user-owned subject with document count, coverage %, and gap count.
    ---
    tags: [Subjects]
    security: [{Bearer: []}]
    produces: [application/json]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
    responses:
      200: {description: Subject detail, schema: {$ref: '#/definitions/SubjectEnvelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Subject belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Subject not found, schema: {$ref: '#/definitions/Envelope'}}
    """
    return SubjectController.get_subject(subject_id)


@subject_bp.get("/subjects/<int:subject_id>/study-sessions")
@jwt_required()
def list_study_sessions(subject_id: int):
    """List completed or unfinished study sessions, newest first.
    ---
    tags: [Subjects]
    security: [{Bearer: []}]
    produces: [application/json]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - {name: page, in: query, type: integer, required: false, default: 1, minimum: 1}
      - {name: limit, in: query, type: integer, required: false, default: 100, minimum: 1, maximum: 100}
      - {name: status, in: query, type: string, enum: [COMPLETED, IN_PROGRESS], default: COMPLETED}
    responses:
      200:
        description: Sessions with pagination metadata
        schema: {$ref: '#/definitions/StudyHistoryEnvelope'}
      401: {description: Authentication required, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Subject belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Subject not found, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Invalid query parameters, schema: {$ref: '#/definitions/Envelope'}}
    """
    try:
        page = _query_int("page", 1, 1)
        limit = _query_int("limit", 100, 1, 100)
    except ValueError as exc:
        return error_response("Invalid query parameters", "VALIDATION_ERROR", 422, {"query": [str(exc)]})
    status = request.args.get("status", "COMPLETED")
    if status not in ("COMPLETED", "IN_PROGRESS") or len(request.args.getlist("status")) > 1:
        return error_response("Invalid status", "VALIDATION_ERROR", 422, {"status": ["Use COMPLETED or IN_PROGRESS."]})
    return SubjectController.list_study_sessions(subject_id, page, limit, status == "COMPLETED")


@subject_bp.route("/subjects", methods=["POST"])
@jwt_required()
def create_subject():
    """Create a subject owned by the authenticated user.
    ---
    tags: [Subjects]
    security: [{Bearer: []}]
    consumes: [application/json]
    produces: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [name]
          additionalProperties: false
          properties:
            name: {type: string, minLength: 1, maxLength: 255}
            code: {type: string, maxLength: 64, x-nullable: true}
            description: {type: string, maxLength: 2000, x-nullable: true}
            color_hex: {type: string, default: "#4F46E5", pattern: "^#[0-9A-Fa-f]{6}$"}
            coverage_percent: {type: integer, minimum: 0, maximum: 100, default: 0}
    responses:
      201: {description: Created subject, schema: {$ref: '#/definitions/SubjectEnvelope'}}
      400: {description: Malformed or non-JSON request, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Validation error, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload, err = _require_json_object()
    if err:
        return err
    return SubjectController.create_subject(payload)


@subject_bp.route("/subjects/<int:subject_id>", methods=["PUT"])
@jwt_required()
def update_subject(subject_id: int):
    """Update writable fields of a user-owned subject.
    ---
    tags: [Subjects]
    security: [{Bearer: []}]
    consumes: [application/json]
    produces: [application/json]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
      - in: body
        name: body
        required: true
        schema:
          type: object
          additionalProperties: false
          properties:
            name: {type: string, minLength: 1, maxLength: 255}
            code: {type: string, maxLength: 64, x-nullable: true}
            description: {type: string, maxLength: 2000, x-nullable: true}
            color_hex: {type: string, pattern: "^#[0-9A-Fa-f]{6}$"}
            coverage_percent: {type: integer, minimum: 0, maximum: 100}
    responses:
      200: {description: Updated subject, schema: {$ref: '#/definitions/SubjectEnvelope'}}
      400: {description: Malformed or non-JSON request, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Subject not found, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Validation error, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload, err = _require_json_object()
    if err:
        return err
    return SubjectController.update_subject(subject_id, payload)


@subject_bp.route("/subjects/<int:subject_id>", methods=["DELETE"])
@jwt_required()
def delete_subject(subject_id: int):
    """Delete a user-owned subject.
    ---
    tags: [Subjects]
    security: [{Bearer: []}]
    produces: [application/json]
    parameters:
      - {name: subject_id, in: path, type: integer, required: true}
    responses:
      200: {description: Subject deleted, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Forbidden, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Subject not found, schema: {$ref: '#/definitions/Envelope'}}
    """
    return SubjectController.delete_subject(subject_id)
