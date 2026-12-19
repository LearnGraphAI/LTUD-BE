"""Join the upload/flashcard and document preview histories.

Both parent revisions can already be deployed. Alembic runs the missing
branch before this merge, so there is no additional DDL or backfill here.
"""

revision = "0007_merge_scan_flashcards"
down_revision = ("0004_flashcards_table", "0006_scan_previews")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
