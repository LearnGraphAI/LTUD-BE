from flasgger import swag_from
from flask import Blueprint
from flask_jwt_extended import jwt_required

from app.controllers import diagnostic_controller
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
