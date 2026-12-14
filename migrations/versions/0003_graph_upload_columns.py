"""Bring existing scan and graph tables up to the document API schema.

Revision ID: 0003_graph_upload_columns
Revises: 0002_timestamptz
"""

from alembic import op
from sqlalchemy import inspect, text


revision = "0003_graph_upload_columns"
down_revision = "0002_timestamptz"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = inspect(conn)
    scan_columns = {column["name"] for column in inspector.get_columns("document_scans")}
    node_columns = {column["name"] for column in inspector.get_columns("concept_nodes")}

    if "storage_key" not in scan_columns:
        conn.execute(text("ALTER TABLE document_scans ADD COLUMN storage_key TEXT"))
        if "image_path" in scan_columns:
            conn.execute(text("UPDATE document_scans SET storage_key = image_path"))
        else:
            conn.execute(text("UPDATE document_scans SET storage_key = 'legacy/' || id::text"))
        conn.execute(text("ALTER TABLE document_scans ALTER COLUMN storage_key SET NOT NULL"))
    if "mime_type" not in scan_columns:
        conn.execute(text("ALTER TABLE document_scans ADD COLUMN mime_type TEXT NOT NULL DEFAULT 'image/jpeg'"))
    if "file_size_bytes" not in scan_columns:
        conn.execute(text("ALTER TABLE document_scans ADD COLUMN file_size_bytes BIGINT"))
    if "original_filename" not in scan_columns:
        conn.execute(text("ALTER TABLE document_scans ADD COLUMN original_filename TEXT"))
    if "image_path" in scan_columns:
        # Retain legacy paths and rows; new scans populate storage_key instead.
        conn.execute(text("ALTER TABLE document_scans ALTER COLUMN image_path DROP NOT NULL"))
    if "pos_z" not in node_columns:
        conn.execute(text("ALTER TABLE concept_nodes ADD COLUMN pos_z DOUBLE PRECISION NOT NULL DEFAULT 0.5"))


def downgrade():
    raise RuntimeError("Downgrade would discard document upload data; restore a backup instead")
