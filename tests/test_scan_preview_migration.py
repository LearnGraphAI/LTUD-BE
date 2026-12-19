"""Upgrade and downgrade an isolated pre-preview PostgreSQL schema."""

import importlib
import os
import uuid

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL test URL not set")
def test_preview_upgrade_and_safe_downgrade(monkeypatch):
    revision = importlib.import_module("migrations.versions.0006_scan_previews")
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    schema = "preview_test_" + uuid.uuid4().hex
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        monkeypatch.setattr(revision, "op", Operations(MigrationContext.configure(conn)))
        conn.execute(text("""CREATE TABLE document_scans (
            id BIGINT PRIMARY KEY, status TEXT CHECK (status IN ('PENDING','PROCESSING','FAILED','COMPLETED')),
            extracted_markdown TEXT)"""))
        conn.execute(text("INSERT INTO document_scans VALUES (1,'COMPLETED','original')"))
        revision.upgrade()
        revision.upgrade()
        assert conn.execute(text("SELECT extracted_markdown, expires_at FROM document_scans")).one() == ("original", None)
        conn.execute(text("INSERT INTO document_scans(id, status, expires_at) VALUES (2,'PREVIEW',now())"))
        with pytest.raises(RuntimeError):
            revision.downgrade()
        conn.execute(text("DELETE FROM document_scans WHERE id=2"))
        conn.execute(text("INSERT INTO pending_storage_deletions(storage_key,created_at,next_attempt_at) "
                          "VALUES ('example',now(),now())"))
        with pytest.raises(RuntimeError):
            revision.downgrade()
        conn.execute(text("DELETE FROM pending_storage_deletions"))
        revision.downgrade()
        assert not inspect(conn).has_table("pending_storage_deletions", schema=schema)
        assert conn.execute(text("SELECT * FROM document_scans")).one() == (1, "COMPLETED", "original")
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    engine.dispose()
