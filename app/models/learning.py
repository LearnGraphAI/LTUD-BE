from sqlalchemy.dialects.postgresql import JSONB

from app.extensions import db
from app.models.time_types import TIMESTAMP
from app.utils.datetime_utils import utc_now

BIGINT_ID = db.BigInteger().with_variant(db.Integer, "sqlite")
JSON_VARIANT = JSONB().with_variant(db.JSON(), "sqlite")
SUMMARY_JSON = JSONB(none_as_null=True).with_variant(db.JSON(none_as_null=True), "sqlite")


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
    subject_summary = db.Column(SUMMARY_JSON, nullable=True)
    summary_updated_at = db.Column(TIMESTAMP, nullable=True)
    summary_dirty = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    created_at = db.Column(TIMESTAMP, nullable=False)
    updated_at = db.Column(TIMESTAMP, nullable=False, onupdate=utc_now)

    def invalidate_summary(self) -> None:
        self.summary_dirty = True
        self.subject_summary = None
        self.summary_updated_at = None


class DocumentScan(db.Model):
    __tablename__ = "document_scans"
    __table_args__ = (
        db.CheckConstraint("status IN ('PENDING', 'PROCESSING', 'PREVIEW', 'COMPLETED', 'FAILED')", name="document_scans_status_check"),
        db.Index("idx_scans_expiry", "expires_at"),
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
    preview_data = db.Column(SUMMARY_JSON, nullable=True)
    expires_at = db.Column(TIMESTAMP, nullable=True)
    confirmed_at = db.Column(TIMESTAMP, nullable=True)
    document_summary = db.Column(SUMMARY_JSON, nullable=True)
    status = db.Column(db.Text, nullable=False, default="PENDING", server_default="PENDING")
    created_at = db.Column(TIMESTAMP, nullable=False)


class PendingStorageDeletion(db.Model):
    __tablename__ = "pending_storage_deletions"
    __table_args__ = (db.Index("idx_storage_deletions_due", "next_attempt_at"),)

    storage_key = db.Column(db.Text, primary_key=True)
    created_at = db.Column(TIMESTAMP, nullable=False, default=utc_now)
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    next_attempt_at = db.Column(TIMESTAMP, nullable=False, default=utc_now)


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
    is_archived = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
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


class DocumentConcept(db.Model):
    __tablename__ = "document_concepts"
    __table_args__ = (db.Index("idx_document_concepts_node", "node_id"),)

    document_id = db.Column(BIGINT_ID, db.ForeignKey("document_scans.id", ondelete="CASCADE"), primary_key=True)
    node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="CASCADE"), primary_key=True)
    source_summary = db.Column(db.Text, nullable=False)
    source_title = db.Column(db.Text, nullable=True)
    source_formula_latex = db.Column(db.Text, nullable=True)
    created_at = db.Column(TIMESTAMP, nullable=False, default=utc_now)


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
    legacy_weight = db.Column(db.Float, nullable=True)


class DocumentEdge(db.Model):
    __tablename__ = "document_edges"
    __table_args__ = (
        db.Index("idx_document_edges_edge", "edge_id"),
        db.CheckConstraint("source_weight BETWEEN 0 AND 1", name="document_edges_source_weight_check"),
    )

    document_id = db.Column(BIGINT_ID, db.ForeignKey("document_scans.id", ondelete="CASCADE"), primary_key=True)
    edge_id = db.Column(BIGINT_ID, db.ForeignKey("concept_edges.id", ondelete="CASCADE"), primary_key=True)
    source_weight = db.Column(db.Float, nullable=False)
    created_at = db.Column(TIMESTAMP, nullable=False, default=utc_now)


