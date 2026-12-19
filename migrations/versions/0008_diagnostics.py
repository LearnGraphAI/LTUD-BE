"""Group generated questions and preserve numeric grades without guessing legacy scores."""

from alembic import op
import sqlalchemy as sa

revision = "0008_diagnostics"
down_revision = "0007_merge_scan_flashcards"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("diagnostic_questions", sa.Column("quiz_id", sa.Text()))
    op.add_column("diagnostic_questions", sa.Column("created_at", sa.DateTime(timezone=True)))
    op.add_column("diagnostic_questions", sa.Column("parent_question_id", sa.BigInteger()))
    op.create_foreign_key("diagnostic_questions_parent_question_id_fkey", "diagnostic_questions",
                          "diagnostic_questions", ["parent_question_id"], ["id"], ondelete="SET NULL")
    op.create_unique_constraint("diagnostic_questions_parent_question_id_key",
                                "diagnostic_questions", ["parent_question_id"])
    op.create_index("idx_questions_quiz", "diagnostic_questions", ["quiz_id"])
    op.add_column("quiz_attempts", sa.Column("score", sa.Integer()))
    op.create_check_constraint("ck_attempt_score", "quiz_attempts",
                               "score BETWEEN 0 AND 100 AND is_correct = (score = 100)")
    op.create_index("uq_scored_question", "quiz_attempts", ["question_id"], unique=True,
                    postgresql_where=sa.text("score IS NOT NULL"))


def downgrade():
    op.drop_index("uq_scored_question", table_name="quiz_attempts")
    op.drop_constraint("ck_attempt_score", "quiz_attempts", type_="check")
    op.drop_column("quiz_attempts", "score")
    op.drop_index("idx_questions_quiz", table_name="diagnostic_questions")
    for name in ("parent_question_id", "created_at", "quiz_id"):
        op.drop_column("diagnostic_questions", name)
