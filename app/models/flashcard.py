from sqlalchemy.orm import column_property

from app.extensions import db
from app.models.learning import BIGINT_ID, JSON_VARIANT, ConceptNode, Subject
from app.models.time_types import TIMESTAMP
from app.utils.datetime_utils import utc_now


class Flashcard(db.Model):
    __tablename__ = "flashcards"
    __table_args__ = (
        db.CheckConstraint("source_type IN ('LEGACY','MANUAL','BATCH','AUTO_GRAPH')", name="flashcards_source_type_check"),
        db.Index("uq_card_job_node_slot", "generation_job_id", "node_id", "generation_slot", unique=True),
        db.CheckConstraint("generation_slot BETWEEN 1 AND 5", name="ck_card_generation_slot"),
        db.CheckConstraint("difficulty BETWEEN 1 AND 3", name="flashcards_difficulty_check"),
        db.CheckConstraint("repetitions >= 0", name="flashcards_repetitions_check"),
        db.CheckConstraint("interval_days >= 0", name="flashcards_interval_days_check"),
        db.CheckConstraint("ease_factor >= 1.3", name="flashcards_ease_factor_check"),
        db.CheckConstraint("lapses >= 0", name="flashcards_lapses_check"),
        db.Index("idx_flashcards_user_due", "user_id", "is_suspended", "next_review_at"),
        db.Index("idx_flashcards_subject", "subject_id", db.desc("created_at")),
    )

    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Text, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    subject_id = db.Column(BIGINT_ID, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False)
    node_id = db.Column(BIGINT_ID, db.ForeignKey("concept_nodes.id", ondelete="SET NULL"), nullable=True)
    front = db.Column(db.Text, nullable=False)
    back = db.Column(db.Text, nullable=False)
    difficulty = db.Column(db.Integer, nullable=False, default=2, server_default="2")
    is_suspended = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text("false"))
    repetitions = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    interval_days = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    ease_factor = db.Column(db.Float, nullable=False, default=2.5, server_default="2.5")
    lapses = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    last_reviewed_at = db.Column(TIMESTAMP, nullable=True)
    next_review_at = db.Column(TIMESTAMP, nullable=False)
    created_at = db.Column(TIMESTAMP, nullable=False)
    updated_at = db.Column(TIMESTAMP, nullable=False, onupdate=utc_now)

    source_type = db.Column(db.Text, nullable=False, server_default="LEGACY")
    generation_job_id = db.Column(BIGINT_ID, db.ForeignKey("flashcard_generation_jobs.id", ondelete="SET NULL"))
    generation_slot = db.Column(db.SmallInteger, nullable=False, server_default=db.text("1"))
    subject_name = column_property(db.select(Subject.name).where(Subject.id == subject_id, Subject.user_id == user_id)
                                   .correlate_except(Subject).scalar_subquery())
    node_title = column_property(db.select(ConceptNode.title).where(ConceptNode.id == node_id,
                                 ConceptNode.subject_id == subject_id).correlate_except(ConceptNode).scalar_subquery())


class FlashcardGenerationJob(db.Model):
    __tablename__ = "flashcard_generation_jobs"
    __table_args__ = (
        db.CheckConstraint("status IN ('PENDING','PROCESSING','COMPLETED','PARTIALLY_COMPLETED','FAILED')",
                           name="flashcard_generation_jobs_status_check"),
        db.CheckConstraint("failed_nodes BETWEEN 0 AND processed_nodes AND attempts >= 0 AND "
                           "generated_cards BETWEEN processed_nodes - failed_nodes AND 5 * (processed_nodes - failed_nodes)",
                           name="ck_flashcard_job_progress"),
        db.Index("idx_card_job_ready", "status", "available_at", "id"),
        db.Index("idx_card_job_subject", "subject_id", db.desc("id")),
    )
    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    subject_id = db.Column(BIGINT_ID, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False)
    node_ids = db.Column(JSON_VARIANT, nullable=False)
    status = db.Column(db.Text, nullable=False)
    processed_nodes = db.Column(db.Integer, nullable=False, server_default="0")
    failed_nodes = db.Column(db.Integer, nullable=False, server_default="0")
    generated_cards = db.Column(db.Integer, nullable=False, server_default="0")
    attempts = db.Column(db.Integer, nullable=False, server_default="0")
    lease_token = db.Column(db.Text)
    available_at = db.Column(TIMESTAMP, nullable=False)
    created_at = db.Column(TIMESTAMP, nullable=False)
    updated_at = db.Column(TIMESTAMP, nullable=False)


class FlashcardReview(db.Model):
    __tablename__ = "flashcard_reviews"
    __table_args__ = (
        db.UniqueConstraint("user_id", "request_id", name="uq_card_review_request"),
        db.CheckConstraint("quality BETWEEN 0 AND 5", name="flashcard_reviews_quality_check"),
        db.Index("idx_card_review_time", "user_id", db.desc("reviewed_at"), db.desc("id")),
        db.Index("idx_card_review_card", "flashcard_id"),
    )
    id = db.Column(BIGINT_ID, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Text, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    flashcard_id = db.Column(BIGINT_ID, db.ForeignKey("flashcards.id", ondelete="CASCADE"), nullable=False)
    request_id = db.Column(db.Text)
    quality = db.Column(db.Integer, nullable=False)
    previous_interval_days = db.Column(db.Integer, nullable=False)
    new_interval_days = db.Column(db.Integer, nullable=False)
    repetitions = db.Column(db.Integer, nullable=False)
    ease_factor = db.Column(db.Float, nullable=False)
    reviewed_at = db.Column(TIMESTAMP, nullable=False)
    next_review_at = db.Column(TIMESTAMP, nullable=False)


class FlashcardReminderSetting(db.Model):
    __tablename__ = "flashcard_reminder_settings"
    __table_args__ = (db.CheckConstraint("reminder_time IN ('08:00','20:00','21:00')",
                                        name="flashcard_reminder_settings_reminder_time_check"),)
    user_id = db.Column(db.Text, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False)
    reminder_time = db.Column(db.Text, nullable=False)
    timezone = db.Column(db.Text, nullable=False)
    created_at = db.Column(TIMESTAMP, nullable=False)
    updated_at = db.Column(TIMESTAMP, nullable=False)
