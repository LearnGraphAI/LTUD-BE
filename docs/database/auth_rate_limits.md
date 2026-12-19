# Table: auth_rate_limits

- Physical table: `public.auth_rate_limits`; source: `docker/init/001_schema.sql`.
- ORM: `app/models/auth.py`; migration: `0002_timestamptz` after reviewed `0001_baseline` stamp.

| Column | Type | Null | Rule |
| --- | --- | --- | --- |
| bucket_key | TEXT | no | Primary key; scope, identifier and purpose |
| window_start | TIMESTAMPTZ | no | UTC instant |
| attempts | INTEGER | no | 0, nonnegative |
| expires_at | TIMESTAMPTZ | no | UTC instant |

Index: `idx_auth_rate_expiry`. No foreign keys or inbound references. PostgreSQL advisory transaction locks serialize updates to a bucket across workers.

Diagnostic generation and grading use separate hourly buckets keyed by action and authenticated account. Count each admitted request before AI processing. An already stored answer replay consumes no quota.
