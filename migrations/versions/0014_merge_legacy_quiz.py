"""Join the legacy quiz revision with the adaptive flashcard chain."""

revision = "0014_merge_legacy_quiz"
down_revision = ("0013_remove_quiz_management", "0013_adaptive_cards")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
