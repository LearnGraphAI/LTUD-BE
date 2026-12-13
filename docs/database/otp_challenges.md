# Table: otp_challenges

- Physical table: `public.otp_challenges`; source: `docker/init/001_schema.sql`.
- ORM: `app/models/auth.py`; migration: `0002_timestamptz` after reviewed `0001_baseline` stamp.
- All times are TIMESTAMPTZ UTC instants.

| Column | Type | Null | Rule |
| --- | --- | --- | --- |
| challenge_id | TEXT | no | Primary key, random opaque ID |
| email | TEXT | no | Normalized: trim, lowercase |
| purpose | TEXT | no | REGISTER or PASSWORD_RESET |
| user_id | TEXT | yes | FK to [users](users.md); null for registration/dummy |
| otp_digest | TEXT | yes | Keyed HMAC; null for dummy |
| pending_full_name, pending_password_hash | TEXT | yes | Registration only; hash cleared on use/failure |
| pending_university, pending_major | TEXT | yes | Optional registration profile fields, copied to users on verification |
| created_at, expires_at | TIMESTAMPTZ | no | expires_at > created_at |
| failed_attempts | INTEGER | no | 0, nonnegative |
| delivery_status | TEXT | no | PENDING, SENT, FAILED, DUMMY |
| consumed_at, revoked_at | TIMESTAMPTZ | yes | One-time use |

Indexes: `idx_otp_email_purpose` (`email`, `purpose`, `created_at DESC`), `idx_otp_expiry`, `idx_otp_user`, primary key. CHECK constraints enforce purpose, delivery status, normalized email, attempts and expiry ordering.

Outbound FK: `user_id` → [users](users.md).`id` (optional N:1, ON DELETE CASCADE, ON UPDATE NO ACTION). Inbound FK: [password_reset_grants](password_reset_grants.md).`challenge_id` → `challenge_id` (N:1, ON DELETE CASCADE, ON UPDATE NO ACTION).
