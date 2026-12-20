# Table: quizzes

## Metadata and schema history

- PostgreSQL `public.quizzes` in `docker/init/001_schema.sql`.
- Added by `0014_quiz_sessions`. ORM `app/models/learning.py` (`Quiz`).
- No ORM-only relationships.

## Columns, primary key, constraints and indexes

```sql
CREATE TABLE quizzes (
    id TEXT PRIMARY KEY,
    subject_id BIGINT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('SUBJECT','DOCUMENT','CONCEPT','KNOWLEDGE_GAPS')),
    source_config JSONB NOT NULL,
    question_count INTEGER NOT NULL CHECK (question_count IN (5,10)),
    difficulty INTEGER NOT NULL CHECK (difficulty BETWEEN 1 AND 3),
    created_at TIMESTAMPTZ NOT NULL,
    deleted_at TIMESTAMPTZ
);
CREATE INDEX idx_quizzes_subject_created ON quizzes(subject_id, created_at);
```

## Outbound references

- `quizzes_subject_id_fkey` maps subject_id to [subjects](subjects.md).id, N:1, ON DELETE CASCADE, ON UPDATE NO ACTION.

## Inbound references

- `quiz_sessions_quiz_id_fkey` maps [quiz_sessions](quiz_sessions.md).quiz_id to id, N:1, ON DELETE CASCADE, ON UPDATE NO ACTION.

## Business invariants

Use a server-generated 32-character UUID hex string for the primary key. Group [diagnostic_questions](diagnostic_questions.md) using the same quiz_id in the service. No FK exists on this shared legacy grouping field.
Store the validated generation request in source_config. References inside JSON are historical IDs. Keep paper questions immutable. Soft deletion hides the paper while preserving grades and mastery evidence.
