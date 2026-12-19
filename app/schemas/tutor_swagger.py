"""Swagger 2 models for scoped tutoring and chat history."""

from app.schemas.diagnostic_swagger import PAGINATION
from app.schemas.graph_swagger import BOOL, ID, INTEGER, TEXT, TIME, TITLE, array, envelope, obj, ref
from app.schemas.tutor_schema import MODES

MODE = {**TEXT, "enum": list(MODES), "default": "SOCRATIC"}
CONTENT = {**TEXT, "minLength": 1, "maxLength": 4000}
SCOPE = {
    "node_id": {**ID, "description": "Optional for SOCRATIC, EXPLAIN, KNOWLEDGE_GAP and PRACTICE"},
    "scan_id": {**ID, "description": "Required only for DOCUMENT_QA"},
    "attempt_id": {**ID, "description": "Required only for MISTAKE_REVIEW"},
    "session_id": {**ID, "description": "Required only for STUDY_SESSION"},
}
SOURCE = obj({"kind": {**TEXT, "enum": ["DOCUMENT", "SUBJECT", "CONCEPT", "LESSON", "MISTAKE", "PATH"]},
              "reference_id": ID, "title": TITLE, "excerpt": {**TEXT, "maxLength": 240},
              "offset": {**INTEGER, "minimum": 0}}, optional=("offset",))
THREAD = obj({"id": ID, "subject_id": ID, "title": TITLE, "mode": MODE,
              "scope": {"type": "object", "properties": SCOPE}, "created_at": TIME, "updated_at": TIME})
MESSAGE = obj({"id": ID, "conversation_id": ID, "role": {**TEXT, "enum": ["USER", "ASSISTANT"]},
               "content": CONTENT, "sources": array(SOURCE, maxItems=4), "insufficient_context": BOOL, "created_at": TIME})


def _list(item: dict) -> dict:
    return {"allOf": [ref("Envelope"), obj({"data": array(item), "meta": obj({"pagination": PAGINATION})})]}


TUTOR_DEFINITIONS = {
    "CreateTutor": {**obj({"subject_id": ID, "title": TITLE, "mode": MODE, **SCOPE},
                          optional=("mode", "title", *SCOPE)), "additionalProperties": False,
                    "example": {"subject_id": 7, "mode": "DOCUMENT_QA", "scan_id": 3}},
    "RenameTutor": {**obj({"title": TITLE}), "additionalProperties": False, "example": {"title": "FIFO"}},
    "SendTutor": {**obj({"content": CONTENT}), "additionalProperties": False, "example": {"content": "What is FIFO?"}},
    "TutorThread": envelope(THREAD),
    "TutorThreads": _list(THREAD),
    "TutorHistory": _list(MESSAGE),
    "TutorTurn": envelope(obj({"user_message": MESSAGE, "assistant_message": MESSAGE})),
    "TutorDeleted": envelope(obj({"id": ID})),
}


def operation(action: str) -> dict:
    summary, body, output = {
        "create": ("Open a subject conversation with fixed mode and scope", "CreateTutor", "TutorThread"),
        "rename": ("Rename a conversation", "RenameTutor", "TutorThread"),
        "remove": ("Delete a conversation and its messages", None, "TutorDeleted"),
        "send": ("Save a complete tutor turn with citations", "SendTutor", "TutorTurn"),
        "conversations": ("List owned conversations by last activity", None, "TutorThreads"),
        "messages": ("List messages in chronological order", None, "TutorHistory"),
    }[action]
    params = []
    errors = {401: "JWT required", 403: "FORBIDDEN", 404: "Subject, conversation or source not found",
              422: "VALIDATION_ERROR or NO_TUTOR_CONTEXT", 503: "Service unavailable"}
    if action not in ("create", "conversations"):
        params.append({"name": "conversation_id", "in": "path", "required": True, **ID})
    if action in ("conversations", "messages"):
        params.extend([{"name": "page", "in": "query", **ID, "default": 1, "maximum": 1000000},
                       {"name": "limit", "in": "query", **ID, "default": 20, "maximum": 100}])
    if action == "conversations":
        params.append({"name": "subject_id", "in": "query", **ID})
    if body:
        params.append({"name": "body", "in": "body", "required": True, "schema": ref(body)})
        errors.update({400: "Malformed JSON", 415: "Expected JSON"})
    if action in ("create", "send"):
        errors[409] = "Changed context, incomplete scan, correct answer or invalid study snapshot"
    if action == "send":
        errors.update({429: "RATE_LIMITED with Retry-After", 502: "AI_SERVICE_ERROR", 504: "AI_SERVICE_TIMEOUT"})
    responses = {str(k): {"description": v, "schema": ref("Envelope")} for k, v in errors.items()}
    responses["201" if action in ("create", "send") else "200"] = {"description": summary, "schema": ref(output)}
    return {"tags": ["Tutor"], "summary": summary, "security": [{"Bearer": []}],
            "parameters": params, "responses": responses}
