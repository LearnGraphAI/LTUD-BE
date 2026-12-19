"""Subject-owned tutor threads. Commit both messages only against the same history and evidence."""

from marshmallow import ValidationError

from app.extensions import db
from app.models.learning import Subject
from app.models.tutor import TutorConversation, TutorMessage
from app.repositories import tutor_repository as repo
from app.schemas.tutor_schema import TutorReply, conversation_data, message_data
from app.services.ai_service import AiService, AiServiceError
from app.services.auth_service import limit_diagnostics
from app.services.diagnostic_service import _owned, _rollback_on_error
from app.services.graph_errors import GraphServiceError
from app.services.tutor_context import Evidence, retrieve
from app.utils.datetime_utils import utc_now


def _thread(actor: str, cid: int, lock: bool = False) -> tuple[Subject, TutorConversation]:
    sid = repo.conversation_subject(cid)
    if sid is not None:
        subject = _owned(actor, sid, lock)
        row = repo.conversation(sid, cid, lock)
        if row:
            return subject, row
    raise GraphServiceError("Conversation was not found", "CONVERSATION_NOT_FOUND")


@_rollback_on_error
def create(actor: str, values: dict) -> dict:
    subject = _owned(actor, values["subject_id"], lock=True)
    scope = {key: values[key] for key in ("node_id", "attempt_id", "session_id", "scan_id") if key in values}
    retrieve(subject, values["mode"], scope, "")
    now = utc_now()
    row = TutorConversation(subject_id=subject.id, title=values.get("title", subject.name).strip(),
                            mode=values["mode"], scope=scope, created_at=now, updated_at=now)
    repo.save(row)
    data = conversation_data(row)
    db.session.commit()
    return data


def _pagination(total: int, page: int, limit: int) -> dict:
    pages = (total + limit - 1) // limit
    return {"pagination": {"page": page, "limit": limit, "total_items": total, "total_pages": pages,
                           "has_next": page < pages, "has_previous": page > 1}}


def conversations(actor: str, values: dict) -> tuple[list, dict]:
    if "subject_id" in values:
        _owned(actor, values["subject_id"])
    rows, total = repo.conversations(actor, **values)
    return [conversation_data(row) for row in rows], _pagination(total, values["page"], values["limit"])


def messages(actor: str, cid: int, values: dict) -> tuple[list, dict]:
    _thread(actor, cid)
    rows, total = repo.messages(cid, **values)
    return [message_data(row) for row in rows], _pagination(total, **values)


@_rollback_on_error
def rename(actor: str, cid: int, title: str) -> dict:
    _, row = _thread(actor, cid, lock=True)
    row.title, row.updated_at = title.strip(), utc_now()
    data = conversation_data(row)
    db.session.commit()
    return data


@_rollback_on_error
def remove(actor: str, cid: int) -> dict:
    _, row = _thread(actor, cid, lock=True)
    repo.delete(row)
    db.session.commit()
    return {"id": cid}


def _snapshot(actor: str, cid: int, content: str, lock: bool = False) -> tuple[TutorConversation, dict, Evidence, int]:
    subject, row = _thread(actor, cid, lock)
    recent = repo.history(cid)
    history = [{"role": h.role, "content": h.content} for h in recent]
    query = content
    if len(recent) >= 2 and len(content.split()) < 5:
        query += " " + recent[-2].content
    evidence = retrieve(subject, row.mode, row.scope, query)
    payload = {"subject_name": subject.name, "mode": row.mode, "message": content, "history": history,
               "sources": evidence.sources}
    if row.mode in ("KNOWLEDGE_GAP", "MISTAKE_REVIEW", "STUDY_SESSION"):
        payload.update(learning_path=evidence.learning_path, confirmed_causes=evidence.confirmed_causes)
    if row.mode == "PRACTICE" and row.practice_state:
        payload["practice_state"] = row.practice_state
    return row, payload, evidence, recent[-1].id if recent else 0


def _reply(data: dict, mode: str, evidence: Evidence) -> tuple[dict, list]:
    try:
        reply = TutorReply().load(data)
        refs = [evidence.references[key] for key in reply["source_ids"]]
    except (ValidationError, KeyError) as exc:
        raise AiServiceError("Invalid tutor reply") from exc
    reply["content"] = reply["content"].strip()
    if ("practice_action" in reply) != (mode == "PRACTICE" and not reply["insufficient_context"]):
        raise AiServiceError("Invalid practice assessment")
    if not reply["insufficient_context"]:
        focus = {"DOCUMENT_QA": "DOCUMENT", "MISTAKE_REVIEW": "MISTAKE", "STUDY_SESSION": "LESSON"}.get(mode)
        if focus and not any(ref["kind"] == focus for ref in refs):
            raise AiServiceError("Missing tutor citation")
        if mode == "KNOWLEDGE_GAP" and not any(
                s["source_id"] in reply["source_ids"] and s.get("mastery_status") in ("GAP", "FRAGILE")
                for s in evidence.sources):
            raise AiServiceError("Missing gap citation")
        if mode == "SOCRATIC" and (reply["content"].count("?") != 1 or not reply["content"].endswith("?")):
            raise AiServiceError("Invalid guiding question")
    return reply, refs


@_rollback_on_error
def send(actor: str, cid: int, content: str, config: dict) -> dict:
    content = content.strip()
    _, payload, evidence, last = _snapshot(actor, cid, content)
    # Quota consumption commits the read transaction before the external call.
    limit_diagnostics(actor, "tutor", config["TUTOR_MESSAGES_PER_HOUR"])
    output = AiService.tutor_chat(config, payload)
    reply, refs = _reply(output, payload["mode"], evidence)
    row, current, sources, latest = _snapshot(actor, cid, content, lock=True)
    if last != latest or current != payload or sources != evidence:
        raise GraphServiceError("Conversation or learning context changed. Refresh before retrying.",
                                "TUTOR_CONTEXT_CHANGED")

    action = reply.get("practice_action")
    if action == "NEW":
        row.practice_state = {"exercise": reply["content"], "assessment": None}
    elif action:
        if not row.practice_state:
            raise AiServiceError("No active exercise to assess")
        if action != "HINT":
            row.practice_state = {**row.practice_state, "assessment": action}
    now = utc_now()
    user = TutorMessage(conversation_id=cid, role="USER", content=content, sources=[],
                        insufficient_context=False, created_at=now)
    assistant = TutorMessage(conversation_id=cid, role="ASSISTANT", content=reply["content"], sources=refs,
                             insufficient_context=reply["insufficient_context"], created_at=now)
    row.updated_at = now
    repo.save(user, assistant)
    response = {"user_message": message_data(user), "assistant_message": message_data(assistant)}
    db.session.commit()
    return response
