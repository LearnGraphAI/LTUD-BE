from flask import current_app
from flask_jwt_extended import get_jwt_identity
from marshmallow import ValidationError

from app.schemas.subject_schema import (
    SubjectCreateSchema,
    SubjectUpdateSchema,
    serialize_subject,
)
from app.services.subject_service import SubjectService, SubjectServiceError
from app.utils.response import error_response, success_response
from app.utils.datetime_utils import iso_utc


class SubjectController:
    @staticmethod
    def _run(action, message: str = "Request successful", code: str = "SUCCESS", status_code: int = 200):
        try:
            result = action()
            if result is None:
                return success_response(data=None, message=message, code=code, status_code=status_code)
            if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
                rows, meta = result
                data = [serialize_subject(subj, docs, gaps) for subj, docs, gaps in rows]
                return success_response(data=data, message=message, code=code, status_code=status_code, meta=meta)
            subj, docs, gaps = result
            return success_response(
                data=serialize_subject(subj, docs, gaps),
                message=message,
                code=code,
                status_code=status_code,
            )
        except SubjectServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

    @staticmethod
    def list_subjects(page: int, limit: int, search: str | None, sort: str):
        return SubjectController._run(
            lambda: SubjectService.list_subjects(get_jwt_identity(), page, limit, search, sort)
        )

    @staticmethod
    def get_subject(subject_id: int):
        return SubjectController._run(
            lambda: SubjectService.get_subject(subject_id, get_jwt_identity())
        )

    @staticmethod
    def list_study_sessions(subject_id: int, page: int, limit: int, completed: bool = True):
        try:
            sessions, meta = SubjectService.list_study_sessions(
                subject_id, get_jwt_identity(), page, limit, completed
            )
        except SubjectServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(data={"sessions": [{
            "id": session.id,
            "subject_id": session.subject_id,
            "duration_minutes": session.duration_minutes,
            "created_at": iso_utc(session.created_at),
            "completed_at": iso_utc(session.completed_at),
        } for session in sessions]}, meta=meta)

    @staticmethod
    def create_subject(payload: dict):
        try:
            values = SubjectCreateSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)
        return SubjectController._run(
            lambda: SubjectService.create_subject(get_jwt_identity(), values),
            message="Subject created",
            code="CREATED",
            status_code=201,
        )

    @staticmethod
    def update_subject(subject_id: int, payload: dict):
        try:
            values = SubjectUpdateSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)
        return SubjectController._run(
            lambda: SubjectService.update_subject(subject_id, get_jwt_identity(), values),
            message="Subject updated",
        )

    @staticmethod
    def delete_subject(subject_id: int):
        return SubjectController._run(
            lambda: SubjectService.delete_subject(subject_id, get_jwt_identity(), current_app.config),
            message="Subject deleted",
        )
