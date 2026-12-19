"""Add nullable study summaries. Existing documents are summarized on demand."""

from alembic import op

revision = "0004_summaries"
down_revision = "0003_document_concepts"
branch_labels = None
depends_on = None


def upgrade():
    # New Docker volumes already include these columns.
    op.execute("ALTER TABLE document_scans ADD COLUMN IF NOT EXISTS document_summary JSONB")
    op.execute("""
        ALTER TABLE subjects
            ADD COLUMN IF NOT EXISTS subject_summary JSONB,
            ADD COLUMN IF NOT EXISTS summary_updated_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS summary_dirty BOOLEAN NOT NULL DEFAULT TRUE
    """)


def downgrade():
    op.drop_column("subjects", "summary_dirty")
    op.drop_column("subjects", "summary_updated_at")
    op.drop_column("subjects", "subject_summary")
    op.drop_column("document_scans", "document_summary")
