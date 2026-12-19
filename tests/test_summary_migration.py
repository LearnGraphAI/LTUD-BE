import importlib
import os
import uuid

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL test URL not set")
def test_summary_migration_preserves_existing_content(monkeypatch):
    revision = importlib.import_module("migrations.versions.0004_summaries")
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    schema = f"summary_test_{uuid.uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        monkeypatch.setattr(revision, "op", Operations(MigrationContext.configure(conn)))
        conn.execute(text("CREATE TABLE subjects (id BIGINT PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE document_scans (id BIGINT PRIMARY KEY, extracted_markdown TEXT)"))
        conn.execute(text("INSERT INTO subjects VALUES (1)"))
        conn.execute(text("INSERT INTO document_scans VALUES (1, 'original')"))
        revision.upgrade()
        assert conn.execute(text("SELECT subject_summary, summary_dirty, summary_updated_at FROM subjects")).one() == (
            None, True, None)
        assert conn.scalar(text("SELECT document_summary IS NULL FROM document_scans"))
        conn.execute(text("UPDATE document_scans SET document_summary = '{}'::jsonb"))
        revision.upgrade()
        assert conn.scalar(text("SELECT document_summary FROM document_scans")) == {}
        assert inspect(conn).get_columns("subjects", schema=schema)[2]["type"].timezone
        revision.downgrade()
        assert conn.execute(text("SELECT * FROM document_scans")).one() == (1, "original")
        assert conn.execute(text("SELECT * FROM subjects")).one() == (1,)
        conn.rollback()
    engine.dispose()
