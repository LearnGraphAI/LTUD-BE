from functools import wraps

from flask import request
from flask_jwt_extended import get_jwt_identity
from marshmallow import ValidationError

from app.controllers.graph_errors import graph_error, validation_error
from app.schemas.diagnostic_schema import MAX_ID
from app.schemas.review_schema import GenerationScope, HistoryScope, Reminder, ReviewScope
from app.services import review_service
from app.services.graph_errors import GraphServiceError
from app.services.review_calendar import reminder_settings
from app.utils.response import success_response


def _endpoint(operation):
    @wraps(operation)
    def run(*args):
        try:
            if any(len(values) != 1 for _, values in request.args.lists()):
                raise ValidationError("Repeated query parameter.")
            response, status = operation(get_jwt_identity(), *args)
            response.headers["Cache-Control"] = "private, no-store"
            return response, status
        except ValidationError as exc:
            return validation_error(exc)
        except GraphServiceError as exc:
            return graph_error(exc)
    return run


@_endpoint
def status(actor, sid):
    if not 1 <= sid <= MAX_ID:
        raise ValidationError("Expected a positive subject ID.", "subject_id")
    return success_response(review_service.generation_status(actor, sid, **GenerationScope().load(request.args)))


@_endpoint
def reminder(actor):
    if request.args:
        raise ValidationError("Unexpected query parameter.")
    if request.method == "PUT":
        return success_response(review_service.save_reminder(actor, Reminder().load(request.get_json())))
    return success_response(reminder_settings(actor))


@_endpoint
def overview(actor):
    return success_response(review_service.overview(actor, **ReviewScope().load(request.args)))


@_endpoint
def history(actor):
    rows, meta = review_service.history(actor, **HistoryScope().load(request.args))
    return success_response(rows, meta=meta)
