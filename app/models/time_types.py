"""SQLite test adapter for UTC instants; PostgreSQL uses native TIMESTAMPTZ."""

from datetime import timezone
from sqlalchemy import DateTime, TypeDecorator

from app.extensions import db
from app.utils.datetime_utils import to_utc


class SQLiteUTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return to_utc(value).replace(tzinfo=None) if value is not None else None

    def process_result_value(self, value, dialect):
        # SQLite has no timezone storage. Only UTC values enter through this adapter.
        return value.replace(tzinfo=timezone.utc) if value is not None else None


TIMESTAMP = db.DateTime(timezone=True).with_variant(SQLiteUTCDateTime(), "sqlite")
