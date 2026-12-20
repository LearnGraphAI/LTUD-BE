# Table: flashcard_reminder_settings

## Metadata

- PostgreSQL `public.flashcard_reminder_settings` in `docker/init/001_schema.sql`, revision `0012_flashcard_flow`.
- SQLAlchemy `FlashcardReminderSetting` in `app/models/flashcard.py`.

One optional row per account. Store a local HH:MM choice and validated IANA timezone independently of the enabled flag. Use UTC instants for creation and updates. A missing row means disabled, 20:00, Asia/Ho_Chi_Minh. This stores preferences only. Delivery belongs to Android.

## Columns, constraints and indexes

```sql
CREATE TABLE flashcard_reminder_settings (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    enabled BOOLEAN NOT NULL,
    reminder_time TEXT NOT NULL CHECK (reminder_time IN ('08:00','20:00','21:00')),
    timezone TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
```

## Outbound references

- Primary key `user_id` → [users](users.md).`id` (1:1, DELETE CASCADE, UPDATE NO ACTION).

## Inbound references

None.
