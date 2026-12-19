"""Persist resumable scan previews and retryable R2 deletion jobs."""

from alembic import op
from sqlalchemy import text

revision = "0006_scan_previews"
down_revision = "0005_scan_removal"
branch_labels = None
depends_on = None


def _status(states):
    op.execute("ALTER TABLE document_scans DROP CONSTRAINT IF EXISTS document_scans_status_check")
    op.execute(f"ALTER TABLE document_scans ADD CONSTRAINT document_scans_status_check CHECK (status IN ({states}))")


def upgrade():
    op.execute("""
        ALTER TABLE document_scans
            ADD COLUMN IF NOT EXISTS preview_data JSONB,
            ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS confirmed_at TIMESTAMPTZ
    """)
    _status("'PENDING', 'PROCESSING', 'PREVIEW', 'COMPLETED', 'FAILED'")
    op.execute("""
        CREATE TABLE IF NOT EXISTS pending_storage_deletions (
            storage_key TEXT PRIMARY KEY,
            created_at TIMESTAMPTZ NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_storage_deletions_due ON pending_storage_deletions(next_attempt_at);
        CREATE INDEX IF NOT EXISTS idx_scans_expiry ON document_scans(expires_at);
    """)


def downgrade():
    pending = op.get_bind().scalar(text("""
        SELECT EXISTS (SELECT FROM document_scans WHERE status = 'PREVIEW')
            OR EXISTS (SELECT FROM pending_storage_deletions)
    """))
    if pending:
        raise RuntimeError("Resolve scan previews and pending storage deletions before downgrading")
    _status("'PENDING', 'PROCESSING', 'COMPLETED', 'FAILED'")
    op.execute("DROP TABLE pending_storage_deletions")
    op.execute("ALTER TABLE document_scans DROP COLUMN preview_data, DROP COLUMN expires_at, DROP COLUMN confirmed_at")
