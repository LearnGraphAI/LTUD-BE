"""Durable PostgreSQL queue. Callers commit graph changes and checkpoints."""
from datetime import datetime

from sqlalchemy import select

from app.extensions import db
from app.models.flashcard import FlashcardGenerationJob as Job

ACTIVE = ("PENDING", "PROCESSING")


def enqueue(subject_id: int, node_ids: list[int], now: datetime) -> int | None:
    if not node_ids:
        return None
    job = Job(subject_id=subject_id, node_ids=node_ids, status="PENDING",
              created_at=now, updated_at=now, available_at=now)
    db.session.add(job)
    db.session.flush()
    return job.id


def current(subject_id: int, job_id: int | None = None) -> Job | None:
    stmt = select(Job).where(Job.subject_id == subject_id)
    if job_id is not None:
        return db.session.scalar(stmt.where(Job.id == job_id))
    # The subject view prefers active work. A commit view requests its own ID.
    return db.session.scalar(stmt.order_by(Job.status.in_(ACTIVE).desc(), Job.id.desc()).limit(1))


def lock_ready(now: datetime) -> Job | None:
    return db.session.scalar(select(Job).where(Job.status.in_(ACTIVE), Job.available_at <= now)
                             .order_by(Job.available_at, Job.id).limit(1).with_for_update(skip_locked=True)
                             .execution_options(populate_existing=True))


def lock_lease(job_id: int, token: str) -> Job | None:
    return db.session.scalar(select(Job).where(Job.id == job_id, Job.lease_token == token)
                             .with_for_update().execution_options(populate_existing=True))
