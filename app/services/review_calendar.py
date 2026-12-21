from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.repositories.flashcard_repository import FlashcardRepository


def reminder_settings(actor: str) -> dict:
    row = FlashcardRepository.settings(actor)
    if row is None:
        return {"enabled": False, "time": "20:00", "timezone": "Asia/Ho_Chi_Minh"}
    return {"enabled": row.enabled, "time": row.reminder_time, "timezone": row.timezone}


def midnight_utc(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=zone).astimezone(timezone.utc)


def next_midnight_utc(actor: str, now: datetime) -> datetime:
    zone = ZoneInfo(reminder_settings(actor)["timezone"])
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    return midnight_utc(tomorrow, zone)
