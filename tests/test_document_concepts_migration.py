"""Use a disposable schema to exercise both previous and fresh PostgreSQL installations."""

import importlib
import os
import uuid

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL test URL not set")
def test_document_concepts_upgrade_and_backfill(monkeypatch):
    revision = importlib.import_module("migrations.versions.0003_document_concepts")
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    schema = f"concept_test_{uuid.uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        monkeypatch.setattr(revision, "op", Operations(MigrationContext.configure(conn)))
        conn.execute(text("CREATE TABLE document_scans (id BIGINT PRIMARY KEY, subject_id BIGINT)"))
        conn.execute(text("CREATE TABLE concept_nodes (id BIGINT PRIMARY KEY, subject_id BIGINT, "
                          "document_id BIGINT, summary TEXT, formula_latex TEXT, created_at TIMESTAMPTZ)"))
        conn.execute(text("INSERT INTO document_scans VALUES (101, 1), (102, 1), (103, 2)"))
        conn.execute(text("INSERT INTO concept_nodes VALUES "
                          "(1, 1, 101, 'original', 'x', now()), (2, 1, NULL, 'no source', NULL, now()), "
                          "(3, 1, 103, 'wrong subject', NULL, now())"))
        revision.upgrade()
        assert inspect(conn).get_pk_constraint("document_concepts", schema=schema)["constrained_columns"] == [
            "document_id", "node_id"
        ]
        conn.execute(text("UPDATE concept_nodes SET summary='aggregate' WHERE id=1"))
        conn.execute(text("INSERT INTO document_concepts VALUES (102, 1, 'second', NULL, now())"))
        revision.upgrade()
        rows = conn.execute(text("SELECT document_id, node_id, source_summary, source_formula_latex "
                                 "FROM document_concepts ORDER BY document_id")).all()
        assert rows == [(101, 1, "original", "x"), (102, 1, "second", None)]
        conn.execute(text("DELETE FROM document_scans WHERE id=101"))
        assert conn.scalar(text("SELECT count(*) FROM document_concepts")) == 1
        conn.execute(text("DELETE FROM concept_nodes WHERE id=1"))
        assert conn.scalar(text("SELECT count(*) FROM document_concepts")) == 0
        revision.downgrade()
        assert not inspect(conn).has_table("document_concepts", schema=schema)
        conn.rollback()
    engine.dispose()
