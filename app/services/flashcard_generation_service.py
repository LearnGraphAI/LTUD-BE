"""Build private study context and keep editable previews separate from SM-2 writes."""

from collections import Counter

from marshmallow import ValidationError

from app.extensions import db
from app.models.flashcard import Flashcard
from app.models.learning import Subject
from app.repositories import diagnostic_repository as diagnostics, flashcard_source_repository as repo
from app.repositories import study_repository
from app.repositories.graph_repository import GraphRepository
from app.schemas.diagnostic_schema import normalized
from app.schemas.flashcard_generation_schema import AUTO_CARD_LIMIT, GeneratedCards
from app.schemas.flashcard_schema import serialize_flashcard
from app.services.ai_service import AiService, AiServiceError
from app.services.auth_service import limit_diagnostics
from app.services.diagnostic_service import _owned, _rollback_on_error
from app.services.flashcard_service import FlashcardService
from app.services.graph_errors import GraphServiceError
from app.services.learning_graph import LearningGraph
from app.services.study_service import lesson_text
from app.utils.datetime_utils import utc_now


def _lessons(sid: int, session_id: int) -> dict[int, str]:
    session = study_repository.get(sid, session_id)
    if session is None:
        raise GraphServiceError("Study session was not found", "STUDY_SESSION_NOT_FOUND")
    if not session.is_completed:
        raise GraphServiceError("Complete the session first", "STUDY_INCOMPLETE")
    content = session.lesson_content_json
    if not isinstance(content, dict) or content.get("version") not in (1, 2) or not content.get("steps"):
        raise GraphServiceError("Unsupported study session", "UNSUPPORTED_STUDY_SESSION")
    # Never copy private drills, answer keys or submitted choices.
    return {s["node_id"]: lesson_text(s) for s in content["steps"]}


def _snapshot(subject: Subject, values: dict) -> tuple[dict, dict]:
    sid, mode = subject.id, values["mode"]
    count = len(values["node_ids"]) if mode == "AUTO_GRAPH" else values["card_count"]
    ids, lessons = values.get("node_ids"), {}
    if mode == "DOCUMENT":
        scan = GraphRepository.get_scan(values["scan_id"])
        if not scan or scan.subject_id != sid:
            raise GraphServiceError("Scan was not found", "SCAN_NOT_FOUND")
        if scan.status != "COMPLETED":
            raise GraphServiceError("Commit the scan first", "SCAN_NOT_COMPLETED")
    elif mode == "STUDY_SESSION":
        lessons = _lessons(sid, values["session_id"])
        ids = list(lessons)[:count]
    elif mode == "ROOT_CAUSE":
        path = LearningGraph(sid).path(diagnostics.confirmed_causes(sid))
        ids = [step["node_id"] for step in path if step["is_root_cause"]][:count]

    rows = repo.sources(sid, mode, count, ids, values.get("scan_id"))
    if ids is not None:
        by_id = {row.id: row for row in rows}
        if set(ids) != by_id.keys():
            raise GraphServiceError("Active concept was not found", "NODE_NOT_FOUND")
        rows = [by_id[key] for key in ids]
    if not rows:
        raise GraphServiceError("No active concepts match this source", "NO_CONCEPTS",
                                {"mode": ["No eligible concepts for this mode."]})

    errors = {} if mode == "DOCUMENT" else repo.mistakes([row.id for row in rows])
    nodes = []
    for row in rows:
        item = {"canonical_key": row.canonical_key, "title": row.title, "summary": row.summary[:4000],
                "formula_latex": (row.formula_latex or "").strip()[:1000] or None,
                "mastery_status": row.mastery_status, "mastery_score": row.mastery_score}
        if row.id in lessons:
            item["lesson"] = lessons[row.id]
        if row.id in errors:
            error = errors[row.id]
            item["mistake_question"] = error.question_text[:1000]
            item["feedback"] = (error.ai_feedback or "").strip()[:1000] or None
        nodes.append(item)
    payload = {"subject_name": subject.name, "mode": mode, "nodes": nodes}
    if mode != "AUTO_GRAPH":
        payload["card_count"] = count
    return payload, {row.canonical_key: row.id for row in rows}


def _duplicates(actor: str, sid: int, fronts: list[str], skip: int | None = None) -> bool:
    candidates = {normalized(front) for front in fronts}
    if len(candidates) != len(fronts):
        return True
    existing = repo.fronts(actor, sid, skip=skip)
    try:
        return any(normalized(front) in candidates for front in existing)
    finally:
        existing.close()


