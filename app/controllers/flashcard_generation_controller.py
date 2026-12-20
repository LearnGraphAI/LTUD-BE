from functools import wraps

from flask import current_app, request
from flask_jwt_extended import get_jwt_identity
from marshmallow import ValidationError

from app.controllers.graph_errors import graph_error, validation_error
from app.schemas.diagnostic_schema import MAX_ID
from app.schemas.flashcard_generation_schema import ConfirmCards, EditCard, GenerateCards
from app.services import flashcard_generation_service as service
from app.services.ai_service import AiServiceError
from app.services.auth_service import AuthError
from app.services.graph_errors import GraphServiceError
from app.utils.response import error_response, success_response


def _endpoint(operation):
    @wraps(operation)
    def run(*ids):
        try:
            if any(not 1 <= key <= MAX_ID for key in ids) or request.args:
                raise ValidationError("Invalid ID or unexpected query parameters.")
            response, status = operation(get_jwt_identity(), *ids)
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
def preview(actor, sid):
    values = GenerateCards().load(request.get_json())
    return success_response(service.preview(actor, sid, values, current_app.config), "Flashcards ready for review")


@_endpoint
def confirm(actor):
    values = ConfirmCards().load(request.get_json())
    return success_response(service.confirm(actor, values), "Flashcards created", "CREATED", 201)


@_endpoint
def detail(actor: str, card_id: int):
    return success_response(service.detail(actor, card_id))


@_endpoint
def edit(actor, card_id):
    values = EditCard().load(request.get_json(), partial=True)
    return success_response(service.edit(actor, card_id, values), "Flashcard updated")


@_endpoint
def remove(actor, card_id):
    if request.get_data():
        raise ValidationError("Delete takes no body.")
    return success_response(service.remove(actor, card_id), "Flashcard deleted")
