# Table: tutor_conversations

## Metadata and lifecycle

Public PostgreSQL table for subject-owned tutor threads. Model `TutorConversation` in `app/models/tutor.py`.
Created by `0010_tutor` after `0009_root_cause`. Fresh DDL lives in `docker/init/001_schema.sql`.
Ownership is inherited from the subject. Delete the thread to remove its messages.

## Columns

| Column | SQL type | Nullable | Default | Constraint or purpose |
| --- | --- | --- | --- | --- |
| id | BIGINT | No | Identity by default | Primary key |
| subject_id | BIGINT | No | None | Subject owner boundary |
| title | TEXT | No | None | Trimmed length 1–255 |
| mode | TEXT | No | None | SOCRATIC, EXPLAIN, DOCUMENT_QA, MISTAKE_REVIEW, KNOWLEDGE_GAP, STUDY_SESSION or PRACTICE |
| scope | JSONB | No | None | Immutable selector object |
| practice_state | JSONB | Yes | None | Current exercise text and latest nullable assessment for PRACTICE |
| created_at | TIMESTAMPTZ | No | None | UTC creation |
| updated_at | TIMESTAMPTZ | No | None | UTC creation, rename or latest committed turn |

## Keys and indexes

- `tutor_conversations_pkey` on id. Checks `tutor_conversations_title_check` and `tutor_conversations_mode_check` enforce the limits above.
- `idx_tutor_subject` on (subject_id, updated_at DESC, id DESC) serves the subject list.
- Revision `0011_tutor_practice` adds practice_state and `ck_tutor_practice_mode`. Other modes require SQL NULL. Replace the JSON object atomically with the message pair. Keep assessment null on a new exercise, then CORRECT, PARTIAL or INCORRECT. Never store private solutions. Downgrade discards this field but keeps messages.

## Outbound references

| Foreign key | Local column | Target | Cardinality | Delete | Update |
| --- | --- | --- | --- | --- | --- |
| tutor_conversations_subject_id_fkey | subject_id | [subjects](subjects.md).id | N:1 | CASCADE | NO ACTION |

## Inbound references

| Foreign key | Source | Target | Cardinality | Delete | Update |
| --- | --- | --- | --- | --- | --- |
| tutor_messages_conversation_id_fkey | [tutor_messages](tutor_messages.md).conversation_id | id | N:1 | CASCADE | NO ACTION |

No ORM-only relationships. Scope is empty or holds one logical node_id, scan_id, session_id or attempt_id.
Recheck ownership and eligibility before each new turn. These JSON references have no FK.
See [tutor API](../project/AI_TUTOR.md). Downgrading drops all tutor data.
