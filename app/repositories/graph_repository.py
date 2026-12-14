from datetime import datetime

from app.extensions import db
from app.models.learning import ConceptEdge, ConceptNode, DocumentScan


class GraphRepository:
    @staticmethod
    def list_scans_by_subject(subject_id: int) -> list[DocumentScan]:
        return (
            DocumentScan.query.filter(DocumentScan.subject_id == subject_id)
            .order_by(DocumentScan.created_at.desc(), DocumentScan.id.desc())
            .all()
        )

    @staticmethod
    def list_nodes_by_subject(subject_id: int) -> list[ConceptNode]:
        return (
            ConceptNode.query.filter(ConceptNode.subject_id == subject_id)
            .order_by(ConceptNode.id.asc())
            .all()
        )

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
    def delete_scan(scan: DocumentScan) -> None:
        db.session.delete(scan)

    @staticmethod
    def list_stale_unfinished_scans(cutoff: datetime) -> list[DocumentScan]:
        return (
            DocumentScan.query.filter(
                DocumentScan.status.in_(("PENDING", "PROCESSING", "FAILED")),
                DocumentScan.created_at < cutoff,
            )
            .order_by(DocumentScan.id.asc())
            .all()
        )

    @staticmethod
    def add(obj) -> None:
        db.session.add(obj)

    @staticmethod
    def flush() -> None:
        db.session.flush()
