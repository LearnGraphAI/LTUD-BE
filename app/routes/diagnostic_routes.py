from flasgger import swag_from
from flask import Blueprint
from flask_jwt_extended import jwt_required

from app.controllers import diagnostic_controller, quiz_controller
from app.schemas.quiz_swagger import practice_operation
from app.schemas.diagnostic_swagger import operation

diagnostic_bp = Blueprint("diagnostics", __name__)
QUIZZES = "/subjects/<int:subject_id>/diagnostic-quizzes"
CAUSE = "/subjects/<int:subject_id>/quiz-attempts/<int:attempt_id>/root-cause"


@diagnostic_bp.post(QUIZZES)
@jwt_required()
@swag_from(operation("Generate a diagnostic quiz", "QuizEnvelope", body="GenerateDiagnostic"))
def create_quiz(subject_id):
    return diagnostic_controller.generate(subject_id)


@diagnostic_bp.get(QUIZZES)
@jwt_required()
@swag_from(operation("List quizzes, newest first", "QuizHistoryEnvelope", history=True))
def list_quizzes(subject_id):
    return diagnostic_controller.history(subject_id)


@diagnostic_bp.get(QUIZZES + "/<quiz_id>")
@jwt_required()
@swag_from(operation("Resume or review a quiz", "QuizEnvelope", detail=True))
def read_quiz(subject_id, quiz_id):
    return diagnostic_controller.detail(subject_id, quiz_id)


@diagnostic_bp.post(QUIZZES + "/<quiz_id>/answers")
@jwt_required()
@swag_from(operation("Grade one answer and update mastery", "AnswerEnvelope", detail=True, body="SubmitDiagnostic"))
def answer_question(subject_id, quiz_id):
    return diagnostic_controller.submit(subject_id, quiz_id)


@diagnostic_bp.post(CAUSE)
@jwt_required()
@swag_from(operation("Analyze a mistake and prepare prerequisite MCQs", "CauseEnvelope", cause=True, analyze=True))
def analyze_mistake(subject_id, attempt_id):
    return diagnostic_controller.root_cause(subject_id, attempt_id=attempt_id)


@diagnostic_bp.get(CAUSE)
@jwt_required()
@swag_from(operation("Read analysis and verification results", "CauseEnvelope", cause=True))
def read_analysis(subject_id, attempt_id):
    return diagnostic_controller.root_cause(subject_id, attempt_id=attempt_id)


@diagnostic_bp.get("/subjects/<int:subject_id>/learning-path")
@jwt_required()
@swag_from(operation("Build a personalized learning path", "LearningPathEnvelope", path=True))
def learning_path(subject_id):
    return diagnostic_controller.learning_path(subject_id)


@diagnostic_bp.get("/subjects/<int:subject_id>/knowledge-gaps")
@jwt_required()
@swag_from(operation("List active gaps and fragile concepts in study order", "GapsEnvelope"))
def knowledge_gaps(subject_id):
    return diagnostic_controller.knowledge_gaps(subject_id)


PRACTICE = "/subjects/<int:subject_id>/quizzes"
PAPER = PRACTICE + "/<quiz_id>"
SESSIONS = PAPER + "/sessions"
RUN = SESSIONS + "/<int:session_id>"


@diagnostic_bp.post(PRACTICE)
@jwt_required()
@swag_from(practice_operation("Generate a fixed Vietnamese practice quiz", "PracticeDetail", "post", body="PracticeRequest"))
def practice_create(subject_id):
    return quiz_controller.create(subject_id)


@diagnostic_bp.get("/quizzes")
@jwt_required()
@swag_from(practice_operation("List my practice quizzes across subjects", "PracticeLibrary", "get", global_list=True))
def practice_global_library():
    return quiz_controller.library(None)


@diagnostic_bp.get(PRACTICE)
@jwt_required()
@swag_from(practice_operation("List practice quizzes by latest status", "PracticeLibrary", "get"))
def practice_library(subject_id):
    return quiz_controller.library(subject_id)


@diagnostic_bp.get(PAPER)
@jwt_required()
@swag_from(practice_operation("Preview or resume the latest session", "PracticeDetail", "get", paper=True))
def practice_detail(subject_id, quiz_id):
    return quiz_controller.detail(subject_id, quiz_id)


@diagnostic_bp.patch(PAPER)
@jwt_required()
@swag_from(practice_operation("Rename a quiz", "PracticeInfo", "patch", paper=True, body="PracticeName"))
def practice_rename(subject_id, quiz_id):
    return quiz_controller.rename(subject_id, quiz_id)


@diagnostic_bp.delete(PAPER)
@jwt_required()
@swag_from(practice_operation("Hide quiz and retain evidence", "PracticeInfo", "delete", paper=True))
def practice_delete(subject_id, quiz_id):
    return quiz_controller.delete(subject_id, quiz_id)


@diagnostic_bp.post(SESSIONS)
@jwt_required()
@swag_from(practice_operation("Start, resume or retake the same paper", "PracticeDetail", "post", paper=True))
def practice_start(subject_id, quiz_id):
    return quiz_controller.start(subject_id, quiz_id)


@diagnostic_bp.get(SESSIONS)
@jwt_required()
@swag_from(practice_operation("List sessions newest first", "PracticeHistory", "get", paper=True))
def practice_history(subject_id, quiz_id):
    return quiz_controller.history(subject_id, quiz_id)


@diagnostic_bp.get(RUN)
@jwt_required()
@swag_from(practice_operation("Review a specific session or its final result", "PracticeDetail", "get", paper=True, session=True))
def practice_review(subject_id, quiz_id, session_id):
    return quiz_controller.detail(subject_id, quiz_id, session_id=session_id)


@diagnostic_bp.post(RUN + "/answers")
@jwt_required()
@swag_from(practice_operation("Grade a session answer or prerequisite probe", "PracticeAnswer", "post", paper=True, session=True, body="SubmitDiagnostic"))
def practice_submit(subject_id, quiz_id, session_id):
    return quiz_controller.submit(subject_id, quiz_id, session_id=session_id)


@diagnostic_bp.post(RUN + "/complete")
@jwt_required()
@swag_from(practice_operation("Finish once with unanswered questions worth zero", "PracticeDetail", "post", paper=True, session=True))
def practice_complete(subject_id, quiz_id, session_id):
    return quiz_controller.complete(subject_id, quiz_id, session_id=session_id)
