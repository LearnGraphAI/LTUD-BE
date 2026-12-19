from functools import wraps

from flask import current_app, request
from flask_jwt_extended import get_jwt_identity
from marshmallow import Schema, ValidationError

from app.controllers.graph_errors import graph_error, validation_error
from app.schemas.diagnostic_schema import MAX_ID
from app.schemas.study_schema import StartStudy, StudyProgress
from app.services import study_service
from app.services.ai_service import AiServiceError
from app.services.auth_service import AuthError
from app.services.graph_errors import GraphServiceError
from app.utils.response import error_response, success_response


def _endpoint(operation):
    @wraps(operation)
    def run(resource_id):
        try:
            if not 1 <= resource_id <= MAX_ID:
                raise ValidationError("Invalid resource ID.")
            if request.args:
                raise ValidationError("Unexpected query parameters.")
            response, status = operation(get_jwt_identity(), resource_id)
            response.headers["Cache-Control"] = "private, no-store"
            return response, status
        except ValidationError as exc:
            return validation_error(exc)
        except (GraphServiceError, AiServiceError) as exc:
            return graph_error(exc)
        except AuthError as exc:
            return error_response(str(exc), exc.code, exc.status, headers={"Retry-After": str(exc.retry_after)})
    return run


def _body(schema):
    return schema.load(request.get_json() if request.get_data() else {})


@_endpoint
def start(actor, sid):
    values = _body(StartStudy())
    data = study_service.start(actor, sid, values["duration_minutes"], current_app.config)
    return success_response(data, "Study session created", "CREATED", 201)


@_endpoint
def detail(actor, session_id):
    return success_response(study_service.detail(actor, session_id))


@_endpoint
def progress(actor, session_id):
    values = _body(StudyProgress())
    return success_response(study_service.progress(actor, session_id, values["step_index"], values["user_answer"],
                                                   values["drill_index"]))


@_endpoint
def complete(actor, session_id):
    _body(Schema())
    return success_response(study_service.complete(actor, session_id))


@_endpoint
def reassess(actor, session_id):
    _body(Schema())
    data, created = study_service.reassess(actor, session_id, current_app.config)
    if created:
        return success_response(data, "Reassessment generated", "CREATED", 201)
    return success_response(data)
