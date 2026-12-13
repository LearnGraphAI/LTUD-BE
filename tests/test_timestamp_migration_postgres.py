"""Run with TEST_DATABASE_URL pointing to an isolated PostgreSQL test database."""

import importlib
import os
import uuid

import pytest
from sqlalchemy import create_engine, text


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL test URL not set")
def test_epoch_migration_roundtrip_and_preflight(monkeypatch):
    revision = importlib.import_module("migrations.versions.0002_timestamptz")
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    schema = f"timestamp_test_{uuid.uuid4().hex}"
    with engine.begin() as conn:
        # PostgreSQL transactional DDL removes the entire isolated schema on
        # rollback; no pre-existing table or test data is modified.
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        for table, columns in revision.TIMESTAMPS.items():
            definitions = ", ".join(f"{column} BIGINT" for column in columns)
            if table == "otp_challenges":
                definitions += ", CHECK (expires_at > created_at)"
            conn.execute(text(f"CREATE TABLE {table} ({definitions})"))
        conn.execute(text("INSERT INTO users (created_at, email_verified_at) VALUES "
                          "(1700000000123, NULL), (-1001, 253402300799999)"))
        conn.execute(text("INSERT INTO otp_challenges (created_at, expires_at) "
                          "VALUES (1700000000123, 1700000300123)"))
        monkeypatch.setattr(revision.op, "get_bind", lambda: conn)
        revision.upgrade()
        assert revision._column_type(conn, "users", "created_at") == "timestamp with time zone"
        values = conn.execute(text("SELECT (extract(epoch FROM created_at) * 1000)::bigint, "
                                   "(extract(epoch FROM email_verified_at) * 1000)::bigint "
                                   "FROM users ORDER BY created_at")).all()
        assert values == [(-1001, 253402300799999), (1700000000123, None)]
        revision.downgrade()
        assert revision._column_type(conn, "users", "created_at") == "bigint"
        assert conn.execute(text("SELECT created_at FROM users ORDER BY created_at")).scalars().all() == [-1001, 1700000000123]

        conn.execute(text("INSERT INTO users (created_at) VALUES (253402300800000)"))
        with pytest.raises(RuntimeError, match="Invalid epoch milliseconds"):
            revision.upgrade()
        assert revision._column_type(conn, "users", "created_at") == "bigint"
        conn.rollback()
    engine.dispose()
