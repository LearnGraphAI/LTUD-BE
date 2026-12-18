from app.utils.datetime_utils import utc_now
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models.user import User
from app.repositories.user_repository import UserRepository


class UserServiceError(Exception):
    def __init__(self, message: str, code: str, status_code: int, errors=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.errors = errors


class UserService:
    @staticmethod
    def list_users(page: int, limit: int):
        rows, total = UserRepository.list_users((page - 1) * limit, limit)
        pages = (total + limit - 1) // limit
        return rows, {"pagination": {
            "page": page, "limit": limit, "total_items": total,
            "total_pages": pages, "has_next": page < pages,
            "has_previous": page > 1,
        }}

    @staticmethod
    def get(user_id: str, actor_id: str | None = None):
        user = UserRepository.get(user_id)
        if user is None:
            raise UserServiceError("User was not found", "USER_NOT_FOUND", 404)
        if user.auth_provider != "GUEST":
            if actor_id is None:
                raise UserServiceError("Authorization required", "UNAUTHORIZED", 401)
            if actor_id != user_id:
                raise UserServiceError("Forbidden", "FORBIDDEN", 403)
        return user

    @staticmethod
    def create(values: dict, idempotent: bool = False):
        existing = UserRepository.get(values["id"])
        if existing and idempotent and existing.auth_provider == "GUEST":
            return existing, False
        if existing:
            raise UserServiceError("User ID already exists", "USER_ALREADY_EXISTS", 409)
        allowed = {key: values[key] for key in ("id", "full_name", "avatar_url", "university", "major") if key in values}
        user = User(**allowed, auth_provider="GUEST", created_at=utc_now())
        try:
            return UserService._save(user, "Email already exists", "EMAIL_ALREADY_EXISTS"), True
        except UserServiceError as exc:
            if idempotent and exc.status_code == 409:
                existing = UserRepository.get(values["id"])
                if existing and existing.auth_provider == "GUEST":
                    return existing, False
            raise

    @staticmethod
    def get_me(actor_id: str) -> User:
        """Fetch the authenticated, verified EMAIL user profile."""
        user = UserRepository.get(actor_id)
        if user is None or user.auth_provider != "EMAIL" or not user.email_verified_at:
            raise UserServiceError("Token revoked", "TOKEN_REVOKED", 401)
        return user

    @staticmethod
    def update_me(actor_id: str, values: dict) -> User:
        """Update writable profile fields for the authenticated user."""
        user = UserService.get_me(actor_id)
        for key in ("full_name", "avatar_url", "university", "major"):
            if key in values:
                setattr(user, key, values[key])
        return UserService._save(user, "Email already exists", "EMAIL_ALREADY_EXISTS")

    @staticmethod
    def update(user_id: str, values: dict, actor_id: str | None = None):
        user = UserService.get(user_id, actor_id)
        for key in ("full_name", "avatar_url", "university", "major"):
            if key in values:
                setattr(user, key, values[key])
        return UserService._save(user, "Email already exists", "EMAIL_ALREADY_EXISTS")

    @staticmethod
    def delete(user_id: str, actor_id: str | None = None):
        user = UserService.get(user_id, actor_id)
        try:
            UserRepository.delete(user)
            UserRepository.commit()
        except SQLAlchemyError as exc:
            UserRepository.rollback()
            raise UserServiceError("Could not delete user", "DATABASE_ERROR", 500) from exc

    @staticmethod
    def _save(user: User, conflict_message: str, conflict_code: str):
        try:
            UserRepository.add(user)
            UserRepository.commit()
        except IntegrityError as exc:
            UserRepository.rollback()
            raise UserServiceError(conflict_message, conflict_code, 409) from exc
        except SQLAlchemyError as exc:
            UserRepository.rollback()
            raise UserServiceError("Could not save user", "DATABASE_ERROR", 500) from exc
        return user
