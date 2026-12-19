from flasgger import swag_from
from flask import Blueprint, request
from flask_jwt_extended import jwt_required

from app.controllers import flashcard_generation_controller as generation
from app.controllers.flashcard_controller import FlashcardController
from app.schemas.flashcard_swagger import operation
from app.utils.response import error_response


flashcard_bp = Blueprint("flashcards", __name__)


@flashcard_bp.post("/subjects/<int:subject_id>/flashcards/generate")
@jwt_required()
@swag_from(operation("preview"))
def preview(subject_id):
    return generation.preview(subject_id)


@flashcard_bp.post("/flashcards/batch")
@jwt_required()
@swag_from(operation("confirm"))
def confirm():
    return generation.confirm()


@flashcard_bp.patch("/flashcards/<int:flashcard_id>")
@jwt_required()
@swag_from(operation("edit"))
def edit(flashcard_id):
    return generation.edit(flashcard_id)


@flashcard_bp.delete("/flashcards/<int:flashcard_id>")
@jwt_required()
@swag_from(operation("remove"))
def remove(flashcard_id):
    return generation.remove(flashcard_id)


def _query_int(name: str, default: int | None, minimum: int, maximum: int | None = None) -> int | None:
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


def _subject_id_param() -> int | None:
    raw = request.args.get("subject_id")
    if raw is None:
        raw = request.args.get("subjectId")
    if raw is None or not raw.strip():
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("subject_id must be a positive integer") from exc
    if value <= 0:
        raise ValueError("subject_id must be a positive integer")
    return value


def _bool_param(name: str) -> bool | None:
    raw = request.args.get(name)
    if raw is None:
        return None
    normalized = raw.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise ValueError(f"{name} must be true or false")


def _require_json_object():
    if not request.is_json:
        return None, error_response("JSON content type required", "INVALID_REQUEST", 400)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None, error_response("A JSON object is required", "INVALID_REQUEST", 400)
    return payload, None


@flashcard_bp.route("/flashcards", methods=["POST"])
@jwt_required()
def create_flashcard():
    """Create a new flashcard under a user-owned subject.
    ---
    tags: [Flashcards]
    security: [{Bearer: []}]
    consumes: [application/json]
    produces: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [subject_id, front, back]
          additionalProperties: false
          properties:
            subject_id: {type: integer, minimum: 1}
            node_id: {type: integer, minimum: 1, x-nullable: true}
            front: {type: string, minLength: 1, maxLength: 2000}
            back: {type: string, minLength: 1, maxLength: 5000}
            difficulty: {type: integer, enum: [1, 2, 3], default: 2}
            is_suspended: {type: boolean, default: false}
    responses:
      201: {description: Flashcard created, schema: {$ref: '#/definitions/FlashcardEnvelope'}}
      400: {description: Malformed or non-JSON request, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Subject belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Subject not found, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Validation error, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload, err = _require_json_object()
    if err:
        return err
    return FlashcardController.create_flashcard(payload)


@flashcard_bp.route("/flashcards", methods=["GET"])
@jwt_required()
def list_flashcards():
    """List flashcards owned by the authenticated user with optional subject filter.
    ---
    tags: [Flashcards]
    security: [{Bearer: []}]
    produces: [application/json]
    parameters:
      - {name: subject_id, in: query, type: integer, required: false, minimum: 1}
      - {name: subjectId, in: query, type: integer, required: false, minimum: 1, description: Alias for subject_id}
      - {name: is_suspended, in: query, type: boolean, required: false}
      - {name: page, in: query, type: integer, required: false, default: 1, minimum: 1}
      - {name: limit, in: query, type: integer, required: false, default: 20, minimum: 1, maximum: 100}
    responses:
      200: {description: Paginated flashcards, schema: {$ref: '#/definitions/FlashcardListEnvelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Subject belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Subject not found, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Invalid query parameters, schema: {$ref: '#/definitions/Envelope'}}
    """
    try:
        page = _query_int("page", 1, 1)
        limit = _query_int("limit", 20, 1, 100)
        subject_id = _subject_id_param()
        is_suspended = _bool_param("is_suspended")
    except ValueError as exc:
        return error_response("Invalid query parameters", "VALIDATION_ERROR", 422, {"query": [str(exc)]})
    return FlashcardController.list_flashcards(page, limit, subject_id, is_suspended)


@flashcard_bp.route("/reviews/due", methods=["GET"])
@jwt_required()
def list_due_reviews():
    """Fetch due flashcards whose next_review_at is at or before the current time.
    ---
    tags: [Reviews]
    security: [{Bearer: []}]
    produces: [application/json]
    parameters:
      - {name: subject_id, in: query, type: integer, required: false, minimum: 1}
      - {name: subjectId, in: query, type: integer, required: false, minimum: 1, description: Alias for subject_id}
      - {name: page, in: query, type: integer, required: false, default: 1, minimum: 1}
      - {name: limit, in: query, type: integer, required: false, default: 20, minimum: 1, maximum: 100}
    responses:
      200: {description: Paginated due flashcards, schema: {$ref: '#/definitions/FlashcardListEnvelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Subject belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Subject not found, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Invalid query parameters, schema: {$ref: '#/definitions/Envelope'}}
    """
    try:
        page = _query_int("page", 1, 1)
        limit = _query_int("limit", 20, 1, 100)
        subject_id = _subject_id_param()
    except ValueError as exc:
        return error_response("Invalid query parameters", "VALIDATION_ERROR", 422, {"query": [str(exc)]})
    return FlashcardController.list_due_reviews(page, limit, subject_id)


@flashcard_bp.route("/reviews/<int:flashcard_id>/submit", methods=["POST"])
@jwt_required()
def submit_review(flashcard_id: int):
    """Submit a spaced repetition review quality (0..5) and update SM-2 scheduling.
    ---
    tags: [Reviews]
    security: [{Bearer: []}]
    consumes: [application/json]
    produces: [application/json]
    parameters:
      - {name: flashcard_id, in: path, type: integer, required: true}
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [quality]
          additionalProperties: false
          properties:
            quality: {type: integer, minimum: 0, maximum: 5, description: SM-2 recall quality rating 0-5}
    responses:
      200: {description: Updated flashcard and SM-2 summary, schema: {$ref: '#/definitions/ReviewSubmitEnvelope'}}
      400: {description: Malformed or non-JSON request, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Flashcard belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Flashcard not found, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Validation error, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload, err = _require_json_object()
    if err:
        return err
    return FlashcardController.submit_review(flashcard_id, payload)
