"""Read only learning evidence and active concept fields needed for flashcards."""

from sqlalchemy import ScalarResult, and_, func, select

from app.extensions import db
from app.models.flashcard import Flashcard
from app.models.learning import ConceptNode, DiagnosticQuestion, DocumentConcept, QuizAttempt


def sources(sid: int, mode: str, limit: int, ids: list[int] | None, scan_id: int | None) -> list:
    node = ConceptNode
    stmt = select(node.id, node.canonical_key, node.mastery_score, node.mastery_status).where(
        node.subject_id == sid, node.is_archived.is_(False))
    if scan_id is not None:
        # The merged node can include material from other documents.
        link = DocumentConcept
        stmt = stmt.join(link, and_(link.node_id == node.id, link.document_id == scan_id)).add_columns(
            func.coalesce(link.source_title, node.title).label("title"),
            link.source_summary.label("summary"), link.source_formula_latex.label("formula_latex"))
    else:
        stmt = stmt.add_columns(node.title, node.summary, node.formula_latex)
    if ids is not None:
        stmt = stmt.where(node.id.in_(ids))
    if mode == "KNOWLEDGE_GAPS":
        stmt = stmt.where(node.mastery_status.in_(("GAP", "FRAGILE")))
    if mode == "MISTAKES":
        last_error = (select(QuizAttempt.node_id, func.max(QuizAttempt.timestamp).label("latest"))
                      .join(DiagnosticQuestion, and_(DiagnosticQuestion.id == QuizAttempt.question_id,
                                                     DiagnosticQuestion.node_id == QuizAttempt.node_id))
                      .where(QuizAttempt.is_correct.is_(False), QuizAttempt.node_id.in_(
                          select(node.id).where(node.subject_id == sid, node.is_archived.is_(False))))
                      .group_by(QuizAttempt.node_id).subquery())
        stmt = stmt.join(last_error, last_error.c.node_id == node.id).order_by(last_error.c.latest.desc())
    if mode in ("SUBJECT", "DOCUMENT"):
        counts = (select(Flashcard.node_id, func.count().label("total")).where(Flashcard.subject_id == sid)
                  .group_by(Flashcard.node_id).subquery())
        stmt = stmt.outerjoin(counts, counts.c.node_id == node.id).order_by(func.coalesce(counts.c.total, 0))
    return db.session.execute(stmt.order_by(node.mastery_score, node.id).limit(limit)).all()


def mistakes(node_ids: list[int]) -> dict:
    attempt = QuizAttempt
    rank = func.row_number().over(partition_by=attempt.node_id, order_by=(attempt.timestamp.desc(), attempt.id.desc()))
    ranked = (select(attempt.node_id, DiagnosticQuestion.question_text, attempt.ai_feedback, rank.label("position"))
              .join(DiagnosticQuestion, and_(DiagnosticQuestion.id == attempt.question_id,
                                             DiagnosticQuestion.node_id == attempt.node_id))
              .where(attempt.node_id.in_(node_ids), attempt.is_correct.is_(False)).subquery())
    return {row.node_id: row for row in db.session.execute(select(ranked).where(ranked.c.position == 1))}


def fronts(actor: str, sid: int, *, skip: int | None = None, limit: int | None = None,
           node_ids: list[int] | None = None) -> ScalarResult:
    stmt = select(Flashcard.front).where(Flashcard.user_id == actor, Flashcard.subject_id == sid)
    if node_ids is not None:
        stmt = stmt.where(Flashcard.node_id.in_(node_ids))
    if skip is not None:
        stmt = stmt.where(Flashcard.id != skip)
    if limit is not None:
        # Interleave recent prompts so a heavily practised concept cannot hide the other concepts.
        if node_ids and len(node_ids) > 1:
            rank = func.row_number().over(partition_by=Flashcard.node_id, order_by=Flashcard.id.desc())
            stmt = stmt.order_by(rank)
        stmt = stmt.order_by(Flashcard.id.desc()).limit(limit)
    return db.session.scalars(stmt.execution_options(yield_per=200))


def card_subject(card_id: int) -> int | None:
    return db.session.scalar(select(Flashcard.subject_id).where(Flashcard.id == card_id))


def get_card(sid: int, card_id: int, *, lock: bool) -> Flashcard | None:
    stmt = select(Flashcard).where(Flashcard.subject_id == sid, Flashcard.id == card_id)
    if lock:
        stmt = stmt.with_for_update()
    return db.session.scalar(stmt.execution_options(populate_existing=True))


def delete(card: Flashcard) -> None:
    db.session.delete(card)


def saved_cards(sid: int, ids: list[int]) -> dict[int, Flashcard]:
    # Load display titles in one query, including for freshly inserted cards.
    stmt = (select(Flashcard).where(Flashcard.subject_id == sid, Flashcard.id.in_(ids))
            .execution_options(populate_existing=True))
    return {card.id: card for card in db.session.scalars(stmt)}