class Quiz(db.Model):
    __tablename__ = "quizzes"
    __table_args__ = (
        db.Index("idx_quizzes_subject_created", "subject_id", "created_at"),
        db.CheckConstraint("source_type IN ('SUBJECT','DOCUMENT','CONCEPT','KNOWLEDGE_GAPS')"),
        db.CheckConstraint("question_count IN (5,10)"),
        db.CheckConstraint("difficulty BETWEEN 1 AND 3"),
    )

    id = db.Column(db.Text, primary_key=True)
    subject_id = db.Column(BIGINT_ID, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False)
    title = db.Column(db.Text, nullable=False)
    source_type = db.Column(db.Text, nullable=False)
    source_config = db.Column(JSON_VARIANT, nullable=False)
    question_count = db.Column(db.Integer, nullable=False)
    difficulty = db.Column(db.Integer, nullable=False)
    created_at = db.Column(TIMESTAMP, nullable=False)
    deleted_at = db.Column(TIMESTAMP)


class QuizSession(db.Model):
    __tablename__ = "quiz_sessions"
    __table_args__ = (
        db.UniqueConstraint("quiz_id", "number", name="uq_quiz_session_number"),
        db.CheckConstraint("number > 0"),
        db.CheckConstraint("points BETWEEN 0 AND 1000"),
        db.CheckConstraint("(completed_at IS NULL) = (points IS NULL)"),
        db.Index("uq_quiz_open", "quiz_id", unique=True,
                 postgresql_where=db.text("completed_at IS NULL"), sqlite_where=db.text("completed_at IS NULL")),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    quiz_id = db.Column(db.Text, db.ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False)
    number = db.Column(db.Integer, nullable=False)
    started_at = db.Column(TIMESTAMP, nullable=False)
    completed_at = db.Column(TIMESTAMP)
    points = db.Column(db.Integer)
    mastery_snapshot = db.Column(JSON_VARIANT, nullable=False)


class DiagnosticQuestion(db.Model):
    __tablename__ = "diagnostic_questions"
    __table_args__ = (
        db.CheckConstraint("question_type IN ('MCQ', 'SOCRATIC_OPEN')", name="diagnostic_questions_type_check"),
        db.CheckConstraint("difficulty BETWEEN 1 AND 3", name="diagnostic_questions_difficulty_check"),
        db.Index("idx_questions_node", "node_id"),
        db.Index("idx_questions_quiz", "quiz_id"),
        db.Index("uq_question_probe_node", "probe_for_question_id", "node_id", unique=True,
                 postgresql_where=db.text("probe_session_id IS NULL"), sqlite_where=db.text("probe_session_id IS NULL")),
        db.UniqueConstraint("probe_session_id", "probe_for_question_id", "node_id", name="uq_session_probe"),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="CASCADE"), nullable=False)
    quiz_id = db.Column(db.Text)
    created_at = db.Column(TIMESTAMP)
    parent_question_id = db.Column(BIGINT_ID, db.ForeignKey("diagnostic_questions.id", ondelete="SET NULL"), unique=True)
    probe_for_question_id = db.Column(BIGINT_ID, db.ForeignKey("diagnostic_questions.id", ondelete="SET NULL"))
    probe_session_id = db.Column(BIGINT_ID, db.ForeignKey("quiz_sessions.id", ondelete="CASCADE"))
    probe_reason = db.Column(db.Text)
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
        db.CheckConstraint("score BETWEEN 0 AND 100 AND is_correct = (score = 100)", name="ck_attempt_score"),
        db.Index("uq_scored_question", "question_id", unique=True,
                 postgresql_where=db.text("score IS NOT NULL AND session_id IS NULL"),
                 sqlite_where=db.text("score IS NOT NULL AND session_id IS NULL")),
        db.UniqueConstraint("session_id", "question_id", name="uq_session_answer"),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="CASCADE"), nullable=False)
    question_id = db.Column(BIGINT_ID, db.ForeignKey("diagnostic_questions.id", ondelete="CASCADE"), nullable=False)
    session_id = db.Column(BIGINT_ID, db.ForeignKey("quiz_sessions.id", ondelete="CASCADE"))
    user_answer = db.Column(db.Text, nullable=False)
    score = db.Column(db.Integer)
    is_correct = db.Column(db.Boolean, nullable=False)
    ai_feedback = db.Column(db.Text, nullable=True)
    feedback_details = db.Column(SUMMARY_JSON, nullable=True)
    root_cause_node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="SET NULL"), nullable=True)
    mistake_analysis = db.Column(db.Text)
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
