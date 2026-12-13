from flask import Blueprint, request
from flask_jwt_extended import jwt_required

from app.controllers.analytics_controller import AnalyticsController
from app.utils.response import error_response


analytics_bp = Blueprint("analytics", __name__)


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


@analytics_bp.route("/analytics/overview", methods=["GET"])
@jwt_required()
def get_analytics_overview():
    """Get study streak, total study time, due review count, Ebbinghaus retention, and weak concepts.
    ---
    tags: [Analytics]
    security: [{Bearer: []}]
    produces: [application/json]
    parameters:
      - {name: subject_id, in: query, type: integer, required: false, minimum: 1}
      - {name: subjectId, in: query, type: integer, required: false, minimum: 1, description: Alias for subject_id}
    responses:
      200: {description: Analytics overview, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Subject belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Subject not found, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Invalid query parameters, schema: {$ref: '#/definitions/Envelope'}}
    """
    try:
        subject_id = _subject_id_param()
    except ValueError as exc:
        return error_response("Invalid query parameters", "VALIDATION_ERROR", 422, {"query": [str(exc)]})
    return AnalyticsController.get_overview(subject_id)


@analytics_bp.route("/search", methods=["GET"])
@jwt_required()
def global_search():
    """Search user-owned subjects, documents, and concept nodes by keyword.
    ---
    tags: [Search]
    security: [{Bearer: []}]
    produces: [application/json]
    parameters:
      - {name: q, in: query, type: string, required: true, description: Search keyword (1-100 nonblank chars)}
      - {name: type, in: query, type: string, required: false, default: all, enum: [all, subjects, documents, concepts]}
      - {name: limit, in: query, type: integer, required: false, default: 10, minimum: 1, maximum: 50}
    responses:
      200: {description: Search results grouped by entity type, schema: {$ref: '#/definitions/SearchEnvelope'}}
      401: {description: Unauthorized, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Invalid search query or parameters, schema: {$ref: '#/definitions/Envelope'}}
    """
    try:
        limit = _query_int("limit", 10, 1, 50)
    except ValueError as exc:
        return error_response("Invalid query parameters", "VALIDATION_ERROR", 422, {"limit": [str(exc)]})

    search_type = (request.args.get("type") or "all").strip().lower()
    return AnalyticsController.global_search(request.args.get("q"), search_type, limit)
