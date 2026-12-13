from datetime import date, datetime, timedelta
import math
from app.utils.datetime_utils import utc_now, to_utc

from app.repositories.analytics_repository import AnalyticsRepository


EBBINGHAUS_CURVE_DAYS = (0, 1, 3, 7, 14, 21, 30)


class AnalyticsServiceError(Exception):
    def __init__(self, message: str, code: str, status_code: int, errors=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.errors = errors


def compute_streaks(timestamps: list[datetime], today_utc: date) -> tuple[int, int]:
    """Compute current and longest UTC daily study streaks from activity timestamps."""
    if not timestamps:
        return 0, 0

    active_days = sorted({to_utc(ts).date() for ts in timestamps})
    day_set = set(active_days)

    anchor = today_utc if today_utc in day_set else (today_utc - timedelta(days=1) if (today_utc - timedelta(days=1)) in day_set else None)
    current_streak = 0
    if anchor is not None:
        cursor = anchor
        while cursor in day_set:
            current_streak += 1
            cursor -= timedelta(days=1)

    longest_streak = 1
    run = 1
    for prev, curr in zip(active_days, active_days[1:]):
        if (curr - prev).days == 1:
            run += 1
            if run > longest_streak:
                longest_streak = run
        else:
            run = 1

    return current_streak, longest_streak


def compute_ebbinghaus_retention(nodes, current_time: datetime) -> dict:
    """Estimate current Ebbinghaus retention R = exp(-t / S) and 30-day forgetting curve."""
    reviewed = [node for node in nodes if node.last_reviewed_at is not None]
    if not reviewed:
        return {
            "average_retention_percent": 0.0,
            "reviewed_concepts_count": 0,
            "average_stability_days": 0.0,
            "curve": [
                {"day": day, "retention_percent": round(math.exp(-day / 5.0) * 100.0, 1)}
                for day in EBBINGHAUS_CURVE_DAYS
            ],
        }

    retentions = []
    stabilities = []
    for node in reviewed:
        stability_days = 1.0 + (max(0, min(100, node.mastery_score)) / 100.0) * 13.0
        elapsed_days = max(0.0, (current_time - to_utc(node.last_reviewed_at)).total_seconds() / 86400)
        retention = math.exp(-elapsed_days / stability_days) * 100.0
        retentions.append(retention)
        stabilities.append(stability_days)

    avg_stability = sum(stabilities) / len(stabilities)
    return {
        "average_retention_percent": round(sum(retentions) / len(retentions), 1),
        "reviewed_concepts_count": len(reviewed),
        "average_stability_days": round(avg_stability, 2),
        "curve": [
            {"day": day, "retention_percent": round(math.exp(-day / avg_stability) * 100.0, 1)}
            for day in EBBINGHAUS_CURVE_DAYS
        ],
    }


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AnalyticsService:
    VALID_SEARCH_TYPES = ("all", "subjects", "documents", "concepts")

    @staticmethod
    def get_overview(actor_id: str, subject_id: int | None = None) -> dict:
        if subject_id is not None:
            subject = AnalyticsRepository.get_subject(subject_id)
            if subject is None:
                raise AnalyticsServiceError("Subject was not found", "SUBJECT_NOT_FOUND", 404)
            if subject.user_id != actor_id:
                raise AnalyticsServiceError("Forbidden", "FORBIDDEN", 403)

        current_time = utc_now()
        today_utc = current_time.date()

        timestamps = AnalyticsRepository.activity_timestamps(actor_id, subject_id)
        current_streak, longest_streak = compute_streaks(timestamps, today_utc)
        total_minutes, completed_sessions = AnalyticsRepository.study_time_summary(actor_id, subject_id)
        nodes = AnalyticsRepository.concept_nodes_for_user(actor_id, subject_id)
        due_concepts_count = sum(
            1 for node in nodes if node.next_review_at is not None and to_utc(node.next_review_at) <= current_time
        )
        retention = compute_ebbinghaus_retention(nodes, current_time)
        weak_concepts = AnalyticsRepository.weak_concepts(actor_id, subject_id=subject_id, limit=10)

        return {
            "streak": {
                "current_days": current_streak,
                "longest_days": longest_streak,
            },
            "study_time": {
                "total_minutes": total_minutes,
                "completed_sessions": completed_sessions,
            },
            "due_reviews_count": due_concepts_count,
            "ebbinghaus_retention": retention,
            "weak_concepts": weak_concepts,
        }

    @staticmethod
    def global_search(
        actor_id: str,
        query: str | None,
        search_type: str = "all",
        limit: int = 10,
    ) -> tuple[dict, dict]:
        trimmed = query.strip() if isinstance(query, str) else ""
        if not trimmed or len(trimmed) > 100:
            raise AnalyticsServiceError(
                "Invalid search query",
                "VALIDATION_ERROR",
                422,
                {"q": ["Search query q must contain 1-100 nonblank characters"]},
            )
        if search_type not in AnalyticsService.VALID_SEARCH_TYPES:
            raise AnalyticsServiceError(
                "Invalid search type",
                "VALIDATION_ERROR",
                422,
                {"type": [f"Must be one of: {', '.join(AnalyticsService.VALID_SEARCH_TYPES)}"]},
            )

        pattern = f"%{_escape_like(trimmed)}%"
        subjects = (
            AnalyticsRepository.search_subjects(actor_id, pattern, limit)
            if search_type in ("all", "subjects")
            else []
        )
        documents = (
            AnalyticsRepository.search_documents(actor_id, pattern, limit)
            if search_type in ("all", "documents")
            else []
        )
        concepts = (
            AnalyticsRepository.search_concepts(actor_id, pattern, limit)
            if search_type in ("all", "concepts")
            else []
        )

        data = {
            "query": trimmed,
            "subjects": subjects,
            "documents": documents,
            "concepts": concepts,
        }
        meta = {
            "counts": {
                "subjects": len(subjects),
                "documents": len(documents),
                "concepts": len(concepts),
                "total": len(subjects) + len(documents) + len(concepts),
            }
        }
        return data, meta
