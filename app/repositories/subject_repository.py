from sqlalchemy import case, func, or_, select

from app.extensions import db
from app.models.learning import ConceptNode, DocumentScan, StudySession, Subject


class SubjectRepository:
    @staticmethod
    def list_study_sessions(subject_id: int, offset: int, limit: int, completed: bool):
        filters = (StudySession.subject_id == subject_id, StudySession.is_completed.is_(completed))
        order = StudySession.completed_at if completed else StudySession.created_at
        total = db.session.scalar(select(func.count(StudySession.id)).where(*filters))
        sessions = db.session.scalars(
            select(StudySession).where(*filters)
            .order_by(order.desc(), StudySession.id.desc())
            .offset(offset).limit(limit)
        ).all()
        return sessions, int(total)

    @staticmethod
    def get(subject_id: int) -> Subject | None:
        return db.session.get(Subject, subject_id)

    @staticmethod
    def _counts_subqueries():
        doc_counts = (
            select(
                DocumentScan.subject_id.label("subject_id"),
                func.count(DocumentScan.id).label("document_count"),
            )
            .where(DocumentScan.status == "COMPLETED")
            .group_by(DocumentScan.subject_id)
            .subquery()
        )
        gap_counts = (
            select(
                ConceptNode.subject_id.label("subject_id"),
                func.sum(case((ConceptNode.mastery_status == "GAP", 1), else_=0)).label("gap_count"),
            )
            .where(ConceptNode.is_archived.is_(False))
            .group_by(ConceptNode.subject_id)
            .subquery()
        )
        return doc_counts, gap_counts

    @staticmethod
    def get_with_stats(subject_id: int) -> tuple[Subject, int, int] | None:
        doc_counts, gap_counts = SubjectRepository._counts_subqueries()
        stmt = (
            select(
                Subject,
                func.coalesce(doc_counts.c.document_count, 0),
                func.coalesce(gap_counts.c.gap_count, 0),
            )
            .outerjoin(doc_counts, doc_counts.c.subject_id == Subject.id)
            .outerjoin(gap_counts, gap_counts.c.subject_id == Subject.id)
            .where(Subject.id == subject_id)
        )
        row = db.session.execute(stmt).first()
        if row is None:
            return None
        return row[0], int(row[1]), int(row[2])

    @staticmethod
    def list_with_stats(
        user_id: str,
        offset: int,
        limit: int,
        search: str | None = None,
        sort: str = "updated_at_desc",
    ) -> tuple[list[tuple[Subject, int, int]], int]:
        doc_counts, gap_counts = SubjectRepository._counts_subqueries()
        filters = [Subject.user_id == user_id]
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            filters.append(or_(Subject.name.ilike(pattern, escape="\\"), Subject.code.ilike(pattern, escape="\\")))

        total = int(
            db.session.execute(select(func.count(Subject.id)).where(*filters)).scalar_one()
        )

        order_map = {
            "updated_at_desc": (Subject.updated_at.desc(), Subject.id.desc()),
            "updated_at_asc": (Subject.updated_at.asc(), Subject.id.asc()),
            "name_asc": (func.lower(Subject.name).asc(), Subject.id.asc()),
            "name_desc": (func.lower(Subject.name).desc(), Subject.id.desc()),
            "coverage_desc": (Subject.coverage_percent.desc(), Subject.updated_at.desc(), Subject.id.desc()),
        }
        order_clauses = order_map.get(sort, order_map["updated_at_desc"])

        stmt = (
            select(
                Subject,
                func.coalesce(doc_counts.c.document_count, 0),
                func.coalesce(gap_counts.c.gap_count, 0),
            )
            .outerjoin(doc_counts, doc_counts.c.subject_id == Subject.id)
            .outerjoin(gap_counts, gap_counts.c.subject_id == Subject.id)
            .where(*filters)
            .order_by(*order_clauses)
            .offset(offset)
            .limit(limit)
        )
        rows = db.session.execute(stmt).all()
        return [(row[0], int(row[1]), int(row[2])) for row in rows], total

    @staticmethod
    def dashboard_summary(user_id: str) -> dict:
        total_subjects = int(
            db.session.execute(select(func.count(Subject.id)).where(Subject.user_id == user_id)).scalar_one()
        )
        avg_coverage = db.session.execute(
            select(func.avg(Subject.coverage_percent)).where(Subject.user_id == user_id)
        ).scalar_one()
        total_documents = int(
            db.session.execute(
                select(func.count(DocumentScan.id))
                .join(Subject, DocumentScan.subject_id == Subject.id)
                .where(Subject.user_id == user_id, DocumentScan.status == "COMPLETED")
            ).scalar_one()
        )
        total_gaps = int(
            db.session.execute(
                select(func.count(ConceptNode.id))
                .join(Subject, ConceptNode.subject_id == Subject.id)
                .where(Subject.user_id == user_id, ConceptNode.mastery_status == "GAP", ConceptNode.is_archived.is_(False))
            ).scalar_one()
        )
        return {
            "total_subjects": total_subjects,
            "total_documents": total_documents,
            "total_gaps": total_gaps,
            "average_coverage_percent": round(float(avg_coverage), 1) if avg_coverage is not None else 0.0,
        }

    @staticmethod
    def add(subject: Subject) -> None:
        db.session.add(subject)

    @staticmethod
    def delete(subject: Subject) -> None:
        db.session.delete(subject)

    @staticmethod
    def commit() -> None:
        db.session.commit()

    @staticmethod
    def rollback() -> None:
        db.session.rollback()
