from datetime import datetime
from sqlalchemy import func, select

from app.extensions import db
from app.models.flashcard import Flashcard
from app.models.learning import ConceptNode, Subject


class FlashcardRepository:
    @staticmethod
    def get(flashcard_id: int) -> Flashcard | None:
        return db.session.get(Flashcard, flashcard_id)

    @staticmethod
    def get_subject(subject_id: int) -> Subject | None:
        return db.session.get(Subject, subject_id)

    @staticmethod
    def get_concept_node(node_id: int) -> ConceptNode | None:
        return ConceptNode.query.filter_by(id=node_id, is_archived=False).one_or_none()

    @staticmethod
    def list_flashcards(
        user_id: str,
        offset: int,
        limit: int,
        subject_id: int | None = None,
        is_suspended: bool | None = None,
    ) -> tuple[list[Flashcard], int]:
        filters = [Flashcard.user_id == user_id]
        if subject_id is not None:
            filters.append(Flashcard.subject_id == subject_id)
        if is_suspended is not None:
            filters.append(Flashcard.is_suspended.is_(is_suspended))

        total = int(db.session.execute(select(func.count(Flashcard.id)).where(*filters)).scalar_one())
        rows = (
            db.session.execute(
                select(Flashcard)
                .where(*filters)
                .order_by(Flashcard.created_at.desc(), Flashcard.id.desc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total

    @staticmethod
    def list_due(
        user_id: str,
        now: datetime,
        offset: int,
        limit: int,
        subject_id: int | None = None,
    ) -> tuple[list[Flashcard], int]:
        filters = [
            Flashcard.user_id == user_id,
            Flashcard.is_suspended.is_(False),
            Flashcard.next_review_at <= now,
            ~select(ConceptNode.id).where(
                ConceptNode.id == Flashcard.node_id, ConceptNode.is_archived.is_(True)
            ).exists(),
        ]
        if subject_id is not None:
            filters.append(Flashcard.subject_id == subject_id)

        total = int(db.session.execute(select(func.count(Flashcard.id)).where(*filters)).scalar_one())
        rows = (
            db.session.execute(
                select(Flashcard)
                .where(*filters)
                .order_by(Flashcard.next_review_at.asc(), Flashcard.id.asc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total

    @staticmethod
    def add(card: Flashcard) -> None:
        db.session.add(card)

    @staticmethod
    def commit() -> None:
        db.session.commit()

    @staticmethod
    def rollback() -> None:
        db.session.rollback()
