# Table: tutor_messages

## Metadata and lifecycle

Public PostgreSQL table for messages and source snapshots. Model `TutorMessage` in `app/models/tutor.py`.
Created in `0010_tutor` after `0009_root_cause` and included in `docker/init/001_schema.sql`.
Persist USER and ASSISTANT messages together. The owning subject determines access.

## Columns

| Column | SQL type | Nullable | Default | Constraint or purpose |
| --- | --- | --- | --- | --- |
| id | BIGINT | No | Identity by default | Primary key and message order |
| conversation_id | BIGINT | No | None | Parent thread |
| role | TEXT | No | None | USER or ASSISTANT |
| content | TEXT | No | None | Trimmed length 1–4000 |
| sources | JSONB | No | None | Ordered array of server-selected reference snapshots |
| insufficient_context | BOOLEAN | No | None | True for an assistant clarification without evidence |
| created_at | TIMESTAMPTZ | No | None | UTC commit time of the turn |

## Keys and indexes

- `tutor_messages_pkey` on id. Checks `tutor_messages_role_check` and `tutor_messages_content_check` enforce the limits above.
- `idx_tutor_history` on (conversation_id, id) supports chronological history and recent turns.

## Outbound references

| Foreign key | Local column | Target | Cardinality | Delete | Update |
| --- | --- | --- | --- | --- | --- |
| tutor_messages_conversation_id_fkey | conversation_id | [tutor_conversations](tutor_conversations.md).id | N:1 | CASCADE | NO ACTION |

## Inbound references

None. No ORM-only relationships. JSON citations are historical, with no FK. Preserve them until
the conversation or subject is deleted. Never use stored citations as authorization for fresh reads.
Downgrading drops all tutor messages.
