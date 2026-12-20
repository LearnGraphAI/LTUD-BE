"""Generate cards from committed graph nodes. No transaction spans the AI request."""
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from time import sleep
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.repositories import diagnostic_repository as diagnostics, flashcard_job_repository as jobs
from app.schemas.flashcard_generation_schema import AUTO_CARD_LIMIT, CARD_LIMIT
from app.services.ai_service import AiServiceError
from app.services.auth_service import AuthError
from app.services.flashcard_generation_service import preview
from app.services.flashcard_service import FlashcardService
from app.services.graph_errors import GraphServiceError
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)
BATCH = CARD_LIMIT // AUTO_CARD_LIMIT
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class Claim:
    job_id: int
    subject_id: int
    token: str
    node_ids: list[int]


def _claim(config: dict) -> Claim | None:
    now = utc_now()
    row = jobs.lock_ready(now)
    if row is None:
        db.session.rollback()
        return None
    row.status = "PROCESSING"
    row.lease_token = uuid4().hex
    row.updated_at = now
    row.available_at = now + timedelta(seconds=2 * config["AI_SERVICE_TIMEOUT_SECONDS"] + 60)
    start = row.processed_nodes
    # Isolate a bad concept instead of dropping an entire batch.
    size = 1 if row.attempts else BATCH
    claim = Claim(row.id, row.subject_id, row.lease_token, row.node_ids[start:start + size])
    db.session.commit()
    return claim


def _checkpoint(claim: Claim, cards: list[dict] | None, retry_after: int | None = None) -> None:
    subject = diagnostics.subject(claim.subject_id, lock=True)
    row = jobs.lock_lease(claim.job_id, claim.token)
    if subject is None or row is None:
        # Deleted subject or a replacement worker has already reclaimed this batch.
        db.session.rollback()
        return
    now = utc_now()
    row.lease_token = None
    row.updated_at = now
    row.available_at = now
    if retry_after is not None:
        row.available_at += timedelta(seconds=max(1, retry_after))
    elif cards is None and row.attempts + 1 < MAX_ATTEMPTS:
        row.attempts += 1
        row.available_at += timedelta(seconds=10 * row.attempts)
    else:
        slots: Counter[int] = Counter()
        for data in cards or []:
            slots[data["node_id"]] += 1
            card = FlashcardService.new_card(subject.user_id, subject.id, data, now)
            card.source_type = "AUTO_GRAPH"
            card.generation_job_id = row.id
            card.generation_slot = slots[data["node_id"]]
            db.session.add(card)
        row.attempts = 0
        row.failed_nodes += len(claim.node_ids) - len(slots)
        row.generated_cards += len(cards or [])
        row.processed_nodes += len(claim.node_ids)
        if row.processed_nodes == len(row.node_ids):
            row.status = "COMPLETED" if row.failed_nodes == 0 else (
                "PARTIALLY_COMPLETED" if row.generated_cards else "FAILED")
    db.session.commit()


def run_once(config: dict) -> bool:
    try:
        claim = _claim(config)
        if claim is None:
            return False
        subject = diagnostics.subject(claim.subject_id)
        if subject is None:
            return True
        actor = subject.user_id
        active = diagnostics.source_nodes(claim.subject_id, {"node_ids": claim.node_ids})
        ids = [node.id for node in active]
        values = {"mode": "AUTO_GRAPH", "node_ids": ids}
        try:
            cards = preview(actor, claim.subject_id, values, config)["cards"] if ids else []
            _checkpoint(claim, cards)
        except AuthError as exc:
            db.session.rollback()
            _checkpoint(claim, None, retry_after=exc.retry_after or 60)
        except (AiServiceError, GraphServiceError) as exc:
            db.session.rollback()
            logger.warning("Flashcard job %s deferred or failed (%s)", claim.job_id, exc.code)
            _checkpoint(claim, None)
        return True
    finally:
        db.session.remove()


def run_worker(app) -> None:
    if not app.config.get("AI_INTERNAL_API_KEY") or not app.config.get("AI_SERVICE_URL"):
        logger.warning("Flashcard worker disabled until the internal AI service is configured")
        return
    while True:
        try:
            with app.app_context():
                worked = run_once(app.config)
            if not worked:
                sleep(3)
        except SQLAlchemyError as exc:
            logger.error("Flashcard queue database error (%s)", type(exc).__name__)
            sleep(5)
        except Exception as exc:
            logger.error("Flashcard worker interrupted batch (%s)", type(exc).__name__)
            sleep(5)
