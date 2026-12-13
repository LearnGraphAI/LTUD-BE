from sqlalchemy.dialects.postgresql import JSONB

from app.extensions import db
from app.models.time_types import TIMESTAMP
from app.utils.datetime_utils import utc_now

BIGINT_ID = db.BigInteger().with_variant(db.Integer, "sqlite")
JSON_VARIANT = JSONB().with_variant(db.JSON(), "sqlite")


class Subject(db.Model):
    __tablename__ = "subjects"
    __table_args__ = (
        db.CheckConstraint("coverage_percent BETWEEN 0 AND 100", name="subjects_coverage_percent_check"),
        db.Index("idx_subjects_user", "user_id"),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Text, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = db.Column(db.Text, nullable=False)
    code = db.Column(db.Text, nullable=True)
    description = db.Column(db.Text, nullable=True)
    color_hex = db.Column(db.Text, nullable=False, default="#4F46E5", server_default="#4F46E5")
    coverage_percent = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    created_at = db.Column(TIMESTAMP, nullable=False)
    updated_at = db.Column(TIMESTAMP, nullable=False, onupdate=utc_now)


class DocumentScan(db.Model):
    __tablename__ = "document_scans"
    __table_args__ = (
        db.CheckConstraint("status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')", name="document_scans_status_check"),
        db.Index("idx_scans_subject", "subject_id"),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    subject_id = db.Column(BIGINT_ID, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False)
    title = db.Column(db.Text, nullable=False)
    storage_key = db.Column(db.Text, nullable=False)
    mime_type = db.Column(db.Text, nullable=False, default="image/jpeg", server_default="image/jpeg")
    file_size_bytes = db.Column(db.BigInteger, nullable=True)
    original_filename = db.Column(db.Text, nullable=True)
    extracted_markdown = db.Column(db.Text, nullable=True)
    status = db.Column(db.Text, nullable=False, default="PENDING", server_default="PENDING")
    created_at = db.Column(TIMESTAMP, nullable=False)


class ConceptNode(db.Model):
    __tablename__ = "concept_nodes"
    __table_args__ = (
        db.UniqueConstraint("subject_id", "canonical_key", name="uq_concept_nodes_subject_canonical_key"),
        db.CheckConstraint("mastery_status IN ('UNEXPLORED', 'GAP', 'FRAGILE', 'MASTERED')", name="concept_nodes_mastery_status_check"),
        db.CheckConstraint("mastery_score BETWEEN 0 AND 100", name="concept_nodes_mastery_score_check"),
        db.Index("idx_nodes_subject_status", "subject_id", "mastery_status"),
        db.Index("idx_nodes_next_review", "next_review_at"),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    subject_id = db.Column(BIGINT_ID, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False)
    document_id = db.Column(BIGINT_ID, db.ForeignKey("document_scans.id", ondelete="SET NULL"), nullable=True)
    canonical_key = db.Column(db.Text, nullable=False)
    title = db.Column(db.Text, nullable=False)
    summary = db.Column(db.Text, nullable=False)
    formula_latex = db.Column(db.Text, nullable=True)
    mastery_status = db.Column(db.Text, nullable=False, default="UNEXPLORED", server_default="UNEXPLORED")
    mastery_score = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    pos_x = db.Column(db.Float, nullable=False, default=0.0, server_default="0.0")
    pos_y = db.Column(db.Float, nullable=False, default=0.0, server_default="0.0")
    pos_z = db.Column(db.Float, nullable=False, default=0.5, server_default="0.5")
    last_reviewed_at = db.Column(TIMESTAMP, nullable=True)
    next_review_at = db.Column(TIMESTAMP, nullable=True)
    created_at = db.Column(TIMESTAMP, nullable=False)


class ConceptEdge(db.Model):
    __tablename__ = "concept_edges"
    __table_args__ = (
        db.CheckConstraint("relation_type IN ('PREREQUISITE', 'PART_OF', 'RELATED')", name="concept_edges_relation_type_check"),
        db.CheckConstraint("source_node_id != target_node_id", name="concept_edges_no_self_loop_check"),
        db.UniqueConstraint("source_node_id", "target_node_id", "relation_type", name="uq_concept_edges_triplet"),
        db.Index("idx_edges_subject", "subject_id"),
        db.Index("idx_edges_target", "target_node_id"),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    subject_id = db.Column(BIGINT_ID, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False)
    source_node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="CASCADE"), nullable=False)
    target_node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="CASCADE"), nullable=False)
    relation_type = db.Column(db.Text, nullable=False, default="PREREQUISITE", server_default="PREREQUISITE")
    weight = db.Column(db.Float, nullable=False, default=1.0, server_default="1.0")
class DiagnosticQuestion(db.Model):
    __tablename__ = "diagnostic_questions"
    __table_args__ = (
        db.CheckConstraint("question_type IN ('MCQ', 'SOCRATIC_OPEN')", name="diagnostic_questions_type_check"),
        db.CheckConstraint("difficulty BETWEEN 1 AND 3", name="diagnostic_questions_difficulty_check"),
        db.Index("idx_questions_node", "node_id"),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="CASCADE"), nullable=False)
    question_text = db.Column(db.Text, nullable=False)
    question_type = db.Column(db.Text, nullable=False, default="MCQ", server_default="MCQ")
    options_json = db.Column(JSON_VARIANT, nullable=True)
    correct_answer = db.Column(db.Text, nullable=False)
    explanation = db.Column(db.Text, nullable=False)
    difficulty = db.Column(db.Integer, nullable=False, default=1, server_default="1")


class QuizAttempt(db.Model):
    __tablename__ = "quiz_attempts"
    __table_args__ = (
        db.Index("idx_attempts_node_time", "node_id", db.desc("timestamp")),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="CASCADE"), nullable=False)
    question_id = db.Column(BIGINT_ID, db.ForeignKey("diagnostic_questions.id", ondelete="CASCADE"), nullable=False)
    user_answer = db.Column(db.Text, nullable=False)
    is_correct = db.Column(db.Boolean, nullable=False)
    ai_feedback = db.Column(db.Text, nullable=True)
    root_cause_node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="SET NULL"), nullable=True)
    timestamp = db.Column(TIMESTAMP, nullable=False)


class StudySession(db.Model):
    __tablename__ = "study_sessions"

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    subject_id = db.Column(BIGINT_ID, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False)
    target_node_ids_json = db.Column(JSON_VARIANT, nullable=False)
    duration_minutes = db.Column(db.Integer, nullable=False, default=15, server_default="15")
    lesson_content_json = db.Column(JSON_VARIANT, nullable=False)
    is_completed = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text("false"))
    created_at = db.Column(TIMESTAMP, nullable=False)
    completed_at = db.Column(TIMESTAMP, nullable=True)
