"""Persist mistake explanations and link each prerequisite probe to its source."""

from alembic import op
import sqlalchemy as sa

revision = "0009_root_cause"
down_revision = "0008_diagnostics"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("quiz_attempts", sa.Column("mistake_analysis", sa.Text()))
    op.add_column("diagnostic_questions", sa.Column("probe_for_question_id", sa.BigInteger()))
    op.add_column("diagnostic_questions", sa.Column("probe_reason", sa.Text()))
    op.create_foreign_key("diagnostic_questions_probe_for_question_id_fkey", "diagnostic_questions",
                          "diagnostic_questions", ["probe_for_question_id"], ["id"], ondelete="SET NULL")
    op.create_unique_constraint("uq_question_probe_node", "diagnostic_questions",
                                ["probe_for_question_id", "node_id"])


def downgrade():
    op.drop_constraint("uq_question_probe_node", "diagnostic_questions", type_="unique")
    op.drop_constraint("diagnostic_questions_probe_for_question_id_fkey", "diagnostic_questions", type_="foreignkey")
    op.drop_column("diagnostic_questions", "probe_reason")
    op.drop_column("diagnostic_questions", "probe_for_question_id")
    op.drop_column("quiz_attempts", "mistake_analysis")
