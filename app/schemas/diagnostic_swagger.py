"""Swagger 2 schemas for authenticated diagnostic endpoints."""

from app.schemas.graph_swagger import BOOL, ID, INTEGER, TEXT, TIME, array, envelope, obj, ref

QUIZ_ID = {**TEXT, "pattern": "^[0-9a-f]{32}$", "example": "66cf9003ba024847ac502bcaee5619eb"}
SCORE = {**INTEGER, "minimum": 0, "maximum": 100}
KIND = {**TEXT, "enum": ["MCQ", "SOCRATIC_OPEN"]}
ANSWER = {**TEXT, "minLength": 1, "maxLength": 4000}
QUESTION = {
    "question_id": ID, "node_id": ID, "parent_question_id": {**ID, "x-nullable": True},
    "question_text": TEXT, "question_type": KIND, "difficulty": {**INTEGER, "minimum": 1, "maximum": 3},
    "options_json": array(TEXT, minItems=4, maxItems=4, **{"x-nullable": True}), "is_archived": BOOL,
}
ATTEMPT = obj({
    "attempt_id": ID, "question_id": ID, "user_answer": ANSWER, "score": SCORE,
    "is_correct": BOOL, "ai_feedback": TEXT, "timestamp": TIME,
})
PAGINATION = obj({"page": ID, "limit": ID, "total_items": INTEGER, "total_pages": INTEGER,
                  "has_previous": BOOL, "has_next": BOOL})
DIAGNOSTIC_DEFINITIONS = {
    "GenerateDiagnostic": {
        "type": "object", "additionalProperties": False,
        "description": "Provide exactly one of node_ids or a completed scan_id.",
        "properties": {
            "node_ids": array(ID, minItems=1, maxItems=50, uniqueItems=True), "scan_id": ID,
            "question_count": {**INTEGER, "minimum": 3, "maximum": 5, "default": 5},
            "question_types": array(KIND, minItems=1, maxItems=2, uniqueItems=True, default=KIND["enum"]),
        }, "example": {"node_ids": [1, 2], "question_count": 3},
    },
    "SubmitDiagnostic": {**obj({"question_id": ID, "user_answer": ANSWER}), "additionalProperties": False,
                         "example": {"question_id": 42, "user_answer": "B"}},
    "QuizEnvelope": envelope(obj({
        "quiz_id": QUIZ_ID, "created_at": TIME,
        "questions": array(obj({**QUESTION, "attempt": {**ATTEMPT, "x-nullable": True}})),
    })),
    "AnswerEnvelope": envelope(obj({
        "attempt": ATTEMPT, "follow_up_question": {**obj(QUESTION), "x-nullable": True},
        "node_id": ID, "mastery_score": SCORE, "mastery_status": TEXT, "coverage_percent": SCORE,
    })),
    "QuizHistoryEnvelope": {"allOf": [ref("Envelope"), obj({
        "data": array(obj({"quiz_id": QUIZ_ID, "created_at": TIME, "question_count": ID,
                           "answered_count": INTEGER})), "meta": obj({"pagination": PAGINATION}),
    })]},
}


def operation(summary: str, response: str, *, detail=False, body=None, history=False) -> dict:
    params = [{"name": "subject_id", "in": "path", "required": True, **ID}]
    errors = {401: "JWT required", 403: "FORBIDDEN", 404: "Subject, quiz, node, scan or question not found",
              422: "VALIDATION_ERROR or NO_CONCEPTS", 503: "DATABASE_UNAVAILABLE or SERVICE_UNAVAILABLE"}
    if detail:
        params.append({"name": "quiz_id", "in": "path", "required": True, **QUIZ_ID})
    if body:
        params.append({"name": "body", "in": "body", "required": True, "schema": ref(body)})
        errors.update({400: "Malformed JSON", 415: "Expected application/json", 429: "RATE_LIMITED",
                       409: "Source changed, archived concept, uncommitted scan or conflicting answer",
                       502: "AI_SERVICE_ERROR", 504: "AI_SERVICE_TIMEOUT"})
    if history:
        params.extend([{"name": "page", "in": "query", **ID, "default": 1, "maximum": 2147483647},
                       {"name": "limit", "in": "query", **ID, "default": 20, "maximum": 100}])
    responses = {str(code): {"description": message, "schema": ref("Envelope")} for code, message in errors.items()}
    responses["201" if body else "200"] = {"description": summary, "schema": ref(response)}
    if body == "SubmitDiagnostic":
        responses["200"] = {"description": "Same answer already recorded", "schema": ref(response)}
    return {"tags": ["Diagnostics"], "summary": summary, "security": [{"Bearer": []}],
            "parameters": params, "responses": responses}
