"""Preserve structured feedback per answer. Older grades have no structured data."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015_quiz_feedback"
down_revision = "0014_quiz_sessions"


def upgrade():
    op.add_column("quiz_attempts", sa.Column("feedback_details", JSONB(), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM quiz_attempts WHERE feedback_details IS NOT NULL)")):
        raise RuntimeError("Downgrade would discard quiz feedback")
    op.drop_column("quiz_attempts", "feedback_details")
