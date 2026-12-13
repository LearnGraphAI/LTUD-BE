# Table: password_reset_grants

- Physical table: `public.password_reset_grants`; source: `docker/init/001_schema.sql`.
- ORM: `app/models/auth.py`; migration: `0002_timestamptz` after reviewed `0001_baseline` stamp.

| Column | Type | Null | Rule |
| --- | --- | --- | --- |
| token_digest | TEXT | no | Primary key; SHA-256 digest of a 256-bit random token |
| user_id | TEXT | no | FK to [users](users.md) |
| challenge_id | TEXT | no | Unique FK to [otp_challenges](otp_challenges.md) |
| auth_version | INTEGER | no | Must match user at reset |
| expires_at | TIMESTAMPTZ | no | UTC instant |
| consumed_at, revoked_at | TIMESTAMPTZ | yes | One-time use |

Indexes: primary key, unique `challenge_id`, `idx_reset_grants_user`, `idx_reset_grants_expiry`.

Outbound FKs: `user_id` → [users](users.md).`id` and `challenge_id` → [otp_challenges](otp_challenges.md).`challenge_id`; both N:1, ON DELETE CASCADE, ON UPDATE NO ACTION. Inbound: none.
