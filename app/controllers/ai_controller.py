from flask import current_app
from marshmallow import ValidationError

from app.controllers.graph_errors import graph_error, validation_error
from app.services.graph_errors import GraphServiceError
from app.schemas.ai_schema import ExtractGraphRequestSchema, LayoutGraphRequestSchema
from app.services.ai_service import AiService, AiServiceError
from app.services.preview_service import extract_preview
from app.services.storage_service import StorageServiceError
from app.services.subject_service import SubjectServiceError
from app.utils.response import success_response


def _extract_from_scan(payload, actor_id=None, require_pdf=False):
    try:
        values = ExtractGraphRequestSchema().load(payload)
        data = extract_preview(values, actor_id, require_pdf, current_app.config)
    except ValidationError as exc:
        return validation_error(exc)
    except (GraphServiceError, SubjectServiceError, StorageServiceError, AiServiceError) as exc:
        return graph_error(exc)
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
            return validation_error(exc)

        try:
            data = AiService.layout_graph(current_app.config, values)
        except AiServiceError as exc:
            return graph_error(exc)

        return success_response(
            data=data,
            message="Knowledge graph layout computed successfully",
            code="SUCCESS",
            status_code=200,
        )
