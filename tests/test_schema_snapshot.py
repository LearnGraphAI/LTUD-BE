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