def _valid_counts(payload: dict, ids: dict[str, int], cards: list[dict]) -> bool:
    counts = Counter(card["canonical_key"] for card in cards)
    if payload["mode"] == "AUTO_GRAPH":
        return counts.keys() == ids.keys() and all(1 <= size <= AUTO_CARD_LIMIT for size in counts.values())
    base, extra = divmod(payload["card_count"], len(ids))
    return counts == {key: base + (i < extra) for i, key in enumerate(ids)}


@_rollback_on_error
def preview(actor: str, sid: int, values: dict, config: dict) -> dict:
    automatic = values["mode"] == "AUTO_GRAPH"
    payload, ids = _snapshot(_owned(actor, sid), values)
    exclusions = list(repo.fronts(actor, sid, limit=50, node_ids=list(ids.values())))
    limit_diagnostics(actor, "auto_flashcards" if automatic else "flashcards", config["DIAGNOSTIC_QUIZZES_PER_HOUR"])
    result = AiService.generate_flashcards(config, {**payload, "exclude_fronts": exclusions})
    try:
        cards = GeneratedCards().load(result)["cards"]
    except ValidationError as exc:
        raise AiServiceError("Invalid flashcard output") from exc
    if (not _valid_counts(payload, ids, cards)
            or any(normalized(c["front"]) == normalized(c["back"]) for c in cards)):
        raise AiServiceError("Invalid flashcard count, content or sources")
    if _snapshot(_owned(actor, sid, lock=automatic), values) != (payload, ids):
        raise GraphServiceError("Study sources changed. Generate again.", "FLASHCARD_SOURCE_CHANGED")
    if _duplicates(actor, sid, [c["front"] for c in cards]):
        raise AiServiceError("Repeated flashcard")
    for card in cards:
        card["node_id"] = ids[card.pop("canonical_key")]
    return {"subject_id": sid, "cards": cards}


def _validate_nodes(sid: int, ids: set[int]) -> None:
    if ids and len(diagnostics.source_nodes(sid, {"node_ids": list(ids)})) != len(ids):
        raise GraphServiceError("Active concept was not found", "NODE_NOT_FOUND")


def _check_fronts(actor: str, sid: int, fronts: list[str], skip: int | None = None) -> None:
    if _duplicates(actor, sid, fronts, skip):
        raise GraphServiceError("A flashcard with this front already exists", "DUPLICATE_FLASHCARD")


@_rollback_on_error
def confirm(actor: str, values: dict) -> dict:
    sid, cards = values["subject_id"], values["cards"]
    _owned(actor, sid, lock=True)
    _validate_nodes(sid, {c["node_id"] for c in cards})
    _check_fronts(actor, sid, [c["front"] for c in cards])
    now = utc_now()
    rows = [FlashcardService.new_card(actor, sid, card, now) for card in cards]
    for row in rows:
        row.source_type = "BATCH"
    diagnostics.save(rows)
    saved = repo.saved_cards(sid, [row.id for row in rows])
    response = {"cards": [serialize_flashcard(saved[row.id]) for row in rows]}
    db.session.commit()
    return response


def _owned_card(actor: str, card_id: int, *, lock: bool) -> Flashcard:
    sid = repo.card_subject(card_id)
    if sid is None:
        raise GraphServiceError("Flashcard was not found", "FLASHCARD_NOT_FOUND")
    _owned(actor, sid, lock=lock)
    card = repo.get_card(sid, card_id, lock=lock)
    if not card:
        raise GraphServiceError("Flashcard was not found", "FLASHCARD_NOT_FOUND")
    if card.user_id != actor:
        raise GraphServiceError("Forbidden", "FORBIDDEN")
    return card


def detail(actor: str, card_id: int) -> dict:
    return serialize_flashcard(_owned_card(actor, card_id, lock=False))


@_rollback_on_error
def edit(actor: str, card_id: int, values: dict) -> dict:
    card = _owned_card(actor, card_id, lock=True)
    if values.get("node_id") is not None:
        _validate_nodes(card.subject_id, {values["node_id"]})
    if "node_id" in values and values["node_id"] != card.node_id:
        # Relinking must not reserve a different concept's slot in the original job.
        card.generation_job_id = None
        card.generation_slot = 1
    if "front" in values and normalized(values["front"]) != normalized(card.front):
        _check_fronts(actor, card.subject_id, [values["front"]], card_id)
    for key in ("front", "back", "difficulty", "node_id", "is_suspended"):
        if key in values:
            setattr(card, key, values[key])
    card.updated_at = utc_now()
    db.session.flush()
    response = serialize_flashcard(repo.saved_cards(card.subject_id, [card.id])[card.id])
    db.session.commit()
    return response


@_rollback_on_error
def remove(actor: str, card_id: int) -> dict:
    repo.delete(_owned_card(actor, card_id, lock=True))
    db.session.commit()
    return {"id": card_id}
