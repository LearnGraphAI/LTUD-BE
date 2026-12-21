from datetime import datetime
from sqlalchemy import case, func, select

from app.extensions import db
from app.models.user import User
from app.models.flashcard import Flashcard, FlashcardReminderSetting, FlashcardReview
from app.models.learning import ConceptNode, Subject


class FlashcardRepository:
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
        node_id: int | None = None,
        job_id: int | None = None,
    ) -> tuple[list[Flashcard], int]:
        filters = [Flashcard.user_id == user_id]
        if subject_id is not None:
            filters.append(Flashcard.subject_id == subject_id)
        if node_id is not None:
            filters.append(Flashcard.node_id == node_id)
        if job_id is not None:
            filters.append(Flashcard.generation_job_id == job_id)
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
    def eligible(user_id: str, subject_id: int | None) -> list:
        filters = [
            Flashcard.user_id == user_id,
            Flashcard.is_suspended.is_(False),
            ~select(ConceptNode.id).where(ConceptNode.id == Flashcard.node_id,
                                          ConceptNode.is_archived.is_(True)).exists(),
        ]
        if subject_id is not None:
            filters.append(Flashcard.subject_id == subject_id)
        return filters

    @staticmethod
    def list_due(
        user_id: str,
        now: datetime,
        offset: int,
        limit: int,
        subject_id: int | None = None,
        *,
        before: datetime | None = None,
    ) -> tuple[list[Flashcard], int]:
        filters = FlashcardRepository.eligible(user_id, subject_id)
        filters.append(Flashcard.next_review_at < before if before is not None
                       else Flashcard.next_review_at <= now)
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

    @staticmethod
    def lock_user(actor: str) -> None:
        db.session.execute(select(User.id).where(User.id == actor).with_for_update()).scalar_one()

    @staticmethod
    def review_by_key(actor: str, key: str) -> FlashcardReview | None:
        return db.session.scalar(select(FlashcardReview).where(
            FlashcardReview.user_id == actor, FlashcardReview.request_id == key))

    @staticmethod
    def settings(actor: str) -> FlashcardReminderSetting | None:
        return db.session.get(FlashcardReminderSetting, actor, populate_existing=True)

    @staticmethod
    def upcoming(actor: str, sid: int | None, now: datetime, boundaries: list[datetime]) -> dict:
        # Explicit UTC boundaries keep local calendar days correct across DST changes.
        due = Flashcard.next_review_at
        bucket = case(*[(due < end, day) for day, end in enumerate(boundaries)])
        stmt = (select(bucket, func.count()).where(*FlashcardRepository.eligible(actor, sid),
                due > now, due < boundaries[-1]).group_by(bucket))
        return dict(db.session.execute(stmt).all())

    @staticmethod
    def reviewed_count(actor: str, sid: int | None, start: datetime, end: datetime) -> int:
        event = FlashcardReview
        stmt = select(func.count(func.distinct(event.flashcard_id))).where(
            event.user_id == actor, event.reviewed_at >= start, event.reviewed_at < end)
        if sid is not None:
            stmt = stmt.join(Flashcard).where(Flashcard.subject_id == sid)
        return db.session.scalar(stmt)

    @staticmethod
    def history(actor: str, sid: int | None, offset: int, limit: int) -> tuple[list, int]:
        event = FlashcardReview
        stmt = select(event).where(event.user_id == actor)
        if sid is not None:
            stmt = stmt.join(Flashcard).where(Flashcard.subject_id == sid)
        count = db.session.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = db.session.scalars(stmt.order_by(event.reviewed_at.desc(), event.id.desc())
                                  .offset(offset).limit(limit))
        return list(rows), count
