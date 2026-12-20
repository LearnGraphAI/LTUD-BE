"""Subject-scoped diagnostic queries. Services own transaction boundaries."""

from sqlalchemy import Row, Select, and_, func, select
from sqlalchemy.orm import aliased

from app.extensions import db
from app.models.learning import ConceptEdge, ConceptNode, DiagnosticQuestion, DocumentConcept, Quiz, QuizAttempt, Subject


def subject(subject_id: int, lock: bool = False) -> Subject | None:
    stmt = select(Subject).where(Subject.id == subject_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return db.session.scalar(stmt)


def source_nodes(subject_id: int, selection: dict) -> list:
    stmt = select(ConceptNode.id, ConceptNode.canonical_key, ConceptNode.title,
                  ConceptNode.summary, ConceptNode.formula_latex).where(
        ConceptNode.subject_id == subject_id, ConceptNode.is_archived.is_(False))
    if "scan_id" in selection:
        stmt = stmt.join(DocumentConcept, DocumentConcept.node_id == ConceptNode.id).where(
            DocumentConcept.document_id == selection["scan_id"])
    else:
        stmt = stmt.where(ConceptNode.id.in_(selection["node_ids"]))
    return db.session.execute(stmt.order_by(ConceptNode.id).limit(51)).all()


def _questions(subject_id: int, session_id: int | None = None, *, all_attempts: bool = False) -> Select:
    scope = [] if all_attempts else [QuizAttempt.session_id == session_id]
    legacy = []
    if not all_attempts and session_id is None:
        legacy.append(~select(Quiz.id).where(Quiz.id == DiagnosticQuestion.quiz_id).exists())
    return (select(DiagnosticQuestion, ConceptNode, QuizAttempt)
            .join(ConceptNode, DiagnosticQuestion.node_id == ConceptNode.id)
            .outerjoin(QuizAttempt, and_(QuizAttempt.question_id == DiagnosticQuestion.id,
                                         QuizAttempt.node_id == ConceptNode.id, QuizAttempt.score.is_not(None), *scope))
            .where(ConceptNode.subject_id == subject_id, DiagnosticQuestion.quiz_id.is_not(None), *legacy))


def quiz(subject_id: int, quiz_id: str) -> list:
    return db.session.execute(_questions(subject_id).where(DiagnosticQuestion.quiz_id == quiz_id)
                              .order_by(DiagnosticQuestion.id)).all()


def question(subject_id: int, quiz_id: str, question_id: int, session_id: int | None = None) -> Row | None:
    child = aliased(DiagnosticQuestion)
    stmt = (_questions(subject_id, session_id).add_columns(child)
            .outerjoin(child, and_(child.parent_question_id == DiagnosticQuestion.id,
                                   child.quiz_id == quiz_id, child.node_id == ConceptNode.id))
            .where(DiagnosticQuestion.quiz_id == quiz_id, DiagnosticQuestion.id == question_id))
    if session_id is not None:
        stmt = stmt.where(DiagnosticQuestion.parent_question_id.is_(None),
                          DiagnosticQuestion.probe_for_question_id.is_(None)
                          | (DiagnosticQuestion.probe_session_id == session_id))
    return db.session.execute(stmt.execution_options(populate_existing=True)).one_or_none()


def attempt(subject_id: int, attempt_id: int) -> Row | None:
    return db.session.execute(_questions(subject_id, all_attempts=True).where(QuizAttempt.id == attempt_id)
                              .execution_options(populate_existing=True)).one_or_none()


def probes(subject_id: int, quiz_id: str, source_id: int, session_id: int | None = None) -> list:
    stmt = _questions(subject_id, session_id).where(
        DiagnosticQuestion.probe_session_id == session_id, DiagnosticQuestion.quiz_id == quiz_id,
        DiagnosticQuestion.probe_for_question_id == source_id)
    return db.session.execute(stmt.order_by(DiagnosticQuestion.id)).all()


def active_nodes(sid: int) -> dict:
    stmt = select(ConceptNode.id, ConceptNode.title, ConceptNode.canonical_key, ConceptNode.mastery_status,
                  ConceptNode.mastery_score).where(ConceptNode.subject_id == sid, ConceptNode.is_archived.is_(False))
    return {row.id: row for row in db.session.execute(stmt)}


def prerequisites(sid: int) -> list:
    stmt = select(ConceptEdge.source_node_id, ConceptEdge.target_node_id).where(
        ConceptEdge.subject_id == sid, ConceptEdge.relation_type == "PREREQUISITE")
    return db.session.execute(stmt.order_by(ConceptEdge.source_node_id)).all()


def confirmed_causes(sid: int) -> list:
    stmt = (select(QuizAttempt.node_id, QuizAttempt.root_cause_node_id)
            .join(ConceptNode, ConceptNode.id == QuizAttempt.node_id)
            .where(ConceptNode.subject_id == sid, QuizAttempt.root_cause_node_id.is_not(None),
                   QuizAttempt.score < 100).distinct())
    return db.session.execute(stmt).all()


def history(subject_id: int, page: int, limit: int) -> tuple[list, int]:
    grouped = (_questions(subject_id).with_only_columns(
        DiagnosticQuestion.quiz_id, func.min(DiagnosticQuestion.created_at).label("created_at"),
        func.count(DiagnosticQuestion.id).label("question_count"), func.count(QuizAttempt.id).label("answered_count"))
        .group_by(DiagnosticQuestion.quiz_id).subquery())
    total = db.session.scalar(select(func.count()).select_from(grouped))
    stmt = (select(grouped).order_by(grouped.c.created_at.desc(), grouped.c.quiz_id.desc())
            .offset((page - 1) * limit).limit(limit))
    return db.session.execute(stmt).all(), total


def prior_evidence(node_id: int, key: str, exclude: int | None = None) -> list[dict]:
    # Reserve the final slot in the AI contract for the new submission.
    # A retake replaces the previous observation for this question without erasing history.
    rank = func.row_number().over(partition_by=QuizAttempt.question_id,
                                  order_by=(QuizAttempt.timestamp.desc(), QuizAttempt.id.desc()))
    latest = (select(QuizAttempt.question_id, QuizAttempt.score, QuizAttempt.timestamp, QuizAttempt.id,
                     rank.label("position"))
              .join(DiagnosticQuestion, QuizAttempt.question_id == DiagnosticQuestion.id)
              .where(QuizAttempt.node_id == node_id, DiagnosticQuestion.node_id == node_id,
                     QuizAttempt.score.is_not(None), QuizAttempt.question_id != exclude).subquery())
    stmt = (select(latest.c.question_id, latest.c.score).where(latest.c.position == 1)
            .order_by(latest.c.timestamp.desc(), latest.c.id.desc()).limit(999))
    return [{"question_id": row.question_id, "canonical_key": key, "score": row.score}
            for row in db.session.execute(stmt)]


def coverage_counts(subject_id: int) -> tuple[int, int]:
    stmt = select(func.count().filter(ConceptNode.mastery_status == "MASTERED"), func.count()).where(
        ConceptNode.subject_id == subject_id, ConceptNode.is_archived.is_(False))
    return db.session.execute(stmt).one()


def save(rows: list) -> None:
    db.session.add_all(rows)
    db.session.flush()
