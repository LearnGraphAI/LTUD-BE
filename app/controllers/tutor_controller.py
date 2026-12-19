from functools import wraps

from flask import current_app, request
from flask_jwt_extended import get_jwt_identity
from marshmallow import ValidationError

from app.controllers.graph_errors import graph_error, validation_error
from app.schemas.diagnostic_schema import MAX_ID
from app.schemas.tutor_schema import ConversationPage, CreateConversation, Page, Rename, SendMessage
from app.services import tutor_service as service
from app.services.ai_service import AiServiceError
from app.services.auth_service import AuthError
from app.services.graph_errors import GraphServiceError
from app.utils.response import error_response, success_response


def _endpoint(operation):
    @wraps(operation)
    def run(*ids):
        try:
            if any(not 1 <= key <= MAX_ID for key in ids):
                raise ValidationError("Invalid conversation ID.")
            if request.method != "GET" and request.args:
                raise ValidationError("Unexpected query parameters.")
            if request.method in ("GET", "DELETE") and request.get_data():
                raise ValidationError("Unexpected body.")
            if any(len(request.args.getlist(key)) != 1 for key in request.args):
                raise ValidationError("Duplicate query parameters.")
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
def create(actor):
    values = CreateConversation().load(request.get_json(), partial=("title",))
    return success_response(service.create(actor, values), "Conversation created", "CREATED", 201)


@_endpoint
def conversations(actor):
    rows, meta = service.conversations(actor, ConversationPage().load(request.args))
    return success_response(rows, meta=meta)


@_endpoint
def messages(actor, cid):
    rows, meta = service.messages(actor, cid, Page().load(request.args))
    return success_response(rows, meta=meta)


@_endpoint
def send(actor, cid):
    content = SendMessage().load(request.get_json())["content"]
    data = service.send(actor, cid, content, current_app.config)
    return success_response(data, "Tutor turn created", "CREATED", 201)


@_endpoint
def rename(actor, cid):
    title = Rename().load(request.get_json())["title"]
    return success_response(service.rename(actor, cid, title), "Conversation renamed")


@_endpoint
def remove(actor, cid):
    return success_response(service.remove(actor, cid), "Conversation deleted")
