from flask import Blueprint, request
from flask_jwt_extended import jwt_required

from app.controllers.user_controller import UserController
from app.utils.response import error_response

user_bp = Blueprint("users", __name__)


@user_bp.route("/users/me", methods=["GET"])
@jwt_required()
def get_me():
    """Get the authenticated user's profile.
    ---
    tags: [Users]
    security: [{Bearer: []}]
    produces: [application/json]
    responses:
      200:
        description: Authenticated user profile
        schema:
          allOf:
            - $ref: '#/definitions/Envelope'
            - type: object
              properties:
                data:
                  $ref: '#/definitions/SafeUser'
      401: {description: Missing, invalid, expired, or revoked access JWT, schema: {$ref: '#/definitions/Envelope'}}
    """
    return UserController.get_me()


@user_bp.route("/users/me", methods=["PUT"])
@jwt_required()
def update_me():
    """Update writable profile fields for the authenticated user.
    ---
    tags: [Users]
    security: [{Bearer: []}]
    consumes: [application/json]
    produces: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          additionalProperties: false
          properties:
            full_name: {type: string, minLength: 1, maxLength: 255, description: Nonblank display name}
            avatar_url: {type: string, maxLength: 2048, x-nullable: true, description: Optional http/https avatar URL; blank becomes null}
            university: {type: string, maxLength: 255, x-nullable: true, description: Optional university name; blank becomes null}
            major: {type: string, maxLength: 255, x-nullable: true, description: Optional major; blank becomes null}
          example:
            full_name: "Nguyen Van A"
            avatar_url: "https://example.com/avatar.png"
            university: "PTIT"
            major: "Information Technology"
    responses:
      200:
        description: Updated user profile
        schema:
          allOf:
            - $ref: '#/definitions/Envelope'
            - type: object
              properties:
                data:
                  $ref: '#/definitions/SafeUser'
      400: {description: Malformed or non-JSON request, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Missing, invalid, expired, or revoked access JWT, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Validation error or unknown/read-only fields supplied, schema: {$ref: '#/definitions/Envelope'}}
    """
    if not request.is_json:
        return error_response(
            "JSON content type required",
            "INVALID_REQUEST",
            400,
            headers={"Cache-Control": "no-store"},
        )
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response(
            "A JSON object is required",
            "INVALID_REQUEST",
            400,
            headers={"Cache-Control": "no-store"},
        )
    return UserController.update_me(payload)


@user_bp.route("/users", methods=["GET"])
def list_users():
    """List legacy guest profiles with bounded pagination; managed guests and registered accounts are excluded.
    ---
    tags: [Users]
    parameters:
      - {name: page, in: query, type: integer, required: false, default: 1, minimum: 1}
      - {name: limit, in: query, type: integer, required: false, default: 20, minimum: 1, maximum: 100}
    responses:
      200:
        description: Paginated users
        schema: {$ref: '#/definitions/SafeUserListEnvelope'}
    """
    try:
        page = _query_int("page", 1, 1)
        limit = _query_int("limit", 20, 1, 100)
    except ValueError as exc:
        return error_response("Invalid pagination parameters", "VALIDATION_ERROR", 422,
                              {"query": [str(exc)]})
    return UserController.list_users(page, limit)


@user_bp.route("/users", methods=["POST"])
def create_user():
    """Create a guest profile. Managed IDs require X-Guest-Token and support retry.
    ---
    tags: [Users]
    consumes: [application/json]
    parameters:
      - {name: X-Guest-Token, in: header, type: string, required: false, description: Required for guest_v1_ IDs; 32 random bytes encoded as unpadded base64url}
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [id, full_name]
          properties:
            id: {type: string}
            full_name: {type: string}
            avatar_url: {type: string, x-nullable: true}
            university: {type: string, x-nullable: true}
            major: {type: string, x-nullable: true}
    responses:
      200: {description: Existing managed guest returned on identical retry, schema: {$ref: '#/definitions/SafeUserEnvelope'}}
      201: {description: Created, schema: {$ref: '#/definitions/SafeUserEnvelope'}}
      401: {description: Managed guest token required, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Managed guest token invalid, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: ID conflict, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Validation error, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "BAD_REQUEST", 400)
    return UserController.create(payload)


@user_bp.route("/users/<string:user_id>", methods=["GET"])
def get_user(user_id):
    """Get a user by ID; managed guests require their device token.
    ---
    tags: [Users]
    parameters:
      - {name: user_id, in: path, type: string, required: true}
      - {name: X-Guest-Token, in: header, type: string, required: false, description: Required for guest_v1_ IDs}
    responses:
      200: {description: User, schema: {$ref: '#/definitions/SafeUserEnvelope'}}
      404: {description: Not found, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Registered account requires authentication, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Registered account belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
    """
    return UserController.get(user_id)


@user_bp.route("/users/<string:user_id>", methods=["PATCH"])
def update_user(user_id):
    """Update writable profile fields; managed guests require their device token.
    ---
    tags: [Users]
    consumes: [application/json]
    parameters:
      - {name: user_id, in: path, type: string, required: true}
      - {name: X-Guest-Token, in: header, type: string, required: false, description: Required for guest_v1_ IDs}
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            full_name: {type: string}
            avatar_url: {type: string, x-nullable: true}
            university: {type: string, x-nullable: true}
            major: {type: string, x-nullable: true}
    responses:
      200: {description: Updated, schema: {$ref: '#/definitions/SafeUserEnvelope'}}
      404: {description: Not found, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: Validation error, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Registered account requires authentication, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Registered account belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("A JSON object is required", "BAD_REQUEST", 400)
    return UserController.update(user_id, payload)


@user_bp.route("/users/<string:user_id>", methods=["DELETE"])
def delete_user(user_id):
    """Delete a user profile; managed guests require their device token.
    ---
    tags: [Users]
    parameters:
      - {name: user_id, in: path, type: string, required: true}
      - {name: X-Guest-Token, in: header, type: string, required: false, description: Required for guest_v1_ IDs}
    responses:
      200: {description: Deleted, schema: {$ref: '#/definitions/Envelope'}}
      404: {description: Not found, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: Registered account requires authentication, schema: {$ref: '#/definitions/Envelope'}}
      403: {description: Registered account belongs to another user, schema: {$ref: '#/definitions/Envelope'}}
    """
    return UserController.delete(user_id)


def _query_int(name, default, minimum, maximum=None):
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
