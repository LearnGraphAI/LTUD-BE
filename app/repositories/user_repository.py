from app.extensions import db
from sqlalchemy import not_
from app.models.user import User


class UserRepository:
    @staticmethod
    def get(user_id: str) -> User | None:
        return db.session.get(User, user_id)

    @staticmethod
    def list_users(offset: int, limit: int) -> tuple[list[User], int]:
        query = User.query.filter_by(auth_provider="GUEST").filter(
            not_(User.id.like("guest\\_v1\\_%", escape="\\"))
        ).order_by(User.created_at.desc(), User.id.asc())
        total = query.count()
        return query.offset(offset).limit(limit).all(), total

    @staticmethod
    def add(user: User) -> None:
        db.session.add(user)

    @staticmethod
    def delete(user: User) -> None:
        db.session.delete(user)

    @staticmethod
    def commit() -> None:
        db.session.commit()

    @staticmethod
    def rollback() -> None:
        db.session.rollback()
