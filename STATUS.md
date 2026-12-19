# Backend implementation status

Implemented: health, guest user CRUD with auth bypass prevention, and the ten email/password auth routes documented in [API contract](docs/project/API_CONTRACT.md). Auth uses Gmail SMTP as transport, persistent OTP challenges, one-time reset grants, persistent rate buckets and JWT session families. Google Sign-In, linking, SMS and login OTP are not implemented.

New, empty PostgreSQL volumes use `docker/init/001_schema.sql`, including the matching Alembic revision. For an existing database, preserve the volume and follow the [upgrade instructions](README.md#nâng-cấp-database-hiện-có).

Configuration still requires independent strong `SECRET_KEY`, `JWT_SECRET_KEY`, `OTP_HMAC_KEY`, and sender Gmail App Password. Live Gmail delivery is not exercised by automated tests. See README for initialization and smoke test commands.
