"""Swagger models for SM-2, graph generation and reminder settings."""
from app.schemas.diagnostic_swagger import PAGINATION
from app.schemas.graph_swagger import BOOL, ID, INTEGER, NUMBER, TEXT, TIME, array, envelope, obj, ref
from app.schemas.review_schema import HOURS

REMINDER = {**obj({"enabled": BOOL, "time": {**TEXT, "enum": list(HOURS)}, "timezone": TEXT}),
            "additionalProperties": False,
            "example": {"enabled": True, "time": "20:00", "timezone": "Asia/Ho_Chi_Minh"}}
EVENT = obj({"id": ID, "flashcard_id": ID, "quality": {**INTEGER, "minimum": 0, "maximum": 5},
             "previous_interval_days": INTEGER, "new_interval_days": INTEGER, "ease_factor": NUMBER,
             "repetitions": INTEGER, "reviewed_at": TIME, "next_review_at": TIME})
OVERVIEW = obj({"due_count": INTEGER, "due_cards": array(ref("Flashcard"), maxItems=5),
                "later_today": INTEGER, "reviewed_today": INTEGER, "reminder": ref("ReviewReminder"),
                "upcoming": array(obj({"date": {**TEXT, "format": "date"}, "count": INTEGER}))})
JOB = obj({"job_id": {**ID, "x-nullable": True}, "status": {**TEXT, "enum": [
    "IDLE", "PENDING", "PROCESSING", "COMPLETED", "PARTIALLY_COMPLETED", "FAILED"]},
    "total_nodes": INTEGER, "processed_nodes": INTEGER, "failed_nodes": INTEGER,
    "generated_cards": {**INTEGER, "minimum": 0, "description": "Historical count of 1–5 cards per successful node."}})
REVIEW_DEFINITIONS = {
    "ReviewReminder": REMINDER, "ReviewReminderEnvelope": envelope(ref("ReviewReminder")),
    "ReviewOverviewEnvelope": envelope(OVERVIEW), "GenerationStatusEnvelope": envelope(JOB),
    "ReviewEvent": EVENT, "ReviewHistoryEnvelope": {"allOf": [ref("Envelope"), obj({
        "data": array(ref("ReviewEvent")), "meta": obj({"pagination": PAGINATION})})]},
}


def operation(kind: str) -> dict:
    title, result = {
        "status": ("Read active or latest graph generation job", "GenerationStatusEnvelope"),
        "overview": ("Due now, later today and the next seven local dates", "ReviewOverviewEnvelope"),
        "history": ("Review events, newest first", "ReviewHistoryEnvelope"),
        "get": ("Read local reminder settings", "ReviewReminderEnvelope"),
        "put": ("Replace local reminder settings", "ReviewReminderEnvelope"),
    }[kind]
    params = []
    errors = {401: "Missing or invalid JWT", 422: "VALIDATION_ERROR", 503: "DATABASE_UNAVAILABLE"}
    if kind in ("status", "overview", "history"):
        params.append({"name": "subject_id", "in": "path" if kind == "status" else "query",
                       "required": kind == "status", **ID})
        errors.update({403: "FORBIDDEN", 404: "SUBJECT_NOT_FOUND"})
    if kind == "status":
        params.append({"name": "job_id", "in": "query", **ID, "required": False,
                       "description": "Use flashcard_generation.job_id to track one graph commit."})
        errors[404] = "SUBJECT_NOT_FOUND or FLASHCARD_JOB_NOT_FOUND"
    if kind == "history":
        params.extend([{"name": "page", "in": "query", **ID, "maximum": 1000000, "default": 1},
                       {"name": "limit", "in": "query", **ID, "maximum": 100, "default": 20}])
    if kind == "put":
        params.append({"name": "body", "in": "body", "required": True, "schema": ref("ReviewReminder")})
        errors.update({400: "Malformed JSON", 415: "Expected JSON"})
    responses = {str(k): {"description": v, "schema": ref("Envelope")} for k, v in errors.items()}
    responses["200"] = {"description": title, "schema": ref(result)}
    return {"tags": ["Flashcards" if kind == "status" else "Reviews"], "summary": title,
            "security": [{"Bearer": []}], "parameters": params, "responses": responses}
