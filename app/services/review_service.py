from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.extensions import db
from app.models.flashcard import FlashcardReminderSetting
from app.repositories import flashcard_job_repository as jobs
from app.repositories.flashcard_repository import FlashcardRepository as repo
from app.schemas.flashcard_schema import serialize_flashcard
from app.services.graph_errors import GraphServiceError
from app.services.diagnostic_service import _owned, _rollback_on_error
from app.services.flashcard_service import _pagination_meta, review_data
from app.utils.datetime_utils import utc_now


def generation_status(actor: str, sid: int, job_id: int | None = None) -> dict:
    _owned(actor, sid)
    job = jobs.current(sid, job_id)
    if job_id is not None and job is None:
        raise GraphServiceError("Flashcard job was not found", "FLASHCARD_JOB_NOT_FOUND")
    return {
        "job_id": job.id if job else None,
        "status": job.status if job else "IDLE",
        "total_nodes": len(job.node_ids) if job else 0,
        "processed_nodes": job.processed_nodes if job else 0,
        "generated_cards": job.generated_cards if job else 0,
        "failed_nodes": job.failed_nodes if job else 0,
    }


def reminder(actor: str) -> dict:
    row = repo.settings(actor)
    if row is None:
        return {"enabled": False, "time": "20:00", "timezone": "Asia/Ho_Chi_Minh"}
    return {"enabled": row.enabled, "time": row.reminder_time, "timezone": row.timezone}


@_rollback_on_error
def save_reminder(actor: str, values: dict) -> dict:
    repo.lock_user(actor)
    row = repo.settings(actor)
    now = utc_now()
    if row is None:
        row = FlashcardReminderSetting(user_id=actor, created_at=now)
        db.session.add(row)
    row.enabled = values["enabled"]
    row.timezone = values["timezone"]
    row.reminder_time = values["time"]
    row.updated_at = now
    db.session.commit()
    return values


def overview(actor: str, subject_id: int | None = None) -> dict:
    if subject_id is not None:
        _owned(actor, subject_id)
    settings = reminder(actor)
    tz = ZoneInfo(settings["timezone"])
    now = utc_now()
    today = now.astimezone(tz).date()
    days = [today + timedelta(days=i) for i in range(9)]
    midnight = [datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc) for day in days]
    cards, count = repo.list_due(actor, now, 0, 5, subject_id)
    counts = repo.upcoming(actor, subject_id, now, midnight[1:])
    return {
        "due_count": count,
        "due_cards": [serialize_flashcard(card) for card in cards],
        "later_today": counts.get(0, 0),
        "reviewed_today": repo.reviewed_count(actor, subject_id, midnight[0], midnight[1]),
        "upcoming": [{"date": days[i].isoformat(), "count": counts[i]} for i in range(1, 8) if i in counts],
        "reminder": settings,
    }


def history(actor: str, page: int, limit: int, subject_id: int | None = None) -> tuple[list, dict]:
    if subject_id is not None:
        _owned(actor, subject_id)
    events, count = repo.history(actor, subject_id, (page - 1) * limit, limit)
    return [review_data(event) for event in events], _pagination_meta(page, limit, count)
