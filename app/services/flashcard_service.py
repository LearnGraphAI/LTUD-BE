from datetime import datetime, timedelta
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.flashcard import Flashcard, FlashcardReview
from app.repositories import diagnostic_repository, flashcard_source_repository
from app.repositories.flashcard_repository import FlashcardRepository
from app.schemas.flashcard_schema import serialize_flashcard
from app.services.graph_errors import GraphServiceError
from app.services.review_calendar import next_midnight_utc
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


def review_data(event: FlashcardReview) -> dict:
    return {
        "id": event.id, "flashcard_id": event.flashcard_id, "quality": event.quality,
        "previous_interval_days": event.previous_interval_days,
        "new_interval_days": event.new_interval_days, "ease_factor": event.ease_factor,
        "repetitions": event.repetitions, "reviewed_at": iso_utc(event.reviewed_at),
        "next_review_at": iso_utc(event.next_review_at),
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
            source_type="MANUAL",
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
        node_id: int | None = None,
        job_id: int | None = None,
    ) -> tuple[list[Flashcard], dict]:
        if subject_id is not None:
            FlashcardService._require_owned_subject(subject_id, actor_id)
        rows, total = FlashcardRepository.list_flashcards(
            user_id=actor_id,
            offset=(page - 1) * limit,
            limit=limit,
            subject_id=subject_id,
            is_suspended=is_suspended,
            node_id=node_id,
            job_id=job_id,
        )
        return rows, _pagination_meta(page, limit, total)

    @staticmethod
    def list_due_reviews(
        actor_id: str,
        page: int,
        limit: int,
        subject_id: int | None = None,
        *,
        include_later_today: bool = False,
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
            before=next_midnight_utc(actor_id, current_time) if include_later_today else None,
        )
        return rows, _pagination_meta(page, limit, total)

    @staticmethod
    def submit_review(actor_id: str, flashcard_id: int, quality: int,
                      request_id: str | None = None, *,
                      include_later_today: bool = False) -> tuple[dict, dict]:
        try:
            # The subject lock also serializes graph archival and card edits.
            if request_id:
                FlashcardRepository.lock_user(actor_id)
            sid = flashcard_source_repository.card_subject(flashcard_id)
            subject = diagnostic_repository.subject(sid, lock=True) if sid is not None else None
            if subject and subject.user_id != actor_id:
                raise GraphServiceError("Forbidden", "FORBIDDEN")
            card = flashcard_source_repository.get_card(sid, flashcard_id, lock=True) if subject else None
            if card is None:
                raise GraphServiceError("Flashcard was not found", "FLASHCARD_NOT_FOUND")
            if card.user_id != actor_id:
                raise GraphServiceError("Forbidden", "FORBIDDEN")
            prior = FlashcardRepository.review_by_key(actor_id, request_id) if request_id else None
            if prior is not None:
                if prior.flashcard_id != card.id or prior.quality != quality:
                    raise GraphServiceError("Request ID already used", "REVIEW_REQUEST_CONFLICT")
                result = review_data(prior)
            else:
                now = utc_now()
                if card.is_suspended:
                    raise GraphServiceError("Flashcard is suspended", "FLASHCARD_SUSPENDED")
                if card.node_id is not None and not FlashcardRepository.get_concept_node(card.node_id):
                    raise GraphServiceError("Concept is archived", "NODE_ARCHIVED")
                cutoff = next_midnight_utc(actor_id, now) if include_later_today else None
                not_due = card.next_review_at >= cutoff if cutoff is not None else card.next_review_at > now
                if not_due:
                    raise GraphServiceError("Flashcard is not due", "FLASHCARD_NOT_DUE")
                previous = card.interval_days
                changes = apply_sm2(card.repetitions, previous, card.ease_factor, card.lapses, quality, now)
                if cutoff is not None:
                    # A 25-hour local day can keep a 24-hour interval in today's queue.
                    changes["next_review_at"] = max(changes["next_review_at"], cutoff)
                for key, value in changes.items():
                    setattr(card, key, value)
                event = FlashcardReview(
                    user_id=actor_id, flashcard_id=card.id, request_id=request_id, quality=quality,
                    previous_interval_days=previous, new_interval_days=card.interval_days,
                    repetitions=card.repetitions, ease_factor=card.ease_factor, reviewed_at=now,
                    next_review_at=card.next_review_at,
                )
                db.session.add(event)
                db.session.flush()
                result = review_data(event)
            snapshot = serialize_flashcard(card)
            db.session.commit()
            return snapshot, result
        except Exception:
            db.session.rollback()
            raise
