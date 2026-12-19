"""Bounded context queries and access to existing study-session snapshots."""

from sqlalchemy import func, select

from app.extensions import db
from app.models.learning import ConceptNode, DocumentConcept, DocumentScan, QuizAttempt, StudySession


def subject_id(session_id: int) -> int | None:
    return db.session.scalar(select(StudySession.subject_id).where(StudySession.id == session_id))


def get(sid: int, session_id: int) -> StudySession | None:
    stmt = select(StudySession).where(StudySession.subject_id == sid, StudySession.id == session_id)
    return db.session.scalar(stmt.execution_options(populate_existing=True))


def recent_errors(sid: int, node_ids: list[int]) -> dict:
    rank = func.row_number().over(partition_by=QuizAttempt.node_id,
                                  order_by=(QuizAttempt.timestamp.desc(), QuizAttempt.id.desc()))
    ranked = (select(QuizAttempt.node_id, QuizAttempt.ai_feedback, QuizAttempt.mistake_analysis,
                     rank.label("position"))
              .join(ConceptNode, ConceptNode.id == QuizAttempt.node_id)
              .where(ConceptNode.subject_id == sid, QuizAttempt.node_id.in_(node_ids), QuizAttempt.score < 100)
              .subquery())
    rows = db.session.execute(select(ranked).where(ranked.c.position == 1))
    return {row.node_id: row for row in rows}


def document_context(sid: int, node_ids: list[int]) -> dict:
    primary = select(ConceptNode.id.label("node_id"), ConceptNode.document_id).where(
        ConceptNode.subject_id == sid, ConceptNode.id.in_(node_ids))
    linked = select(DocumentConcept.node_id, DocumentConcept.document_id).where(DocumentConcept.node_id.in_(node_ids))
    sources = primary.union(linked).subquery()
    rank = func.row_number().over(partition_by=sources.c.node_id, order_by=DocumentScan.id.desc())
    ranked = (select(sources.c.node_id, DocumentScan.document_summary, rank.label("position"))
              .join(DocumentScan, DocumentScan.id == sources.c.document_id)
              .where(DocumentScan.subject_id == sid, DocumentScan.status == "COMPLETED",
                     DocumentScan.document_summary.is_not(None)).subquery())
    rows = db.session.execute(select(ranked).where(ranked.c.position == 1))
    return {row.node_id: row.document_summary for row in rows if isinstance(row.document_summary, dict)}
