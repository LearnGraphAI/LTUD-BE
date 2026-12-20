from datetime import datetime

from sqlalchemy import inspect, select

from app.extensions import db
from app.models.flashcard import Flashcard
from app.models.user import User
from app.models.learning import (
    ConceptEdge, ConceptNode, DiagnosticQuestion, DocumentConcept, DocumentEdge, DocumentScan,
    PendingStorageDeletion, Quiz, QuizAttempt, StudySession, Subject,
)


class GraphRepository:
    @staticmethod
    def lock_subject(subject_id: int) -> None:
        # Serialize source snapshots across concurrent commits and scan deletions.
        Subject.query.filter_by(id=subject_id).populate_existing().with_for_update().one()

    @staticmethod
    def list_sources(subject_id: int, document_id: int, incoming_ids: set[int] | None = None) -> list[DocumentConcept]:
        query = (
            DocumentConcept.query.join(ConceptNode).join(DocumentScan, DocumentScan.id == DocumentConcept.document_id)
            .filter(ConceptNode.subject_id == subject_id, DocumentScan.subject_id == subject_id)
        )
        if incoming_ids is None:
            query = query.filter(DocumentConcept.document_id == document_id)
        else:
            # Include sibling sources for both added and removed concepts, without
            # reading unrelated documents' note bodies into memory.
            previous = db.select(DocumentConcept.node_id).where(DocumentConcept.document_id == document_id)
            query = query.filter(
                DocumentConcept.node_id.in_(previous) | DocumentConcept.node_id.in_(incoming_ids)
            )
        return query.order_by(DocumentConcept.created_at, DocumentConcept.document_id, DocumentConcept.node_id).all()

    @staticmethod
    def document_ids_by_node(subject_id: int) -> dict[int, list[int]]:
        rows = (
            db.session.query(DocumentConcept.node_id, DocumentConcept.document_id)
            .select_from(DocumentConcept).join(ConceptNode)
            .join(DocumentScan, DocumentScan.id == DocumentConcept.document_id)
            .filter(ConceptNode.subject_id == subject_id, DocumentScan.subject_id == subject_id)
            .order_by(DocumentConcept.created_at, DocumentConcept.document_id)
        )
        result = {}
        for node_id, document_id in rows:
            result.setdefault(node_id, []).append(document_id)
        return result

    @staticmethod
    def delete_source(source: DocumentConcept) -> None:
        db.session.delete(source)

    @staticmethod
    def lock_scan(scan_id: int, subject_id: int) -> DocumentScan | None:
        return (DocumentScan.query.filter_by(id=scan_id, subject_id=subject_id)
                .populate_existing().with_for_update().one_or_none())

    @staticmethod
    def lock_preview_owner(actor_id: str) -> None:
        # A subject lock alone cannot serialize admissions across different subjects.
        db.session.execute(select(User.id).where(User.id == actor_id).with_for_update()).scalar_one()

    @staticmethod
    def count_preview_slots(actor_id: str, now: datetime) -> int:
        return db.session.scalar(
            select(db.func.count(DocumentScan.id))
            .join(Subject, Subject.id == DocumentScan.subject_id)
            .where(Subject.user_id == actor_id, DocumentScan.expires_at > now,
                   DocumentScan.status.in_(("PREVIEW", "PROCESSING")))
        )

    @staticmethod
    def _active_previews(now: datetime):
        return (DocumentScan.query.filter(DocumentScan.status == "PREVIEW", DocumentScan.expires_at > now)
                .order_by(DocumentScan.expires_at.desc(), DocumentScan.id.desc()))

    @staticmethod
    def list_previews(subject_id: int, now: datetime) -> list[DocumentScan]:
        return (GraphRepository._active_previews(now).filter(DocumentScan.subject_id == subject_id)
                .options(db.defer(DocumentScan.preview_data), db.defer(DocumentScan.extracted_markdown),
                         db.defer(DocumentScan.document_summary)).all())

    @staticmethod
    def list_user_previews(actor_id: str, now: datetime):
        return (GraphRepository._active_previews(now)
                .join(Subject, Subject.id == DocumentScan.subject_id)
                .filter(Subject.user_id == actor_id)
                .with_entities(DocumentScan.id, DocumentScan.subject_id, Subject.name.label("subject_name"),
                               DocumentScan.title, DocumentScan.mime_type, DocumentScan.status,
                               DocumentScan.created_at, DocumentScan.expires_at)
                .all())

    @staticmethod
    def completed_scans(subject_id: int) -> list[DocumentScan]:
        return (DocumentScan.query.options(db.load_only(DocumentScan.id, DocumentScan.title, DocumentScan.document_summary))
                .filter_by(subject_id=subject_id, status="COMPLETED")
                .order_by(DocumentScan.id).all())

    @staticmethod
    def scan_storage_keys(subject_id: int) -> list[str]:
        return list(db.session.scalars(select(DocumentScan.storage_key).where(DocumentScan.subject_id == subject_id)))

    @staticmethod
    def list_scans_by_subject(subject_id: int) -> list[DocumentScan]:
        return (DocumentScan.query.filter_by(subject_id=subject_id, status="COMPLETED")
                .options(db.defer(DocumentScan.extracted_markdown), db.defer(DocumentScan.document_summary))
                .order_by(DocumentScan.created_at.desc(), DocumentScan.id.desc()).all())

    @staticmethod
    def list_nodes_by_subject(subject_id: int, *, include_archived: bool = False) -> list[ConceptNode]:
        query = ConceptNode.query.filter_by(subject_id=subject_id)
        if not include_archived:
            query = query.filter(ConceptNode.is_archived.is_(False))
        return query.order_by(ConceptNode.id.asc()).all()

    @staticmethod
    def history_ids(subject_id: int, candidates: set[int]) -> set[int]:
        """Protect quiz references (including causes), study sessions and user flashcards."""
        if not candidates:
            return set()
        attempts = select(QuizAttempt.node_id).where(QuizAttempt.node_id.in_(candidates)).union(
            select(DiagnosticQuestion.node_id).join(Quiz, Quiz.id == DiagnosticQuestion.quiz_id)
            .where(Quiz.subject_id == subject_id, DiagnosticQuestion.node_id.in_(candidates)),
            select(QuizAttempt.root_cause_node_id).where(QuizAttempt.root_cause_node_id.in_(candidates)),
            select(DiagnosticQuestion.node_id).join(QuizAttempt, QuizAttempt.question_id == DiagnosticQuestion.id)
            .where(DiagnosticQuestion.node_id.in_(candidates)),
        )
        protected = set(db.session.scalars(attempts))
        sessions = select(StudySession.target_node_ids_json).where(StudySession.subject_id == subject_id)
        for targets in db.session.scalars(sessions):
            if isinstance(targets, list):
                protected.update(n for n in targets if isinstance(n, int) and n in candidates)
        # Older local installations do not have the optional flashcards table.
        if inspect(db.session.connection()).has_table(Flashcard.__tablename__):
            protected.update(db.session.scalars(select(Flashcard.node_id).where(Flashcard.node_id.in_(candidates))))
        return protected

    @staticmethod
    def list_edge_sources(subject_id: int) -> list[DocumentEdge]:
        return (DocumentEdge.query.join(ConceptEdge).join(DocumentScan, DocumentScan.id == DocumentEdge.document_id)
                .filter(ConceptEdge.subject_id == subject_id, DocumentScan.subject_id == subject_id).all())

    @staticmethod
    def delete_graph_item(item: DocumentEdge | ConceptEdge | ConceptNode) -> None:
        db.session.delete(item)

    @staticmethod
    def list_edges_by_subject(subject_id: int) -> list[ConceptEdge]:
        return (
            ConceptEdge.query.filter(ConceptEdge.subject_id == subject_id)
            .order_by(ConceptEdge.id.asc())
            .all()
        )

    @staticmethod
    def get_scan(scan_id: int) -> DocumentScan | None:
        return db.session.get(DocumentScan, scan_id)

    @staticmethod
    def enqueue_storage_deletion(key: str) -> None:
        db.session.add(PendingStorageDeletion(storage_key=key))

    @staticmethod
    def lock_due_deletions(now: datetime, keys: list[str] | None = None) -> list[PendingStorageDeletion]:
        job = PendingStorageDeletion
        query = job.query.filter(job.next_attempt_at <= now)
        if keys is not None:
            query = query.filter(job.storage_key.in_(keys))
        return (query.order_by(job.next_attempt_at, job.storage_key)
                .limit(100).with_for_update(skip_locked=True).all())

    @staticmethod
    def delete_storage_job(job: PendingStorageDeletion) -> None:
        db.session.delete(job)

    @staticmethod
    def delete_scan(scan: DocumentScan) -> None:
        db.session.delete(scan)

    @staticmethod
    def list_stale_unfinished_scans(now: datetime, cutoff: datetime) -> list[DocumentScan]:
        return (
            DocumentScan.query.options(db.load_only(DocumentScan.id, DocumentScan.storage_key)).filter(
                DocumentScan.status.in_(("PENDING", "PROCESSING", "FAILED", "PREVIEW")),
                (DocumentScan.expires_at <= now) |
                (DocumentScan.expires_at.is_(None) & (DocumentScan.created_at <= cutoff)),
                ~db.session.query(DocumentConcept).filter(DocumentConcept.document_id == DocumentScan.id).exists(),
                ~db.session.query(DocumentEdge).filter(DocumentEdge.document_id == DocumentScan.id).exists(),
            )
            .order_by(DocumentScan.id.asc()).limit(100).with_for_update(skip_locked=True)
            .all()
        )

    @staticmethod
    def add(obj) -> None:
        db.session.add(obj)

    @staticmethod
    def flush() -> None:
        db.session.flush()
