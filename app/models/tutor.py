from app.extensions import db
from app.models.learning import BIGINT_ID, JSON_VARIANT, SUMMARY_JSON
from app.models.time_types import TIMESTAMP


class TutorConversation(db.Model):
    __tablename__ = "tutor_conversations"

    id = db.Column(BIGINT_ID, db.Identity(), primary_key=True)
    subject_id = db.Column(BIGINT_ID, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False)
    title = db.Column(db.Text, nullable=False)
    mode = db.Column(db.Text, nullable=False)
    scope = db.Column(JSON_VARIANT, nullable=False)
    practice_state = db.Column(SUMMARY_JSON)
    created_at = db.Column(TIMESTAMP, nullable=False)
    updated_at = db.Column(TIMESTAMP, nullable=False)

    __table_args__ = (
        db.CheckConstraint("practice_state IS NULL OR mode = 'PRACTICE'", name="ck_tutor_practice_mode"),
        db.CheckConstraint("length(trim(title)) BETWEEN 1 AND 255"),
        db.CheckConstraint("mode IN ('SOCRATIC', 'EXPLAIN', 'DOCUMENT_QA', 'MISTAKE_REVIEW', 'KNOWLEDGE_GAP', 'STUDY_SESSION', 'PRACTICE')"),
        db.Index("idx_tutor_subject", subject_id, updated_at.desc(), id.desc()),
    )


class TutorMessage(db.Model):
    __tablename__ = "tutor_messages"

    id = db.Column(BIGINT_ID, db.Identity(), primary_key=True)
    conversation_id = db.Column(BIGINT_ID, db.ForeignKey("tutor_conversations.id", ondelete="CASCADE"), nullable=False)
    role = db.Column(db.Text, nullable=False)
    content = db.Column(db.Text, nullable=False)
    sources = db.Column(JSON_VARIANT, nullable=False)
    insufficient_context = db.Column(db.Boolean, nullable=False)
    created_at = db.Column(TIMESTAMP, nullable=False)

    __table_args__ = (
        db.CheckConstraint("role IN ('USER', 'ASSISTANT')"),
        db.CheckConstraint("length(trim(content)) BETWEEN 1 AND 4000"),
        db.Index("idx_tutor_history", conversation_id, id),
    )
