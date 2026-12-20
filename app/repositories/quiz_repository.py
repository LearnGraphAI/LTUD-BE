"""Queries for fixed practice papers and their independent runs."""

from sqlalchemy import and_, func, select

from app.extensions import db
from app.models.learning import (
    ConceptNode, DiagnosticQuestion, DocumentConcept, DocumentScan, Quiz, QuizAttempt, QuizSession, Subject,
)


def get(sid: int, quiz_id: str) -> Quiz | None:
    return db.session.scalar(select(Quiz).where(Quiz.id == quiz_id, Quiz.subject_id == sid,
                                                Quiz.deleted_at.is_(None)).execution_options(populate_existing=True))


def session(quiz_id: str, session_id: int | None = None) -> QuizSession | None:
    stmt = select(QuizSession).where(QuizSession.quiz_id == quiz_id)
    if session_id is not None:
        stmt = stmt.where(QuizSession.id == session_id)
    return db.session.scalar(stmt.order_by(QuizSession.number.desc()).limit(1).execution_options(populate_existing=True))


def sessions(quiz_id: str, page: int, limit: int) -> tuple[list, int]:
    stmt = select(QuizSession).where(QuizSession.quiz_id == quiz_id)
    total = db.session.scalar(select(func.count()).select_from(stmt.subquery()))
    return db.session.scalars(stmt.order_by(QuizSession.number.desc()).offset((page-1)*limit).limit(limit)).all(), total


def questions(quiz: Quiz, session_id: int | None = None) -> list:
    q, a = DiagnosticQuestion, QuizAttempt
    stmt = (select(q, ConceptNode, a).join(ConceptNode, ConceptNode.id == q.node_id)
            .outerjoin(a, and_(a.question_id == q.id, a.session_id == session_id, a.node_id == q.node_id))
            .where(q.quiz_id == quiz.id, ConceptNode.subject_id == quiz.subject_id,
                   q.parent_question_id.is_(None), q.probe_for_question_id.is_(None))
            .order_by(q.id))
    return db.session.execute(stmt).all()


def library(actor: str, sid: int | None, page: int, limit: int, status: str | None = None) -> tuple[list, int]:
    s, a, q = QuizSession, QuizAttempt, DiagnosticQuestion
    owned = (select(Quiz.id).join(Subject, Subject.id == Quiz.subject_id)
             .where(Subject.user_id == actor, Quiz.deleted_at.is_(None)))
    if sid is not None:
        owned = owned.where(Quiz.subject_id == sid)
    stats = (select(s.quiz_id, func.max(s.number).label("latest"), func.max(s.points).label("best"),
                    func.max(s.points).filter(s.number == 1).label("first"),
                    func.count(s.completed_at).label("completed"),
                    func.count().filter(s.completed_at.is_(None)).label("active"))
             .where(s.quiz_id.in_(owned)).group_by(s.quiz_id).subquery())
    visible = (select(Quiz.id, stats.c.latest, stats.c.best, stats.c.first, stats.c.completed)
               .outerjoin(stats, stats.c.quiz_id == Quiz.id).where(Quiz.id.in_(owned)))
    if status == "NOT_STARTED":
        visible = visible.where(stats.c.latest.is_(None))
    elif status == "IN_PROGRESS":
        visible = visible.where(stats.c.active > 0)
    elif status == "COMPLETED":
        visible = visible.where(stats.c.active == 0)
    total = db.session.scalar(select(func.count()).select_from(visible.subquery()))
    order = (Quiz.created_at.desc(), Quiz.id.desc())
    batch = visible.order_by(*order).offset((page - 1) * limit).limit(limit).cte("papers")
    counts = (select(q.quiz_id, func.count().filter(q.question_type == "MCQ").label("mcq"),
                     func.count().filter(q.question_type == "SOCRATIC_OPEN").label("opened"))
              .join(batch, q.quiz_id == batch.c.id)
              .where(q.parent_question_id.is_(None), q.probe_for_question_id.is_(None))
              .group_by(q.quiz_id).subquery())
    answered = (select(func.count(a.id)).join(q, q.id == a.question_id)
                .where(a.session_id == s.id, q.probe_for_question_id.is_(None),
                       q.parent_question_id.is_(None)).correlate(s).scalar_subquery())
    stmt = (select(Quiz, s, Subject.name, Subject.code, batch.c.best, batch.c.first, batch.c.completed,
                   counts.c.mcq, counts.c.opened, answered.label("answered"))
            .join(batch, batch.c.id == Quiz.id).join(Subject, Subject.id == Quiz.subject_id)
            .outerjoin(counts, counts.c.quiz_id == Quiz.id)
            .outerjoin(s, and_(s.quiz_id == Quiz.id, s.number == batch.c.latest))
            .order_by(*order))
    return db.session.execute(stmt).all(), total


def related_documents(quiz: Quiz, node_ids: set[int]) -> dict[int, list[dict]]:
    """Current document links, scoped to the chosen scan for document quizzes."""
    d, scan = DocumentConcept, DocumentScan
    stmt = (select(d.node_id, scan.id, scan.title).join(scan, scan.id == d.document_id)
            .where(d.node_id.in_(node_ids), scan.subject_id == quiz.subject_id, scan.status == "COMPLETED"))
    if quiz.source_type == "DOCUMENT":
        stmt = stmt.where(scan.id == quiz.source_config["scan_id"])
    grouped = {}
    for node_id, scan_id, title in db.session.execute(stmt.order_by(d.node_id, scan.id)):
        grouped.setdefault(node_id, []).append({"scan_id": scan_id, "title": title})
    return grouped


def evidence_counts(node_ids: set[int]) -> dict[int, int]:
    """Match the distinct-question window used for mastery, including prior sessions."""
    a, q = QuizAttempt, DiagnosticQuestion
    stmt = (select(a.node_id, func.count(a.question_id.distinct()))
            .join(q, and_(q.id == a.question_id, q.node_id == a.node_id))
            .where(a.node_id.in_(node_ids), a.score.is_not(None)).group_by(a.node_id))
    return {node_id: min(count, 1000) for node_id, count in db.session.execute(stmt)}


def sources(sid: int, *, scan_id: int | None = None, node_ids: list[int] | None = None) -> list:
    n, d = ConceptNode, DocumentConcept
    if scan_id is not None:
        stmt = (select(n.id, n.canonical_key, func.coalesce(d.source_title, n.title).label("title"),
                       d.source_summary.label("summary"), d.source_formula_latex.label("formula_latex"))
                .join(d, d.node_id == n.id).where(d.document_id == scan_id))
    else:
        stmt = select(n.id, n.canonical_key, n.title, n.summary, n.formula_latex)
    if node_ids is not None:
        stmt = stmt.where(n.id.in_(node_ids))
    return db.session.execute(stmt.where(n.subject_id == sid, n.is_archived.is_(False)).order_by(n.id)).all()
