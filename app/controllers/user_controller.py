from marshmallow import ValidationError
from flask import request
from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity
import base64
import hashlib
import hmac
import re

from app.schemas.user_schema import (
    UserCreateSchema, UserMeUpdateSchema, UserUpdateSchema, serialize_user,
)
from app.services.user_service import UserService, UserServiceError
from app.utils.response import error_response, success_response


class UserController:
    @staticmethod
    def _managed_guest_error(user_id):
        if not user_id.startswith("guest_v1_"):
            return None
        token = request.headers.get("X-Guest-Token", "")
        if not token:
            return error_response("Guest token required", "UNAUTHORIZED", 401,
                                  headers={"Cache-Control": "no-store"})
        if not re.fullmatch(r"guest_v1_[0-9a-f]{64}", user_id):
            return error_response("Invalid guest identity", "FORBIDDEN", 403,
                                  headers={"Cache-Control": "no-store"})
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return error_response("Invalid guest token", "FORBIDDEN", 403,
                                  headers={"Cache-Control": "no-store"})
        raw_token = base64.urlsafe_b64decode(token + "=")
        canonical_token = base64.urlsafe_b64encode(raw_token).decode("ascii").rstrip("=")
        expected_id = "guest_v1_" + hashlib.sha256(raw_token).hexdigest()
        if len(raw_token) != 32 or canonical_token != token or not hmac.compare_digest(expected_id, user_id):
            return error_response("Invalid guest token", "FORBIDDEN", 403,
                                  headers={"Cache-Control": "no-store"})
        return None

    @staticmethod
    def _actor_id():
        if not request.headers.get("Authorization"):
            return None
        verify_jwt_in_request()
        return get_jwt_identity()

    @staticmethod
    def _run(action, created=False, deleted=False, headers=None):
        try:
            result = action()
            if deleted:
                return success_response(data=None, message="User deleted", code="SUCCESS", headers=headers)
            if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
                users, meta = result
                data = [serialize_user(user) for user in users]
            else:
                data, meta = serialize_user(result), None
            return success_response(data=data, message="User created" if created else "Request successful",
                                    code="CREATED" if created else "SUCCESS",
                                    status_code=201 if created else 200, meta=meta, headers=headers)
        except UserServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code,
                                  errors=exc.errors, headers=headers)

    @staticmethod
    def get_me():
        return UserController._run(
            lambda: UserService.get_me(get_jwt_identity()),
            headers={"Cache-Control": "no-store"},
        )

    @staticmethod
    def update_me(payload):
        try:
            values = UserMeUpdateSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages,
                                  headers={"Cache-Control": "no-store"})
        return UserController._run(
            lambda: UserService.update_me(get_jwt_identity(), values),
            headers={"Cache-Control": "no-store"},
        )

    @staticmethod
    def list_users(page, limit):
        return UserController._run(lambda: UserService.list_users(page, limit))

    @staticmethod
    def get(user_id):
        error = UserController._managed_guest_error(user_id)
        if error:
            return error
        return UserController._run(lambda: UserService.get(user_id, UserController._actor_id()),
                                   headers={"Cache-Control": "no-store"} if user_id.startswith("guest_v1_") else None)

    @staticmethod
    def create(payload):
        try:
            values = UserCreateSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)
        managed = values["id"].startswith("guest_v1_")
        error = UserController._managed_guest_error(values["id"])
        if error:
            return error
        try:
            user, created = UserService.create(values, idempotent=managed)
        except UserServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code,
                                  errors=exc.errors)
        return success_response(data=serialize_user(user),
                                message="User created" if created else "Request successful",
                                code="CREATED" if created else "SUCCESS",
                                status_code=201 if created else 200,
                                headers={"Cache-Control": "no-store"} if managed else None)

    @staticmethod
    def update(user_id, payload):
        error = UserController._managed_guest_error(user_id)
        if error:
            return error
        try:
            values = UserUpdateSchema().load(payload)
            if not values:
                raise ValidationError({"_schema": ["At least one writable field is required"]})
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)
        return UserController._run(lambda: UserService.update(user_id, values, UserController._actor_id()),
                                   headers={"Cache-Control": "no-store"} if user_id.startswith("guest_v1_") else None)

    @staticmethod
    def delete(user_id):
        error = UserController._managed_guest_error(user_id)
        if error:
            return error
        return UserController._run(lambda: UserService.delete(user_id, UserController._actor_id()), deleted=True,
                                   headers={"Cache-Control": "no-store"} if user_id.startswith("guest_v1_") else None)
