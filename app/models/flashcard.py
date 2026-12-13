from app.extensions import db
from app.models.learning import BIGINT_ID
from app.models.time_types import TIMESTAMP
from app.utils.datetime_utils import utc_now


class Flashcard(db.Model):
    __tablename__ = "flashcards"
    __table_args__ = (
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
