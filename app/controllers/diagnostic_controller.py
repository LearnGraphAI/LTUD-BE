import re
from functools import wraps

from flask import current_app, request
from flask_jwt_extended import get_jwt_identity
from marshmallow import ValidationError

from app.controllers.graph_errors import graph_error, validation_error
from app.schemas.diagnostic_schema import MAX_ID, GenerateQuiz, HistoryPage, PathQuery, SubmitAnswer
from app.services import diagnostic_service as service, learning_service
from app.services.ai_service import AiServiceError
from app.services.auth_service import AuthError
from app.services.graph_errors import GraphServiceError
from app.utils.response import error_response, success_response


def _endpoint(operation=None, *, paginated=False):
    if operation is None:
        return lambda fn: _endpoint(fn, paginated=paginated)

    @wraps(operation)
    def run(subject_id, quiz_id=None, *, attempt_id=None, session_id=None):
        try:
            if subject_id is not None and not 1 <= subject_id <= MAX_ID:
                raise ValidationError("Invalid subject ID.", "subject_id")
            if quiz_id is not None and not re.fullmatch("[0-9a-f]{32}", quiz_id):
                raise ValidationError("Invalid quiz ID.", "quiz_id")
            if attempt_id is not None and not 1 <= attempt_id <= MAX_ID:
                raise ValidationError("Invalid attempt ID.", "attempt_id")
            if session_id is not None and not 1 <= session_id <= MAX_ID:
                raise ValidationError("Invalid session ID.", "session_id")
            if request.args and (request.method not in ("GET", "HEAD") or attempt_id is not None
                                 or (quiz_id is not None and not paginated)):
                raise ValidationError("Unexpected query parameters.")
            resource_id = attempt_id if attempt_id is not None else quiz_id
            kwargs = {"session_id": session_id} if session_id is not None else {}
            response, status = operation(get_jwt_identity(), subject_id, resource_id, **kwargs)
            response.headers["Cache-Control"] = "private, no-store"
            return response, status
        except ValidationError as exc:
            return validation_error(exc)
        except (GraphServiceError, AiServiceError) as exc:
            return graph_error(exc)
        except AuthError as exc:
            return error_response(str(exc), exc.code, exc.status, headers={"Retry-After": str(exc.retry_after)})
    return run


@_endpoint
def generate(actor, sid, _quiz_id):
    data = service.generate(actor, sid, GenerateQuiz().load(request.get_json()), current_app.config)
    return success_response(data, "Diagnostic quiz generated", "CREATED", 201)


@_endpoint
def detail(actor, sid, quiz_id):
    return success_response(service.detail(actor, sid, quiz_id))


@_endpoint
def history(actor, sid, _quiz_id):
    if any(len(request.args.getlist(k)) > 1 for k in request.args):
        raise ValidationError("Repeated query parameters.")
    page = HistoryPage().load(request.args.to_dict())
    data, meta = service.history(actor, sid, **page)
    return success_response(data, meta=meta)


@_endpoint
def submit(actor, sid, quiz_id):
    data, created = service.submit(actor, sid, quiz_id, SubmitAnswer().load(request.get_json()), current_app.config)
    if created:
        return success_response(data, "Answer recorded", "CREATED", 201)
    return success_response(data, "Answer already recorded")


@_endpoint
def root_cause(actor, sid, attempt_id):
    if request.method == "POST":
        if request.get_data() and request.get_json() != {}:
            raise ValidationError("Omit the body or provide an empty object.")
        return success_response(learning_service.analyze(actor, sid, attempt_id, current_app.config))
    return success_response(learning_service.analysis(actor, sid, attempt_id))


@_endpoint
def learning_path(actor, sid, _unused):
    if any(len(request.args.getlist(k)) > 1 for k in request.args):
        raise ValidationError("Repeated query parameters.")
    query = PathQuery().load(request.args.to_dict())
    return success_response(learning_service.recommendations(actor, sid, **query))


@_endpoint
def knowledge_gaps(actor, sid, _unused):
    if request.args:
        raise ValidationError("Unexpected query parameters.")
    return success_response(learning_service.recommendations(actor, sid))
