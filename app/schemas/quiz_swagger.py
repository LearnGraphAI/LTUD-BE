"""Swagger 2 contract for practice, separate from legacy adaptive diagnostics."""
from app.schemas.diagnostic_swagger import ATTEMPT, KIND, PAGINATION, QUESTION, QUIZ_ID, SCORE
from app.schemas.graph_swagger import BOOL, ID, INTEGER, NULL_TEXT, NULL_TIME, TEXT, TIME, array, envelope, obj, ref
from app.schemas.quiz_schema import SOURCES, STATES

LEVEL = {**INTEGER, "minimum": 1, "maximum": 3, "default": 2}
COUNT = {**INTEGER, "enum": [5, 10], "default": 5}
SOURCE = {**TEXT, "enum": list(SOURCES)}
STATUS = {**TEXT, "enum": list(STATES)}
MARK = {"type": "number", "minimum": 0, "maximum": 10, "x-nullable": True}
REQUEST = {
    **obj({"source_type": SOURCE, "node_ids": array(ID, minItems=1, maxItems=50, uniqueItems=True),
           "scan_id": ID, "difficulty": LEVEL, "question_count": COUNT,
           "question_types": array(KIND, minItems=1, maxItems=2, uniqueItems=True)},
          optional=("node_ids", "scan_id", "difficulty", "question_count", "question_types")),
    "additionalProperties": False, "example": {"source_type": "CONCEPT", "node_ids": [1], "question_count": 5},
    "description": "Only DOCUMENT requires scan_id. Only CONCEPT requires node_ids. Defaults to both types.",
}
INFO = {"quiz_id": QUIZ_ID, "title": TEXT, "source_type": SOURCE, "source_config": REQUEST,
        "difficulty": LEVEL, "question_count": COUNT, "created_at": TIME}
SESSION = obj({"session_id": ID, "number": ID, "status": {**TEXT, "enum": list(STATES[1:])},
               "started_at": TIME, "completed_at": NULL_TIME, "score": MARK})
PAPER = {**INFO, "subject_id": ID, "subject_name": TEXT, "subject_code": NULL_TEXT,
         "mcq_count": INTEGER, "open_count": INTEGER}
POINTS = array({**TEXT, "minLength": 1, "maxLength": 1000}, maxItems=5)
PRACTICE_ATTEMPT = obj({**ATTEMPT["properties"], "strengths": POINTS, "missing_points": POINTS})
SNAPSHOT = obj({"node_id": ID, "title": TEXT, "before": SCORE, "after": SCORE,
                "status_before": TEXT, "status_after": TEXT,
                "evidence_count": {**INTEGER, "minimum": 0, "maximum": 1000, "x-nullable": True},
                "has_sufficient_evidence": {**BOOL, "x-nullable": True}})
ITEM = obj({**QUESTION, "node_title": TEXT, "attempt": {**PRACTICE_ATTEMPT, "x-nullable": True},
            "source_documents": array(obj({"scan_id": ID, "title": TEXT})),
            "correct_answer": TEXT, "explanation": TEXT}, optional=("correct_answer", "explanation"))
ENTRY = obj({**PAPER, "completed_session_count": INTEGER, "status": STATUS, "answered_count": INTEGER, "session_count": INTEGER,
             "latest_session": {**SESSION, "x-nullable": True}, "best_score": MARK,
             "change_from_first": {"type": "number", "x-nullable": True}})


def _list(item: dict) -> dict:
    return {"allOf": [ref("Envelope"), obj({"data": array(item), "meta": obj({"pagination": PAGINATION})})]}


PRACTICE_DEFINITIONS = {
    "PracticeRequest": REQUEST,
    "PracticeName": {**obj({"title": {**TEXT, "minLength": 1, "maxLength": 200}}),
                     "additionalProperties": False, "example": {"title": "FIFO"}},
    "PracticeInfo": envelope(obj(INFO)),
    "PracticeLibrary": _list(ENTRY),
    "PracticeHistory": _list(SESSION),
    "PracticeDetail": envelope(obj({**PAPER, "session": {**SESSION, "x-nullable": True},
                                    "questions": array(ITEM), "mastery": array(SNAPSHOT),
                                    "totals": obj({key: INTEGER for key in
                                                   ("correct", "partial", "incorrect", "unanswered")})})),
    "PracticeAnswer": envelope(obj({"session_id": ID, "attempt": PRACTICE_ATTEMPT, "correct_answer": TEXT,
                                    "explanation": TEXT, "follow_up_question": {**obj(QUESTION), "x-nullable": True},
                                    "node_id": ID, "mastery_status": TEXT, "mastery_score": SCORE,
                                    "coverage_percent": SCORE})),
}


def practice_operation(summary: str, response: str, method: str, *, paper=False, session=False,
                       body=None, global_list=False) -> dict:
    params = [{"name": "subject_id", "in": "query" if global_list else "path", "required": not global_list, **ID}]
    errors = {401: "JWT required", 403: "FORBIDDEN", 404: "Resource not found", 422: "Invalid fields or no concepts",
              503: "Service unavailable"}
    if paper:
        params.append({"name": "quiz_id", "in": "path", "required": True, **QUIZ_ID})
    if session:
        params.append({"name": "session_id", "in": "path", "required": True, **ID})
    if method != "get":
        errors.update({400: "Malformed JSON", 415: "Expected application/json"})
        schema = ref(body) if body else {"type": "object", "additionalProperties": False}
        params.append({"name": "body", "in": "body", "required": bool(body), "schema": schema})
    if method == "post":
        errors[409] = "Quiz empty/completed, source changed, archived, scan pending or answer conflict"
    if body in ("PracticeRequest", "SubmitDiagnostic"):
        errors.update({429: "Rate limited", 502: "AI service error", 504: "AI timeout"})
    if response in ("PracticeLibrary", "PracticeHistory"):
        params.extend([{"name": "page", "in": "query", **ID, "maximum": 2147483647, "default": 1},
                       {"name": "limit", "in": "query", **ID, "maximum": 100, "default": 20}])
    if response == "PracticeLibrary":
        params.append({"name": "status", "in": "query", **STATUS})
    responses = {str(code): {"description": desc, "schema": ref("Envelope")} for code, desc in errors.items()}
    ok = {"description": summary, "schema": ref(response)}
    if body != "PracticeRequest":
        responses["200"] = ok
    if method == "post" and (not session or body):
        responses["201"] = ok
    return {"tags": ["Practice quizzes"], "summary": summary, "security": [{"Bearer": []}],
            "parameters": params, "responses": responses}
