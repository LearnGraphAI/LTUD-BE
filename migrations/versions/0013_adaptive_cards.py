"""Allow up to five automatic cards per concept and track failed nodes independently."""

from alembic import op
import sqlalchemy as sa

revision = "0013_adaptive_cards"
down_revision = "0012_flashcard_flow"
branch_labels = None
depends_on = None

JOBS = "flashcard_generation_jobs"
PROGRESS = "ck_flashcard_job_progress"


def upgrade():
    op.add_column(JOBS, sa.Column("failed_nodes", sa.Integer(), nullable=False, server_default="0"))
    # Use historical counters even if cards have since been edited or deleted.
    op.execute("UPDATE flashcard_generation_jobs SET failed_nodes = processed_nodes - generated_cards")
    op.drop_constraint(PROGRESS, JOBS, type_="check")
    op.create_check_constraint(PROGRESS, JOBS, "failed_nodes BETWEEN 0 AND processed_nodes AND attempts >= 0 AND "
                               "generated_cards BETWEEN processed_nodes - failed_nodes AND 5 * (processed_nodes - failed_nodes)")
    op.add_column("flashcards", sa.Column("generation_slot", sa.SmallInteger(), nullable=False, server_default=sa.text("1")))
    op.create_check_constraint("ck_card_generation_slot", "flashcards", "generation_slot BETWEEN 1 AND 5")
    op.create_index("uq_card_job_node_slot", "flashcards", ["generation_job_id", "node_id", "generation_slot"],
                    unique=True)
    op.drop_index("uq_card_job_node", table_name="flashcards")


def downgrade():
    # Refuse a lossy downgrade even if users deleted some generated cards.
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM flashcard_generation_jobs "
                                    "WHERE generated_cards <> processed_nodes - failed_nodes)")):
        raise RuntimeError("Revision 0012 cannot represent multi-card generation history")
    op.create_index("uq_card_job_node", "flashcards", ["generation_job_id", "node_id"], unique=True)
    op.drop_index("uq_card_job_node_slot", table_name="flashcards")
    op.drop_constraint("ck_card_generation_slot", "flashcards", type_="check")
    op.drop_column("flashcards", "generation_slot")
    op.drop_constraint(PROGRESS, JOBS, type_="check")
    op.create_check_constraint(PROGRESS, JOBS, "processed_nodes >= generated_cards AND generated_cards >= 0 AND attempts >= 0")
    op.drop_column(JOBS, "failed_nodes")
