# Table: users

## Metadata

- Physical table: `public.users`
- Baseline: `docker/init/001_schema.sql`
- ORM model: `app/models/user.py`.
- Migration revision: `0002_timestamptz` after reviewed `0001_baseline` stamp.

## Purpose and invariants

Stores guest and verified EMAIL account profiles. Timestamps are TIMESTAMPTZ UTC instants. Never use a shared guest_local identity for multiple remote users. Private fields are excluded from user serialization.

## Columns, keys and constraints (authoritative baseline DDL)

```sql
CREATE TABLE users (
    id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE,
    password_hash TEXT,
    email_verified_at TIMESTAMPTZ,
    auth_version INTEGER NOT NULL DEFAULT 0 CHECK (auth_version >= 0),
    avatar_url TEXT,
    university TEXT,
    major TEXT,
    auth_provider TEXT NOT NULL DEFAULT 'GUEST',
    created_at TIMESTAMPTZ NOT NULL
);
```

## Outbound references

None.

## Inbound references

| Related table | Source column | Target column | Cardinality (source to target) | On delete | On update |
|---|---|---|---|---|---|
| [subjects](subjects.md) | `user_id` | `id` | N:1 | CASCADE | NO ACTION |
| [otp_challenges](otp_challenges.md) | `user_id` | `id` | optional N:1 | CASCADE | NO ACTION |
| [password_reset_grants](password_reset_grants.md) | `user_id` | `id` | N:1 | CASCADE | NO ACTION |
| [auth_sessions](auth_sessions.md) | `user_id` | `id` | N:1 | CASCADE | NO ACTION |
| [flashcard_reviews](flashcard_reviews.md) | `user_id` | `id` | N:1 | CASCADE | NO ACTION |
| [flashcard_reminder_settings](flashcard_reminder_settings.md) | `user_id` | `id` | optional 1:1 | CASCADE | NO ACTION |
| [flashcards](flashcards.md) | `user_id` | `id` | N:1 | CASCADE | NO ACTION |

## Indexes

`uq_users_email_normalized` uniquely indexes `lower(trim(email))` for non-null emails; identity normalization does not rewrite Gmail plus/dot aliases. Primary and email unique constraints also create indexes.

## Agent instructions

- Read linked table specifications before changing relationships.
- Preserve TIMESTAMPTZ instants, identity IDs and database constraints.
- Update both ends of affected references together. This baseline has no auth migration.
