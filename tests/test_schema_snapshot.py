"""Keep the Docker snapshot and both deployed Alembic histories in sync."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from flask_migrate import upgrade
from sqlalchemy import text

from app import create_app
from app.extensions import db

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = (ROOT / "docker/init/001_schema.sql").read_text(encoding="utf-8")
SCRIPTS = ScriptDirectory(str(ROOT / "migrations"))


def test_snapshot_records_the_only_alembic_head():
    (head,) = SCRIPTS.get_heads()
    marker = f"INSERT INTO alembic_version (version_num) VALUES ('{head}');"
    assert SNAPSHOT.index("BEGIN;") < SNAPSHOT.index(marker) < SNAPSHOT.index("COMMIT;")


def _catalog(conn):
    # Physical column order can differ after ALTER TABLE ADD COLUMN.
    queries = {
        "columns": """SELECT table_name, column_name, data_type, is_nullable, column_default,
                             character_maximum_length, identity_generation
                      FROM information_schema.columns WHERE table_schema = current_schema()""",
        "constraints": """SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
                          FROM pg_constraint WHERE connamespace = current_schema()::regnamespace""",
        "indexes": """SELECT tablename, indexname, indexdef FROM pg_indexes
                      WHERE schemaname = current_schema()""",
        "revision": "SELECT version_num FROM alembic_version",
    }
    return {key: set(conn.execute(text(sql))) for key, sql in queries.items()}


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
@pytest.mark.parametrize("parent", ["0004_flashcards_table", "0006_scan_previews"])
def test_upgrade_from_each_branch_matches_fresh_snapshot(parent):
    schema = "snapshot_" + uuid4().hex
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": os.environ["TEST_DATABASE_URL"],
        "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"options": f"-c search_path={schema}"}},
    }, log_startup=False)
    with app.app_context():
        engine = db.engine
        # Use a private schema for the entire test, including Alembic's own connections.
        with engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        try:
            with engine.begin() as conn:
                assert conn.scalar(text("SELECT current_schema()")) == schema
                ddl = SNAPSHOT.split("SET LOCAL search_path TO public;", 1)[1].split("COMMIT;", 1)[0]
                conn.exec_driver_sql(ddl)
                expected = _catalog(conn)
                assert {row[0] for row in expected["columns"]} == set(db.metadata.tables) | {"alembic_version"}

                # Reconstruct the earlier schema only inside this empty test namespace.
                with Operations.context(MigrationContext.configure(conn)):
                    SCRIPTS.get_revision("0015_quiz_feedback").module.downgrade()
                    SCRIPTS.get_revision("0014_quiz_sessions").module.downgrade()
                    SCRIPTS.get_revision("0013_adaptive_cards").module.downgrade()
                    SCRIPTS.get_revision("0012_flashcard_flow").module.downgrade()
                    SCRIPTS.get_revision("0011_tutor_practice").module.downgrade()
                    SCRIPTS.get_revision("0010_tutor").module.downgrade()
                    SCRIPTS.get_revision("0009_root_cause").module.downgrade()
                    SCRIPTS.get_revision("0008_diagnostics").module.downgrade()
                if parent == "0004_flashcards_table":
                    with Operations.context(MigrationContext.configure(conn)):
                        for rev in SCRIPTS.iterate_revisions("0006_scan_previews", "0002_timestamptz"):
                            rev.module.downgrade()
                else:
                    conn.execute(text("DROP TABLE flashcards"))
                    conn.execute(text("ALTER TABLE concept_nodes DROP COLUMN pos_z"))
                conn.execute(text("UPDATE alembic_version SET version_num = :parent"), {"parent": parent})
                conn.execute(text("INSERT INTO users (id, full_name, created_at) VALUES ('u', 'Demo', now())"))

            upgrade(directory=str(ROOT / "migrations"))
            upgrade(directory=str(ROOT / "migrations"))
            with engine.connect() as conn:
                assert _catalog(conn) == expected
                assert conn.scalar(text("SELECT full_name FROM users WHERE id = 'u'")) == "Demo"
        finally:
            with engine.begin() as conn:
                conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            engine.dispose()


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Requires disposable PostgreSQL")
def test_adaptive_migration_preserves_legacy_progress_and_refuses_lossy_downgrade():
    from sqlalchemy import create_engine
    from sqlalchemy.exc import IntegrityError

    schema = "cards_" + uuid4().hex
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    migration = SCRIPTS.get_revision("0013_adaptive_cards").module
    try:
        # The connection rolls back this private schema and all test data on close.
        with engine.connect() as conn, Operations.context(MigrationContext.configure(conn)):
            conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            conn.exec_driver_sql(SNAPSHOT.split("SET LOCAL search_path TO public;", 1)[1].split("COMMIT;", 1)[0])
            migration.downgrade()
            conn.exec_driver_sql("""
                INSERT INTO users(id, full_name, created_at) VALUES ('u', 'Test', now());
                INSERT INTO subjects(user_id, name, created_at, updated_at) VALUES ('u', 'Math', now(), now());
                INSERT INTO concept_nodes(subject_id, canonical_key, title, summary, created_at)
                VALUES (1, 'sum', 'Sum', 'Add', now());
                INSERT INTO flashcard_generation_jobs(subject_id, node_ids, status, processed_nodes,
                    generated_cards, available_at, created_at, updated_at)
                VALUES (1, '[1,2,3]', 'PARTIALLY_COMPLETED', 3, 2, now(), now(), now());
                INSERT INTO flashcards(user_id, subject_id, node_id, front, back, source_type,
                    generation_job_id, repetitions, next_review_at, created_at, updated_at)
                VALUES ('u', 1, 1, 'Q', 'A', 'AUTO_GRAPH', 1, 4, now(), now(), now());
            """)
            migration.upgrade()
            assert conn.scalar(text("SELECT failed_nodes FROM flashcard_generation_jobs")) == 1
            assert conn.execute(text("SELECT generation_slot, repetitions FROM flashcards")).one() == (1, 4)
            insert = text("""INSERT INTO flashcards(user_id, subject_id, node_id, front, back, source_type,
                generation_job_id, generation_slot, next_review_at, created_at, updated_at)
                VALUES ('u', 1, 1, 'Q2', 'A2', 'AUTO_GRAPH', 1, :slot, now(), now(), now())""")
            for slot in (1, 6):
                with pytest.raises(IntegrityError), conn.begin_nested():
                    conn.execute(insert, {"slot": slot})
            conn.execute(insert, {"slot": 2})
            conn.exec_driver_sql("UPDATE flashcard_generation_jobs SET generated_cards=3")
            with pytest.raises(RuntimeError, match="multi-card"):
                migration.downgrade()
    finally:
        engine.dispose()
