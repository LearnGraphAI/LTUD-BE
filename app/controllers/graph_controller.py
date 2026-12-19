from flask import current_app
from marshmallow import ValidationError

from app.schemas.graph_schema import GraphCommitRequestSchema, PresignScanUploadRequestSchema, SubmitPreviewSchema
from app.services.graph_service import GraphService, GraphServiceError
from app.services.ai_service import AiServiceError
from app.services.subject_service import SubjectServiceError
from app.services.preview_service import get_previews, get_user_previews
from app.services.storage_service import StorageServiceError
from app.services.summary_service import get_summary
from app.utils.response import error_response, success_response


class GraphController:
    @staticmethod
    def user_previews(actor_id: str):
        return success_response(data=get_user_previews(actor_id), message="Active previews loaded",
                                headers={"Cache-Control": "private, no-store"})

    @staticmethod
    def previews(subject_id, actor_id, scan_id=None):
        try:
            data = get_previews(subject_id, actor_id, current_app.config, scan_id)
        except (SubjectServiceError, StorageServiceError) as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(data=data, message="Preview loaded", headers={"Cache-Control": "private, no-store"})

    @staticmethod
    def summary(subject_id: int, actor_id: str, scan_id: int | None = None):
        try:
            data = get_summary(subject_id, actor_id, current_app.config, scan_id)
        except (SubjectServiceError, AiServiceError) as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(data=data, message="Summary loaded", headers={"Cache-Control": "private, no-store"})

    @staticmethod
    def get_subject_graph(subject_id: int, actor_id: str):
        try:
            data = GraphService.get_subject_graph(subject_id, actor_id, current_app.config)
        except GraphServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(data=data, message="Subject graph loaded", code="SUCCESS", status_code=200)

    @staticmethod
    def presign_scan_upload(subject_id: int, actor_id: str, payload: dict):
        try:
            values = PresignScanUploadRequestSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)

        try:
            data = GraphService.presign_scan_upload(subject_id, actor_id, values, current_app.config)
        except GraphServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

        return success_response(
            data=data,
            message="Upload URL generated successfully",
            code="CREATED",
            status_code=201,
        )

    @staticmethod
    def get_scan_detail(subject_id: int, scan_id: int, actor_id: str):
        try:
            data = GraphService.get_scan_detail(subject_id, scan_id, actor_id, current_app.config)
        except GraphServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(data=data, message="Document scan loaded",
                                headers={"Cache-Control": "private, no-store"})

    @staticmethod
    def delete_scan(subject_id: int, scan_id: int, actor_id: str):
        try:
            GraphService.delete_scan(subject_id, scan_id, actor_id, current_app.config)
        except GraphServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(data=None, message="Document scan deleted", code="SUCCESS", status_code=200)

    @staticmethod
    def commit_graph(subject_id: int, actor_id: str, payload: dict):
        try:
            schema = GraphCommitRequestSchema() if "nodes" in payload else SubmitPreviewSchema()
            values = schema.load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)

        try:
            data = GraphService.commit_graph(subject_id, actor_id, values, current_app.config)
        except GraphServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)

        return success_response(
            data=data,
            message="Knowledge graph committed successfully",
            code="SUCCESS",
            status_code=200,
        )
