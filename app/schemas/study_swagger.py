"""Swagger 2 definitions for lesson delivery and diagnostic reassessment."""

from app.schemas.diagnostic_swagger import DURATION, PAGINATION, QUIZ_ID, STEP
from app.schemas.graph_swagger import BOOL, ID, INTEGER, NULL_TEXT, NULL_TIME, TEXT, TIME, array, envelope, obj, ref

INDEX = {**INTEGER, "minimum": 0, "maximum": 9}
DRILL_INDEX = {**INTEGER, "minimum": 0, "maximum": 5}
HISTORY = {"id": ID, "subject_id": ID, "duration_minutes": INTEGER, "created_at": TIME, "completed_at": NULL_TIME}
DRILL = obj({"question_text": {**TEXT, "example": "Which route costs less?"},
             "drill_index": DRILL_INDEX, "user_answer": NULL_TEXT,
             "is_correct": {**BOOL, "x-nullable": True}, "feedback": NULL_TEXT,
             "options_json": array(TEXT, minItems=4, maxItems=4)})
LESSON = obj({
    **STEP, "step_index": INDEX, "minutes": {**INTEGER, "minimum": 2, "maximum": 20},
    "analogy_explanation": {**TEXT, "example": "Think of a discount on a route."},
    "counter_examples": array(TEXT, minItems=1, maxItems=3), "active_recall_drills": array(DRILL, minItems=1, maxItems=6),
    "current_drill_index": {**DRILL_INDEX, "x-nullable": True},
    "user_answer": NULL_TEXT, "is_correct": {**BOOL, "x-nullable": True}, "feedback": NULL_TEXT,
    "completed_at": NULL_TIME,
})
STUDY_DEFINITIONS = {
    "StartStudy": {"type": "object", "additionalProperties": False, "properties": {"duration_minutes": DURATION},
                   "example": {"duration_minutes": 15}},
    "StudyProgress": {**obj({"step_index": INDEX, "drill_index": {**DRILL_INDEX, "default": 0},
                             "user_answer": {**TEXT, "pattern": "^[A-Da-d]$"}}, optional=("drill_index",)),
                      "additionalProperties": False, "example": {"step_index": 0, "drill_index": 0, "user_answer": "B"}},
    "StudyEnvelope": envelope(obj({
        **HISTORY, "duration_minutes": DURATION, "is_completed": BOOL, "completed_steps": INTEGER,
        "current_step_index": {**INDEX, "x-nullable": True}, "steps": array(LESSON, minItems=1, maxItems=10),
        "reassessment_quiz_ids": array(QUIZ_ID, maxItems=2),
    })),
    "StudyHistoryEnvelope": {"allOf": [ref("Envelope"), obj({
        "data": obj({"sessions": array(obj(HISTORY))}), "meta": obj({"pagination": PAGINATION}),
    })]},
    "ReassessmentEnvelope": envelope(obj({"session_id": ID, "quizzes": array(ref("DiagnosticQuiz"), minItems=1,
                                                                               maxItems=2)})),
}


def operation(summary: str, action: str) -> dict:
    path_id = "subject_id" if action == "start" else "session_id"
    params = [{"name": path_id, "in": "path", "required": True, **ID}]
    errors = {401: "JWT required", 403: "FORBIDDEN", 404: "Subject, session or active concept not found",
              409: "No path, stale source, unsupported session, incomplete drills or conflicting step",
              422: "VALIDATION_ERROR", 503: "DATABASE_UNAVAILABLE or SERVICE_UNAVAILABLE"}
    if action != "detail":
        body = {"start": ref("StartStudy"), "progress": ref("StudyProgress")}.get(
            action, {"type": "object", "additionalProperties": False})
        params.append({"name": "body", "in": "body", "required": action == "progress", "schema": body})
        errors.update({400: "Malformed JSON", 415: "Expected application/json"})
    if action in ("start", "reassess"):
        errors.update({429: "RATE_LIMITED", 502: "AI_SERVICE_ERROR", 504: "AI_SERVICE_TIMEOUT"})
    responses = {str(code): {"description": msg, "schema": ref("Envelope")} for code, msg in errors.items()}
    success = ref("ReassessmentEnvelope" if action == "reassess" else "StudyEnvelope")
    responses["201" if action in ("start", "reassess") else "200"] = {"description": summary, "schema": success}
    if action == "reassess":
        responses["200"] = {"description": "Existing reassessment", "schema": success}
    return {"tags": ["Study sessions"], "summary": summary, "security": [{"Bearer": []}],
            "parameters": params, "responses": responses}
