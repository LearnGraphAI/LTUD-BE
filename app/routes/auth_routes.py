from flask import Blueprint
from flask_jwt_extended import jwt_required
from app.controllers.auth_controller import AuthController

auth_bp = Blueprint("auth", __name__)


@auth_bp.post("/auth/register")
def register():
    """Request a registration OTP.
    ---
    tags: [Auth]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [full_name, email, password]
          additionalProperties: false
          properties:
            full_name: {type: string, minLength: 1, maxLength: 255, description: Nonblank name}
            email: {type: string, format: email, maxLength: 320, description: Trimmed and lowercased}
            password: {type: string, minLength: 8, maxLength: 128, description: At most 1024 UTF-8 bytes; unchanged by the server}
            university: {type: string, maxLength: 255, x-nullable: true, description: Optional; surrounding whitespace trimmed; blank becomes null}
            major: {type: string, maxLength: 255, x-nullable: true, description: Optional; surrounding whitespace trimmed; blank becomes null}
          example: {full_name: "Nguyen Van A", email: "student@example.com", password: "Example123", university: "PTIT", major: "Information Technology"}
    responses:
      202: {description: OTP_SENT; data contains challenge_id, expires_in and resend_after, schema: {$ref: '#/definitions/Envelope'}}
      409: {description: EMAIL_ALREADY_EXISTS, schema: {$ref: '#/definitions/Envelope'}}
      422:
        description: VALIDATION_ERROR; errors maps invalid field names to message arrays
        schema: {$ref: '#/definitions/Envelope'}
        examples:
          application/json: {success: false, code: VALIDATION_ERROR, message: Request validation failed, data: null, errors: {university: [Not a valid string.]}, meta: null}
      429: {description: RATE_LIMITED, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: EMAIL_SERVICE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.register()


@auth_bp.post("/auth/register/verify")
def register_verify():
    """Verify registration code and create account with the saved optional profile fields.
    ---
    tags: [Auth]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema: {$ref: '#/definitions/OtpVerification'}
    responses:
      201: {description: REGISTER_SUCCESS, schema: {$ref: '#/definitions/UserEnvelope'}}
      400: {description: OTP_INVALID or OTP_EXPIRED, schema: {$ref: '#/definitions/Envelope'}}
      429: {description: OTP_ATTEMPTS_EXCEEDED or RATE_LIMITED, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.register_verify()


@auth_bp.post("/auth/otp/resend")
def resend():
    """Resend an OTP; replace the previous challenge ID and preserve registration profile fields.
    ---
    tags: [Auth]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema: {$ref: '#/definitions/ChallengeRequest'}
    responses:
      202: {description: OTP_SENT; new challenge_id with pending registration fields preserved, schema: {$ref: '#/definitions/Envelope'}}
      400: {description: OTP_INVALID or OTP_EXPIRED, schema: {$ref: '#/definitions/Envelope'}}
      429: {description: RATE_LIMITED, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.resend()


@auth_bp.post("/auth/login")
def login():
    """Login to a verified local account.
    ---
    tags: [Auth]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [email, password]
          properties:
            email: {type: string, format: email}
            password: {type: string}
    responses:
      200: {description: LOGIN_SUCCESS, schema: {$ref: '#/definitions/LoginEnvelope'}}
      401: {description: INVALID_CREDENTIALS, schema: {$ref: '#/definitions/Envelope'}}
      429: {description: RATE_LIMITED, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.login()


@auth_bp.post("/auth/password/forgot")
def forgot():
    """Request a recovery code for a verified email account.
    ---
    tags: [Auth]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [email]
          properties:
            email: {type: string, format: email, maxLength: 320, description: Trimmed and lowercased}
    responses:
      202:
        description: PASSWORD_RESET_REQUESTED; data contains challenge_id, expires_in and resend_after
        schema: {$ref: '#/definitions/Envelope'}
        examples:
          application/json: {success: true, code: PASSWORD_RESET_REQUESTED, message: Password recovery requested, data: {challenge_id: opaque-challenge, expires_in: 300, resend_after: 60}, errors: null, meta: null}
      400: {description: INVALID_REQUEST, schema: {$ref: '#/definitions/Envelope'}}
      404:
        description: USER_NOT_FOUND; email has no verified password account
        schema: {$ref: '#/definitions/Envelope'}
        examples:
          application/json: {success: false, code: USER_NOT_FOUND, message: Email is not registered, data: null, errors: null, meta: null}
      422: {description: VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
      429: {description: RATE_LIMITED, schema: {$ref: '#/definitions/Envelope'}}
      503: {description: DATABASE_UNAVAILABLE or SERVICE_UNAVAILABLE, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.forgot()


@auth_bp.post("/auth/password/verify")
def password_verify():
    """Exchange a recovery OTP for a one-time reset token.
    ---
    tags: [Auth]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema: {$ref: '#/definitions/OtpVerification'}
    responses:
      200: {description: OTP_VERIFIED, schema: {$ref: '#/definitions/Envelope'}}
      400: {description: OTP_INVALID or OTP_EXPIRED, schema: {$ref: '#/definitions/Envelope'}}
      429: {description: OTP_ATTEMPTS_EXCEEDED or RATE_LIMITED, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.password_verify()


@auth_bp.post("/auth/password/reset")
def reset():
    """Change password using a one-time reset token.
    ---
    tags: [Auth]
    consumes: [application/json]
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [reset_token, new_password]
          properties:
            reset_token: {type: string}
            new_password: {type: string, minLength: 8, maxLength: 128}
    responses:
      200: {description: PASSWORD_RESET_SUCCESS, schema: {$ref: '#/definitions/Envelope'}}
      400: {description: RESET_TOKEN_INVALID, schema: {$ref: '#/definitions/Envelope'}}
      422: {description: VALIDATION_ERROR, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.reset()


@auth_bp.post("/auth/refresh")
@jwt_required(refresh=True)
def refresh():
    """Rotate a refresh token.
    ---
    tags: [Auth]
    security: [{Bearer: []}]
    responses:
      200: {description: TOKEN_REFRESHED, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: TOKEN_REVOKED or UNAUTHORIZED, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.refresh()


@auth_bp.post("/auth/logout")
@jwt_required()
def logout():
    """Revoke the current session family.
    ---
    tags: [Auth]
    security: [{Bearer: []}]
    responses:
      200: {description: LOGOUT_SUCCESS, schema: {$ref: '#/definitions/Envelope'}}
      401: {description: UNAUTHORIZED, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.logout()


@auth_bp.get("/auth/me")
@jwt_required()
def me():
    """Get the current safe user profile.
    ---
    tags: [Auth]
    security: [{Bearer: []}]
    responses:
      200: {description: SUCCESS, schema: {$ref: '#/definitions/UserEnvelope'}}
      401: {description: TOKEN_REVOKED or UNAUTHORIZED, schema: {$ref: '#/definitions/Envelope'}}
    """
    return AuthController.me()
