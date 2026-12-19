from sqlalchemy import case, func, or_, select
from datetime import datetime
from app.utils.datetime_utils import iso_utc

from app.extensions import db
from app.models.learning import (
    ConceptNode,
    DocumentScan,
    QuizAttempt,
    StudySession,
    Subject,
)


class AnalyticsRepository:
    @staticmethod
    def get_subject(subject_id: int) -> Subject | None:
        return db.session.get(Subject, subject_id)

    @staticmethod
    def study_time_summary(user_id: str, subject_id: int | None = None) -> tuple[int, int]:
        filters = [Subject.user_id == user_id, StudySession.is_completed.is_(True)]
        if subject_id is not None:
            filters.append(Subject.id == subject_id)
        stmt = (
            select(
                func.coalesce(func.sum(StudySession.duration_minutes), 0),
                func.count(StudySession.id),
            )
            .join(Subject, StudySession.subject_id == Subject.id)
            .where(*filters)
        )
        row = db.session.execute(stmt).one()
        return int(row[0]), int(row[1])

    @staticmethod
    def activity_timestamps(user_id: str, subject_id: int | None = None) -> list[datetime]:
        session_filters = [Subject.user_id == user_id, StudySession.is_completed.is_(True)]
        attempt_filters = [Subject.user_id == user_id]
        node_filters = [Subject.user_id == user_id, ConceptNode.last_reviewed_at.isnot(None)]
        if subject_id is not None:
            session_filters.append(Subject.id == subject_id)
            attempt_filters.append(Subject.id == subject_id)
            node_filters.append(Subject.id == subject_id)

        session_ts = db.session.execute(
            select(func.coalesce(StudySession.completed_at, StudySession.created_at))
            .join(Subject, StudySession.subject_id == Subject.id)
            .where(*session_filters)
        ).scalars().all()

        attempt_ts = db.session.execute(
            select(QuizAttempt.timestamp)
            .join(ConceptNode, QuizAttempt.node_id == ConceptNode.id)
            .join(Subject, ConceptNode.subject_id == Subject.id)
            .where(*attempt_filters)
        ).scalars().all()

        review_ts = db.session.execute(
            select(ConceptNode.last_reviewed_at)
            .join(Subject, ConceptNode.subject_id == Subject.id)
            .where(*node_filters)
        ).scalars().all()

        return [ts for ts in (*session_ts, *attempt_ts, *review_ts) if ts is not None]

    @staticmethod
    def concept_nodes_for_user(user_id: str, subject_id: int | None = None) -> list[ConceptNode]:
        filters = [Subject.user_id == user_id, ConceptNode.is_archived.is_(False)]
        if subject_id is not None:
            filters.append(Subject.id == subject_id)
        return list(
            db.session.execute(
                select(ConceptNode)
                .join(Subject, ConceptNode.subject_id == Subject.id)
                .where(*filters)
            )
            .scalars()
            .all()
        )

    @staticmethod
    def weak_concepts(user_id: str, subject_id: int | None = None, limit: int = 10) -> list[dict]:
        attempt_stats = (
            select(
                QuizAttempt.node_id.label("node_id"),
                func.count(QuizAttempt.id).label("total_attempts"),
                func.sum(case((QuizAttempt.is_correct.is_(False), 1), else_=0)).label("incorrect_attempts"),
            )
            .group_by(QuizAttempt.node_id)
            .subquery()
        )

        filters = [
            Subject.user_id == user_id,
            ConceptNode.is_archived.is_(False),
            or_(
                func.coalesce(attempt_stats.c.incorrect_attempts, 0) > 0,
                ConceptNode.mastery_status.in_(("GAP", "FRAGILE")),
            ),
        ]
        if subject_id is not None:
            filters.append(Subject.id == subject_id)

        incorrect_col = func.coalesce(attempt_stats.c.incorrect_attempts, 0)
        total_col = func.coalesce(attempt_stats.c.total_attempts, 0)

        rows = db.session.execute(
            select(
                ConceptNode.id,
                Subject.id,
                Subject.name,
                ConceptNode.title,
                ConceptNode.mastery_status,
                ConceptNode.mastery_score,
                incorrect_col.label("incorrect_attempts"),
                total_col.label("total_attempts"),
            )
            .join(Subject, ConceptNode.subject_id == Subject.id)
            .outerjoin(attempt_stats, attempt_stats.c.node_id == ConceptNode.id)
            .where(*filters)
            .order_by(incorrect_col.desc(), ConceptNode.mastery_score.asc(), ConceptNode.id.asc())
            .limit(limit)
        ).all()

        results = []
        for row in rows:
            total_attempts = int(row[7])
            incorrect_attempts = int(row[6])
            accuracy = round(((total_attempts - incorrect_attempts) / total_attempts) * 100, 1) if total_attempts > 0 else None
            results.append({
                "node_id": row[0],
                "subject_id": row[1],
                "subject_name": row[2],
                "title": row[3],
                "mastery_status": row[4],
                "mastery_score": int(row[5]),
                "incorrect_attempts": incorrect_attempts,
                "total_attempts": total_attempts,
                "accuracy_percent": accuracy,
            })
        return results

    @staticmethod
    def search_subjects(user_id: str, pattern: str, limit: int) -> list[dict]:
        rows = db.session.execute(
            select(Subject)
            .where(
                Subject.user_id == user_id,
                or_(
                    Subject.name.ilike(pattern, escape="\\"),
                    Subject.code.ilike(pattern, escape="\\"),
                    Subject.description.ilike(pattern, escape="\\"),
                ),
            )
            .order_by(Subject.updated_at.desc(), Subject.id.desc())
            .limit(limit)
        ).scalars().all()
        return [
            {
                "id": row.id,
                "name": row.name,
                "code": row.code,
                "description": row.description,
                "color_hex": row.color_hex,
                "coverage_percent": row.coverage_percent,
            }
            for row in rows
        ]

    @staticmethod
    def search_documents(user_id: str, pattern: str, limit: int) -> list[dict]:
        rows = db.session.execute(
            select(DocumentScan, Subject.name)
            .join(Subject, DocumentScan.subject_id == Subject.id)
            .where(
                Subject.user_id == user_id,
                DocumentScan.status == "COMPLETED",
                or_(
                    DocumentScan.title.ilike(pattern, escape="\\"),
                    DocumentScan.extracted_markdown.ilike(pattern, escape="\\"),
                ),
            )
            .order_by(DocumentScan.created_at.desc(), DocumentScan.id.desc())
            .limit(limit)
        ).all()
        return [
            {
                "id": doc.id,
                "subject_id": doc.subject_id,
                "subject_name": subject_name,
                "title": doc.title,
                "status": doc.status,
                "created_at": iso_utc(doc.created_at),
            }
            for doc, subject_name in rows
        ]

    @staticmethod
    def search_concepts(user_id: str, pattern: str, limit: int) -> list[dict]:
        rows = db.session.execute(
            select(ConceptNode, Subject.name)
            .join(Subject, ConceptNode.subject_id == Subject.id)
            .where(
                Subject.user_id == user_id,
                ConceptNode.is_archived.is_(False),
                or_(
                    ConceptNode.title.ilike(pattern, escape="\\"),
                    ConceptNode.summary.ilike(pattern, escape="\\"),
                    ConceptNode.canonical_key.ilike(pattern, escape="\\"),
                ),
            )
            .order_by(ConceptNode.mastery_score.asc(), ConceptNode.id.desc())
            .limit(limit)
        ).all()
        return [
            {
                "id": node.id,
                "subject_id": node.subject_id,
                "subject_name": subject_name,
                "title": node.title,
                "summary": node.summary,
                "mastery_status": node.mastery_status,
                "mastery_score": node.mastery_score,
            }
            for node, subject_name in rows
        ]
