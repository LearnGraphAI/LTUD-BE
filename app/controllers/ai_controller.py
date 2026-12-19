from flask import current_app
from marshmallow import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.schemas.ai_schema import ExtractGraphRequestSchema, LayoutGraphRequestSchema
from app.services.ai_service import AiService, AiServiceError
from app.services.preview_service import extract_preview
from app.services.storage_service import StorageServiceError
from app.services.subject_service import SubjectServiceError
from app.utils.response import error_response, success_response


def _extract_from_scan(payload, actor_id=None, require_pdf=False):
    try:
        values = ExtractGraphRequestSchema().load(payload)
        data = extract_preview(values, actor_id, require_pdf, current_app.config)
    except ValidationError as exc:
        return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)
    except (SubjectServiceError, StorageServiceError, AiServiceError) as exc:
        return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
    except SQLAlchemyError:
        db.session.rollback()
        return error_response("Could not save extraction", "DATABASE_UNAVAILABLE", 503)
    return success_response(data=data, message="Scan preview ready", headers={"Cache-Control": "private, no-store"})


class AiController:
    @staticmethod
    def extract_graph(payload, actor_id: str | None = None):
        return _extract_from_scan(payload, actor_id=actor_id, require_pdf=False)

    @staticmethod
    def extract_graph_pdf(payload, actor_id: str | None = None):
        return _extract_from_scan(payload, actor_id=actor_id, require_pdf=True)

    @staticmethod
    def layout_graph(payload):
        try:
            values = LayoutGraphRequestSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)

        try:
            data = AiService.layout_graph(current_app.config, values)
        except AiServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

        return success_response(
            data=data,
            message="Knowledge graph layout computed successfully",
            code="SUCCESS",
            status_code=200,
        )
