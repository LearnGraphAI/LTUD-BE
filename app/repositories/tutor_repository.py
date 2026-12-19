"""Store complete turns and read subject-local learning context."""

from sqlalchemy import func, select

from app.extensions import db
from app.models.learning import ConceptNode, DiagnosticQuestion, DocumentScan, QuizAttempt, Subject
from app.models.tutor import TutorConversation, TutorMessage


def conversation_subject(cid: int) -> int | None:
    return db.session.scalar(select(TutorConversation.subject_id).where(TutorConversation.id == cid))


def conversation(sid: int, cid: int, lock: bool) -> TutorConversation | None:
    stmt = select(TutorConversation).where(TutorConversation.id == cid, TutorConversation.subject_id == sid)
    if lock:
        stmt = stmt.with_for_update()
    return db.session.scalar(stmt.execution_options(populate_existing=True))


def _page(stmt, page: int, limit: int) -> tuple[list, int]:
    total = db.session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.session.scalars(stmt.offset((page - 1) * limit).limit(limit)).all()
    return rows, total


def conversations(actor: str, page: int, limit: int, subject_id: int | None = None) -> tuple[list, int]:
    stmt = select(TutorConversation).join(Subject).where(Subject.user_id == actor)
    if subject_id is not None:
        stmt = stmt.where(Subject.id == subject_id)
    return _page(stmt.order_by(TutorConversation.updated_at.desc(), TutorConversation.id.desc()), page, limit)


def messages(cid: int, page: int, limit: int) -> tuple[list, int]:
    stmt = select(TutorMessage).where(TutorMessage.conversation_id == cid).order_by(TutorMessage.id)
    return _page(stmt, page, limit)


def history(cid: int) -> list:
    stmt = (select(TutorMessage.id, TutorMessage.role, TutorMessage.content)
            .where(TutorMessage.conversation_id == cid).order_by(TutorMessage.id.desc()).limit(8))
    return list(reversed(db.session.execute(stmt).all()))


def document(sid: int, scan_id: int):
    return db.session.execute(select(DocumentScan.title, DocumentScan.status, DocumentScan.extracted_markdown,
                                     DocumentScan.document_summary)
                              .where(DocumentScan.id == scan_id, DocumentScan.subject_id == sid)).one_or_none()


def mistake(sid: int, attempt_id: int):
    # Project only practice signals. Never retrieve answer keys or the submitted answer.
    stmt = (select(QuizAttempt.node_id, QuizAttempt.is_correct, QuizAttempt.ai_feedback,
                   QuizAttempt.mistake_analysis, QuizAttempt.root_cause_node_id, DiagnosticQuestion.question_text,
                   DiagnosticQuestion.options_json)
            .join(ConceptNode, ConceptNode.id == QuizAttempt.node_id)
            .join(DiagnosticQuestion, DiagnosticQuestion.id == QuizAttempt.question_id)
            .where(QuizAttempt.id == attempt_id, ConceptNode.subject_id == sid, ConceptNode.is_archived.is_(False),
                   DiagnosticQuestion.node_id == ConceptNode.id))
    return db.session.execute(stmt).one_or_none()


def save(*rows) -> None:
    db.session.add_all(rows)
    db.session.flush()


def delete(row: TutorConversation) -> None:
    db.session.delete(row)
