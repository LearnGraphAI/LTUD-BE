"""Exercise the legacy attribution boundary on a disposable PostgreSQL schema."""

import importlib
import os
import uuid

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL test URL not set")
def test_scan_removal_upgrade_does_not_invent_ambiguous_sources(monkeypatch):
    revision = importlib.import_module("migrations.versions.0005_scan_removal")
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    schema = f"removal_test_{uuid.uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        monkeypatch.setattr(revision, "op", Operations(MigrationContext.configure(conn)))
        conn.execute(text("CREATE TABLE document_scans (id BIGINT PRIMARY KEY, subject_id BIGINT, "
                          "status TEXT, created_at TIMESTAMPTZ)"))
        conn.execute(text("CREATE TABLE concept_nodes (id BIGINT PRIMARY KEY, subject_id BIGINT, title TEXT)"))
        conn.execute(text("CREATE TABLE concept_edges (id BIGINT PRIMARY KEY, subject_id BIGINT, "
                          "source_node_id BIGINT, target_node_id BIGINT, weight DOUBLE PRECISION)"))
        conn.execute(text("CREATE TABLE document_concepts (document_id BIGINT, node_id BIGINT)"))
        conn.execute(text("INSERT INTO document_scans VALUES (1, 1, 'COMPLETED', now()), "
                          "(2, 2, 'COMPLETED', now()), (3, 2, 'COMPLETED', now())"))
        conn.execute(text("INSERT INTO concept_nodes VALUES (1,1,'a'),(2,1,'b'),(3,2,'c'),(4,2,'d')"))
        conn.execute(text("INSERT INTO document_concepts VALUES (1,1),(1,2),(2,3),(2,4),(3,3),(3,4)"))
        conn.execute(text("INSERT INTO concept_edges VALUES (1,1,1,2,0.3),(2,2,3,4,0.7)"))
        revision.upgrade()
        revision.upgrade()
        assert conn.execute(text("SELECT document_id,edge_id,source_weight FROM document_edges")).all() == [(1,1,0.3)]
        assert conn.execute(text("SELECT id,legacy_weight FROM concept_edges ORDER BY id")).all() == [(1,None),(2,0.7)]
        assert conn.scalar(text("SELECT count(*) FROM concept_nodes WHERE is_archived")) == 0
        assert conn.scalar(text("SELECT source_title FROM document_concepts WHERE node_id=1")) == "a"
        conn.execute(text("DELETE FROM document_scans WHERE id=1"))
        assert conn.scalar(text("SELECT count(*) FROM document_edges")) == 0
        revision.downgrade()
        assert not inspect(conn).has_table("document_edges", schema=schema)
        assert conn.scalar(text("SELECT count(*) FROM concept_nodes")) == 4
        conn.rollback()
    engine.dispose()
