from flask import current_app, request
from marshmallow import ValidationError

from app.controllers.diagnostic_controller import _endpoint
from app.schemas.diagnostic_schema import HistoryPage, SubmitAnswer
from app.schemas.quiz_schema import GlobalLibraryPage, LibraryPage, PracticeQuiz, RenameQuiz
from app.services import diagnostic_service, quiz_service as service
from app.utils.response import success_response


def _empty() -> None:
    if request.get_data() and request.get_json() != {}:
        raise ValidationError("Omit the body or provide an empty object.")


def _page(schema: HistoryPage) -> dict:
    if any(len(request.args.getlist(k)) > 1 for k in request.args):
        raise ValidationError("Repeated query parameters.")
    return schema.load(request.args.to_dict())


@_endpoint
def create(actor, sid, _):
    values = PracticeQuiz().load(request.get_json())
    data = service.generate(actor, sid, values, current_app.config)
    return success_response(data, "Quiz generated", "CREATED", 201)


@_endpoint
def library(actor, sid, _):
    query = _page(GlobalLibraryPage() if sid is None else LibraryPage())
    data, meta = service.library(actor, query.pop("subject_id", sid), **query)
    return success_response(data, meta=meta)


@_endpoint
def detail(actor, sid, quiz_id, session_id=None):
    return success_response(service.detail(actor, sid, quiz_id, session_id))


@_endpoint
def rename(actor, sid, quiz_id):
    title = RenameQuiz().load(request.get_json())["title"]
    return success_response(service.edit(actor, sid, quiz_id, title))


@_endpoint
def delete(actor, sid, quiz_id):
    _empty()
    return success_response(service.edit(actor, sid, quiz_id, None))


@_endpoint
def start(actor, sid, quiz_id):
    _empty()
    data, created = service.start(actor, sid, quiz_id)
    if created:
        return success_response(data, "Session started", "CREATED", 201)
    return success_response(data)


@_endpoint(paginated=True)
def history(actor, sid, quiz_id):
    data, meta = service.history(actor, sid, quiz_id, **_page(HistoryPage()))
    return success_response(data, meta=meta)


@_endpoint
def submit(actor, sid, quiz_id, session_id):
    values = SubmitAnswer().load(request.get_json())
    data, created = diagnostic_service.submit(actor, sid, quiz_id, values, current_app.config, session_id)
    if created:
        return success_response(data, "Answer recorded", "CREATED", 201)
    return success_response(data)


@_endpoint
def complete(actor, sid, quiz_id, session_id):
    _empty()
    return success_response(service.complete(actor, sid, quiz_id, session_id))
