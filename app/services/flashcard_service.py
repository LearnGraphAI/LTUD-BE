from datetime import datetime, timedelta
from sqlalchemy.exc import SQLAlchemyError

from app.models.flashcard import Flashcard
from app.repositories.flashcard_repository import FlashcardRepository
from app.utils.datetime_utils import utc_now, iso_utc


class FlashcardServiceError(Exception):
    def __init__(self, message: str, code: str, status_code: int, errors=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.errors = errors


def apply_sm2(
    repetitions: int,
    interval_days: int,
    ease_factor: float,
    lapses: int,
    quality: int,
    reviewed_at: datetime,
) -> dict:
    """Compute next SM-2 repetition state for quality rating 0..5."""
    if quality < 3:
        new_repetitions = 0
        new_interval = 1
        new_lapses = lapses + 1
    else:
        if repetitions == 0:
            new_interval = 1
        elif repetitions == 1:
            new_interval = 6
        else:
            new_interval = max(1, round(interval_days * ease_factor))
        new_repetitions = repetitions + 1
        new_lapses = lapses

    delta = 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)
    new_ease = round(max(1.3, ease_factor + delta), 4)
    return {
        "repetitions": new_repetitions,
        "interval_days": new_interval,
        "ease_factor": new_ease,
        "lapses": new_lapses,
        "last_reviewed_at": reviewed_at,
        "next_review_at": reviewed_at + timedelta(days=new_interval),
        "updated_at": reviewed_at,
    }


def _pagination_meta(page: int, limit: int, total: int) -> dict:
    total_pages = (total + limit - 1) // limit if total > 0 else 0
    return {
        "pagination": {
            "page": page,
            "limit": limit,
            "total_items": total,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_previous": page > 1,
        }
    }


class FlashcardService:
    @staticmethod
    def _require_owned_subject(subject_id: int, actor_id: str):
        subject = FlashcardRepository.get_subject(subject_id)
        if subject is None:
            raise FlashcardServiceError("Subject was not found", "SUBJECT_NOT_FOUND", 404)
        if subject.user_id != actor_id:
            raise FlashcardServiceError("Forbidden", "FORBIDDEN", 403)
        return subject

    @staticmethod
    def create_flashcard(actor_id: str, values: dict) -> Flashcard:
        subject_id = values["subject_id"]
        FlashcardService._require_owned_subject(subject_id, actor_id)

        node_id = values.get("node_id")
        if node_id is not None:
            node = FlashcardRepository.get_concept_node(node_id)
            if node is None or node.subject_id != subject_id:
                raise FlashcardServiceError(
                    "Request validation failed",
                    "VALIDATION_ERROR",
                    422,
                    {"node_id": ["Concept node does not belong to the selected subject"]},
                )

        card = FlashcardService.new_card(actor_id, subject_id, values, utc_now())
        try:
            FlashcardRepository.add(card)
            FlashcardRepository.commit()
        except SQLAlchemyError as exc:
            FlashcardRepository.rollback()
            raise FlashcardServiceError("Database unavailable", "DATABASE_UNAVAILABLE", 503) from exc
        return card

    @staticmethod
    def new_card(actor_id: str, subject_id: int, values: dict, current_time: datetime) -> Flashcard:
        """Initialize manual and confirmed preview cards with the same SM-2 schedule."""
        return Flashcard(
            user_id=actor_id,
            subject_id=subject_id,
            node_id=values.get("node_id"),
            front=values["front"],
            back=values["back"],
            difficulty=values.get("difficulty", 2),
            is_suspended=values.get("is_suspended", False),
            repetitions=0,
            interval_days=0,
            ease_factor=2.5,
            lapses=0,
            last_reviewed_at=None,
            next_review_at=current_time,
            created_at=current_time,
            updated_at=current_time,
        )

    @staticmethod
    def list_flashcards(
        actor_id: str,
        page: int,
        limit: int,
        subject_id: int | None = None,
        is_suspended: bool | None = None,
    ) -> tuple[list[Flashcard], dict]:
        if subject_id is not None:
            FlashcardService._require_owned_subject(subject_id, actor_id)
        rows, total = FlashcardRepository.list_flashcards(
            user_id=actor_id,
            offset=(page - 1) * limit,
            limit=limit,
            subject_id=subject_id,
            is_suspended=is_suspended,
        )
        return rows, _pagination_meta(page, limit, total)

    @staticmethod
    def list_due_reviews(
        actor_id: str,
        page: int,
        limit: int,
        subject_id: int | None = None,
    ) -> tuple[list[Flashcard], dict]:
        if subject_id is not None:
            FlashcardService._require_owned_subject(subject_id, actor_id)
        current_time = utc_now()
        rows, total = FlashcardRepository.list_due(
            user_id=actor_id,
            now=current_time,
            offset=(page - 1) * limit,
            limit=limit,
            subject_id=subject_id,
        )
        return rows, _pagination_meta(page, limit, total)

    @staticmethod
    def submit_review(actor_id: str, flashcard_id: int, quality: int) -> tuple[Flashcard, dict]:
        card = FlashcardRepository.get(flashcard_id)
        if card is None:
            raise FlashcardServiceError("Flashcard was not found", "FLASHCARD_NOT_FOUND", 404)
        if card.user_id != actor_id:
            raise FlashcardServiceError("Forbidden", "FORBIDDEN", 403)

        previous_interval = card.interval_days
        updated = apply_sm2(
            repetitions=card.repetitions,
            interval_days=card.interval_days,
            ease_factor=card.ease_factor,
            lapses=card.lapses,
            quality=quality,
            reviewed_at=utc_now(),
        )
        for key, val in updated.items():
            setattr(card, key, val)

        try:
            FlashcardRepository.commit()
        except SQLAlchemyError as exc:
            FlashcardRepository.rollback()
            raise FlashcardServiceError("Database unavailable", "DATABASE_UNAVAILABLE", 503) from exc

        review_summary = {
            "quality": quality,
            "previous_interval_days": previous_interval,
            "new_interval_days": card.interval_days,
            "ease_factor": card.ease_factor,
            "repetitions": card.repetitions,
            "next_review_at": iso_utc(card.next_review_at),
        }
        return card, review_summary
