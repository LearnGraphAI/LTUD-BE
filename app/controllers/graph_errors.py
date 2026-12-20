"""Translate graph domain and request validation errors at the HTTP boundary."""

from app.services.graph_errors import GraphServiceError
from app.utils.response import error_response


_GRAPH_STATUS = {
    "EMPTY_FILE": 400,
    "FORBIDDEN": 403,
    "SCAN_NOT_FOUND": 404,
    "SUBJECT_NOT_FOUND": 404,
    "CONVERSATION_NOT_FOUND": 404,
    "TUTOR_CONTEXT_CHANGED": 409,
    "NO_TUTOR_CONTEXT": 422,
    "NODE_NOT_FOUND": 404,
    "FLASHCARD_NOT_FOUND": 404,
    "FLASHCARD_JOB_NOT_FOUND": 404,
    "FLASHCARD_NOT_DUE": 409,
    "FLASHCARD_SUSPENDED": 409,
    "REVIEW_REQUEST_CONFLICT": 409,
    "FLASHCARD_SOURCE_CHANGED": 409,
    "DUPLICATE_FLASHCARD": 409,
    "QUIZ_NOT_FOUND": 404,
    "QUIZ_SESSION_NOT_FOUND": 404,
    "QUIZ_COMPLETED": 409,
    "QUIZ_EMPTY": 409,
    "QUESTION_NOT_FOUND": 404,
    "ATTEMPT_NOT_FOUND": 404,
    "STUDY_SESSION_NOT_FOUND": 404,
    "NO_LEARNING_PATH": 409,
    "STUDY_SOURCE_CHANGED": 409,
    "STUDY_STEP_CONFLICT": 409,
    "STUDY_INCOMPLETE": 409,
    "UNSUPPORTED_STUDY_SESSION": 409,
    "ANALYSIS_NOT_FOUND": 404,
    "CORRECT_ANSWER": 409,
    "PREREQUISITE_CYCLE": 409,
    "ALREADY_ANSWERED": 409,
    "NODE_ARCHIVED": 409,
    "DIAGNOSTIC_CHANGED": 409,
    "PREVIEW_LIMIT_REACHED": 409,
    "SCAN_FAILED": 409,
    "SCAN_NOT_COMPLETED": 409,
    "SCAN_NOT_IN_PREVIEW": 409,
    "SCAN_STATE_CHANGED": 409,
    "SUMMARY_SOURCE_CHANGED": 409,
    "SCAN_EXPIRED": 410,
    "FILE_TOO_LARGE": 413,
    "IMAGE_TOO_LARGE": 413,
    "NO_COMPLETED_DOCUMENTS": 422,
    "NO_CONCEPTS": 422,
    "SUMMARY_SOURCE_EMPTY": 422,
    "VALIDATION_ERROR": 422,
    "STORAGE_ERROR": 502,
    "DATABASE_UNAVAILABLE": 503,
    "SERVICE_UNAVAILABLE": 503,
}


def graph_error(exc):
    status = _GRAPH_STATUS[exc.code] if isinstance(exc, GraphServiceError) else exc.status_code
    return error_response(str(exc), code=exc.code, status_code=status, errors=exc.errors)


def validation_error(exc):
    """Convert nested Marshmallow paths to field names with message arrays."""
    errors = {}

    def collect(messages, path):
        if isinstance(messages, dict):
            for key, value in messages.items():
                collect(value, f"{path}.{key}" if path else str(key))
        else:
            errors[path or "_schema"] = messages if isinstance(messages, list) else [messages]

    collect(exc.messages, "")
    return error_response("Request validation failed", "VALIDATION_ERROR", 422, errors)
