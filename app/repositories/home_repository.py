"""Read-only data needed by the authenticated home screen."""

from sqlalchemy import inspect, select

from app.extensions import db
from app.models.flashcard import Flashcard
from app.models.learning import ConceptEdge, ConceptNode, Subject
from app.models.user import User
from app.repositories.flashcard_repository import FlashcardRepository


class HomeRepository:
    @staticmethod
    def user(user_id: str):
        return db.session.get(User, user_id)

    @staticmethod
    def subjects(user_id: str):
        return db.session.scalars(select(Subject).where(Subject.user_id == user_id).order_by(Subject.id)).all()

    @staticmethod
    def nodes(user_id: str):
        return db.session.scalars(
            select(ConceptNode).join(Subject, ConceptNode.subject_id == Subject.id)
            .where(Subject.user_id == user_id, ConceptNode.is_archived.is_(False))
            .order_by(ConceptNode.id)
        ).all()

    @staticmethod
    def prerequisites(subject_id: int):
        return db.session.execute(
            select(ConceptEdge.source_node_id, ConceptEdge.target_node_id)
            .where(ConceptEdge.subject_id == subject_id, ConceptEdge.relation_type == "PREREQUISITE")
        ).all()

    @staticmethod
    def due_cards(user_id: str, now):
        inspector = inspect(db.engine)
        tables = set(inspector.get_table_names())
        if "flashcard_reviews" not in tables:
            return []
        card_columns = {column["name"] for column in inspector.get_columns("flashcards")}
        if not {"source_type", "generation_job_id", "generation_slot"} <= card_columns:
            return []
        # Select legacy columns explicitly because local databases may predate card provenance.
        return db.session.execute(
            select(Flashcard.id, Flashcard.subject_id, Flashcard.node_id)
            .where(*FlashcardRepository.eligible(user_id, None), Flashcard.next_review_at <= now)
            .order_by(Flashcard.next_review_at, Flashcard.id)
        ).all()
