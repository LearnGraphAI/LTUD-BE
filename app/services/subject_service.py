from app.utils.datetime_utils import utc_now
from sqlalchemy.exc import SQLAlchemyError

from app.models.learning import Subject
from app.repositories.graph_repository import GraphRepository
from app.repositories.subject_repository import SubjectRepository
from app.services.scan_cleanup import drain_deletions, enqueue_deletions


class SubjectServiceError(Exception):
    def __init__(self, message: str, code: str, status_code: int, errors=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.errors = errors


class SubjectService:
    VALID_SORTS = ("updated_at_desc", "updated_at_asc", "name_asc", "name_desc", "coverage_desc")

    @staticmethod
    def _now():
        return utc_now()

    @staticmethod
    def _owned_subject_row(subject_id: int, actor_id: str) -> tuple[Subject, int, int]:
        row = SubjectRepository.get_with_stats(subject_id)
        if row is None:
            raise SubjectServiceError("Subject was not found", "SUBJECT_NOT_FOUND", 404)
        subject, _doc_count, _gap_count = row
        if subject.user_id != actor_id:
            raise SubjectServiceError("Forbidden", "FORBIDDEN", 403)
        return row

    @staticmethod
    def list_subjects(
        actor_id: str,
        page: int,
        limit: int,
        search: str | None = None,
        sort: str = "updated_at_desc",
    ) -> tuple[list[tuple[Subject, int, int]], dict]:
        if sort not in SubjectService.VALID_SORTS:
            raise SubjectServiceError(
                "Invalid sort parameter",
                "VALIDATION_ERROR",
                422,
                {"sort": [f"Must be one of: {', '.join(SubjectService.VALID_SORTS)}"]},
            )
        rows, total = SubjectRepository.list_with_stats(
            user_id=actor_id,
            offset=(page - 1) * limit,
            limit=limit,
            search=search,
            sort=sort,
        )
        total_pages = (total + limit - 1) // limit if total > 0 else 0
        summary = SubjectRepository.dashboard_summary(actor_id)
        meta = {
            "pagination": {
                "page": page,
                "limit": limit,
                "total_items": total,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_previous": page > 1,
            },
            "summary": summary,
        }
        return rows, meta

    @staticmethod
    def get_subject(subject_id: int, actor_id: str) -> tuple[Subject, int, int]:
        return SubjectService._owned_subject_row(subject_id, actor_id)

    @staticmethod
    def list_study_sessions(subject_id: int, actor_id: str, page: int, limit: int, completed: bool = True):
        SubjectService._owned_subject_row(subject_id, actor_id)
        sessions, total = SubjectRepository.list_study_sessions(
            subject_id, (page - 1) * limit, limit, completed
        )
        total_pages = (total + limit - 1) // limit
        return sessions, {"pagination": {
            "page": page,
            "limit": limit,
            "total_items": total,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_previous": page > 1,
        }}

    @staticmethod
    def create_subject(actor_id: str, values: dict) -> tuple[Subject, int, int]:
        now = SubjectService._now()
        subject = Subject(
            user_id=actor_id,
            name=values["name"],
            code=values.get("code"),
            description=values.get("description"),
            color_hex=values.get("color_hex", "#4F46E5"),
            coverage_percent=values.get("coverage_percent", 0),
            created_at=now,
            updated_at=now,
        )
        try:
            SubjectRepository.add(subject)
            SubjectRepository.commit()
        except SQLAlchemyError as exc:
            SubjectRepository.rollback()
            raise SubjectServiceError("Database unavailable", "DATABASE_UNAVAILABLE", 503) from exc
        return subject, 0, 0

    @staticmethod
    def update_subject(subject_id: int, actor_id: str, values: dict) -> tuple[Subject, int, int]:
        subject, doc_count, gap_count = SubjectService._owned_subject_row(subject_id, actor_id)
        if "name" in values and values["name"] != subject.name:
            GraphRepository.lock_subject(subject_id)
            subject.invalidate_summary()
        for key in ("name", "code", "description", "color_hex", "coverage_percent"):
            if key in values:
                setattr(subject, key, values[key])
        subject.updated_at = SubjectService._now()
        try:
            SubjectRepository.commit()
        except SQLAlchemyError as exc:
            SubjectRepository.rollback()
            raise SubjectServiceError("Database unavailable", "DATABASE_UNAVAILABLE", 503) from exc
        return subject, doc_count, gap_count

    @staticmethod
    def delete_subject(subject_id: int, actor_id: str, config: dict | None = None) -> None:
        subject, _doc_count, _gap_count = SubjectService._owned_subject_row(subject_id, actor_id)
        GraphRepository.lock_subject(subject_id)
        storage_keys = GraphRepository.scan_storage_keys(subject_id)
        try:
            enqueue_deletions(storage_keys)
            SubjectRepository.delete(subject)
            SubjectRepository.commit()
        except SQLAlchemyError as exc:
            SubjectRepository.rollback()
            raise SubjectServiceError("Database unavailable", "DATABASE_UNAVAILABLE", 503) from exc

        if config and storage_keys:
            drain_deletions(config, storage_keys)
