from flasgger import swag_from
from flask import Blueprint
from flask_jwt_extended import jwt_required

from app.controllers import study_controller
from app.schemas.study_swagger import operation

study_bp = Blueprint("study", __name__)
SESSION = "/study-sessions/<int:session_id>"


@study_bp.post("/subjects/<int:subject_id>/study-sessions")
@jwt_required()
@swag_from(operation("Generate a lesson for the current learning path", "start"))
def start(subject_id):
    return study_controller.start(subject_id)


@study_bp.get(SESSION)
@jwt_required()
@swag_from(operation("Resume or review a saved study session", "detail"))
def detail(session_id):
    return study_controller.detail(session_id)


@study_bp.patch(SESSION + "/progress")
@jwt_required()
@swag_from(operation("Submit a choice for the current recall drill", "progress"))
def progress(session_id):
    return study_controller.progress(session_id)


@study_bp.post(SESSION + "/complete")
@jwt_required()
@swag_from(operation("Complete a session after passing every recall drill", "complete"))
def complete(session_id):
    return study_controller.complete(session_id)


@study_bp.post(SESSION + "/reassess")
@jwt_required()
@swag_from(operation("Generate or resume diagnostic quizzes for all studied concepts", "reassess"))
def reassess(session_id):
    return study_controller.reassess(session_id)
