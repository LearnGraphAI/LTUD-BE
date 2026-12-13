"""Convert absolute epoch millisecond columns to TIMESTAMPTZ.

Revision ID: 0002_timestamptz
Revises: 0001_baseline
"""

from alembic import op
from sqlalchemy import text

revision = "0002_timestamptz"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

TIMESTAMPS = {
    "users": ("email_verified_at", "created_at"),
    "otp_challenges": ("created_at", "expires_at", "consumed_at", "revoked_at"),
    "password_reset_grants": ("expires_at", "consumed_at", "revoked_at"),
    "auth_sessions": ("expires_at", "revoked_at"),
    "auth_rate_limits": ("window_start", "expires_at"),
    "subjects": ("created_at", "updated_at"),
    "document_scans": ("created_at",),
    "concept_nodes": ("last_reviewed_at", "next_review_at", "created_at"),
    "quiz_attempts": ("timestamp",),
    "study_sessions": ("created_at", "completed_at"),
    "flashcards": ("last_reviewed_at", "next_review_at", "created_at", "updated_at"),
}


def _column_type(conn, table, column):
    return conn.execute(text("""SELECT data_type FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = :table AND column_name = :column"""),
        {"table": table, "column": column}).scalar_one_or_none()


def _drop_otp_expiry_check(conn):
    name = conn.execute(text("""SELECT conname FROM pg_constraint
        WHERE conrelid = 'otp_challenges'::regclass AND contype = 'c'
        AND pg_get_constraintdef(oid) LIKE '%expires_at > created_at%'""")).scalar_one_or_none()
    if name is None:
        raise RuntimeError("OTP expiry check constraint is missing")
    conn.execute(text(f'ALTER TABLE otp_challenges DROP CONSTRAINT "{name}"'))
    return name


def _restore_otp_expiry_check(conn, name):
    conn.execute(text(f'ALTER TABLE otp_challenges ADD CONSTRAINT "{name}" CHECK (expires_at > created_at)'))


def upgrade():
    conn = op.get_bind()
    conn.execute(text("SET LOCAL TIME ZONE 'UTC'"))
    to_convert = []
    missing_tables = set()
    # Validate every column before altering any table. The conversion is then
    # atomic under PostgreSQL's transactional DDL.
    for table, columns in TIMESTAMPS.items():
        for column in columns:
            kind = _column_type(conn, table, column)
            if kind is None:
                missing_tables.add(table)
                continue
            if kind == "timestamp with time zone":
                continue  # Fresh Docker schema already uses the target type.
            if kind != "bigint":
                raise RuntimeError(f"Unexpected type for {table}.{column}: {kind}")
            invalid = conn.execute(text(f"SELECT count(*) FROM {table} WHERE {column} IS NOT NULL "
                f"AND ({column} < -62135596800000 OR {column} > 253402300799999)")).scalar_one()
            if invalid:
                raise RuntimeError(f"Invalid epoch milliseconds in {table}.{column}: {invalid} rows")
            to_convert.append((table, column))
    # Older installations may predate the optional flashcards table even
    # though the current baseline includes it. Do not create domain tables in
    # a timestamp conversion migration; simply skip that table when absent.
    unexpected_missing = missing_tables - {"flashcards"}
    if unexpected_missing:
        raise RuntimeError(f"Expected tables are missing: {', '.join(sorted(unexpected_missing))}")
    otp_check = _drop_otp_expiry_check(conn) if ("otp_challenges", "created_at") in to_convert else None
    for table, column in to_convert:
        # Integer seconds plus an interval preserves milliseconds exactly,
        # including instants before 1970, without floating point rounding.
        conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE TIMESTAMPTZ "
            f"USING (to_timestamp({column} / 1000) + ({column} % 1000) * INTERVAL '1 millisecond')"))
    if otp_check:
        _restore_otp_expiry_check(conn, otp_check)


def downgrade():
    conn = op.get_bind()
    conn.execute(text("SET LOCAL TIME ZONE 'UTC'"))
    otp_check = _drop_otp_expiry_check(conn) if _column_type(conn, "otp_challenges", "created_at") == "timestamp with time zone" else None
    for table, columns in reversed(list(TIMESTAMPS.items())):
        for column in columns:
            kind = _column_type(conn, table, column)
            if kind == "bigint":
                continue
            if kind != "timestamp with time zone":
                raise RuntimeError(f"Unexpected type for {table}.{column}: {kind}")
            conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE BIGINT "
                f"USING round(extract(epoch FROM {column}) * 1000)::bigint"))
    if otp_check:
        _restore_otp_expiry_check(conn, otp_check)
