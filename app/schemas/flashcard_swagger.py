"""Swagger 2 contract for preview, batch confirmation and card maintenance."""

from app.schemas.flashcard_generation_schema import CARD_LIMIT, CONCEPT_CARD_LIMIT, MODES
from app.schemas.graph_swagger import BOOL, ID, INTEGER, TEXT, array, envelope, obj, ref

FIELDS = {"node_id": ID, "front": {**TEXT, "minLength": 1, "maxLength": 2000},
          "back": {**TEXT, "minLength": 1, "maxLength": 5000},
          "difficulty": {**INTEGER, "minimum": 1, "maximum": 3}}
EXAMPLE = {"subject_id": 7, "cards": [{"node_id": 3, "front": "What is FIFO?",
                                        "back": "First in, first out.", "difficulty": 1}]}
EDIT = {**FIELDS, "node_id": {**ID, "x-nullable": True}, "is_suspended": BOOL}
FLASHCARD_DEFINITIONS = {
    "GenerateCards": {**obj({
        "mode": {**TEXT, "enum": list(MODES)},
        "card_count": {**INTEGER, "minimum": 1, "maximum": CARD_LIMIT, "default": 5,
                       "description": f"CONCEPT requests allow at most {CONCEPT_CARD_LIMIT} cards per selected node."},
        "node_ids": {**array(ID, minItems=1, maxItems=CARD_LIMIT, uniqueItems=True),
                     "description": "CONCEPT only. Select at most card_count active concepts."},
        "scan_id": {**ID, "description": "Required only for DOCUMENT. Use a completed scan."},
        "session_id": {**ID, "description": "Required only for STUDY_SESSION. Use a completed session."},
    }, optional=("card_count", "node_ids", "scan_id", "session_id")), "additionalProperties": False,
        "example": {"mode": "CONCEPT", "node_ids": [3], "card_count": 3}},
    "SelectedCard": {**obj(FIELDS), "additionalProperties": False},
    "ConfirmCards": {**obj({"subject_id": ID, "cards": array(ref("SelectedCard"), minItems=1, maxItems=CARD_LIMIT)}),
                     "additionalProperties": False, "example": EXAMPLE},
    "EditCard": {"type": "object", "properties": EDIT, "minProperties": 1, "additionalProperties": False,
                 "example": {"difficulty": 3, "is_suspended": False}},
    "CardPreviewEnvelope": envelope(ref("ConfirmCards")),
    "CardBatchEnvelope": envelope(obj({"cards": array(ref("Flashcard"), minItems=1, maxItems=CARD_LIMIT)})),
    "CardDeletedEnvelope": envelope(obj({"id": ID})),
}


def operation(action: str) -> dict:
    summary, request, response = {
        "preview": ("Generate editable flashcards without saving", "GenerateCards", "CardPreviewEnvelope"),
        "confirm": ("Save selected cards atomically and start SM-2", "ConfirmCards", "CardBatchEnvelope"),
        "detail": ("Get one owned flashcard including its SM-2 schedule", None, "FlashcardEnvelope"),
        "edit": ("Edit a flashcard without resetting SM-2", "EditCard", "FlashcardEnvelope"),
        "remove": ("Delete one flashcard permanently", None, "CardDeletedEnvelope"),
    }[action]
    params = []
    if action != "confirm":
        name = "subject_id" if action == "preview" else "flashcard_id"
        params.append({"name": name, "in": "path", "required": True, **ID})
    errors = {401: "JWT required", 403: "FORBIDDEN", 404: "Subject, source or flashcard not found",
              422: "VALIDATION_ERROR or NO_CONCEPTS", 503: "Database or service unavailable"}
    if request:
        params.append({"name": "body", "in": "body", "required": True, "schema": ref(request)})
        errors.update({400: "Malformed JSON", 415: "Expected JSON", 409: "Incomplete or changed source, duplicate card"})
    if action == "preview":
        errors.update({429: "RATE_LIMITED with Retry-After", 502: "AI_SERVICE_ERROR", 504: "AI_SERVICE_TIMEOUT"})
    responses = {str(status): {"description": desc, "schema": ref("Envelope")} for status, desc in errors.items()}
    responses["201" if action == "confirm" else "200"] = {"description": summary, "schema": ref(response)}
    return {"tags": ["Flashcards"], "summary": summary, "security": [{"Bearer": []}],
            "parameters": params, "responses": responses}
