# Project Rules

## Baseline

- Backend: Python and Flask; entry point: `run.py`.
- Application factory: `app/__init__.py` (`create_app`).
- Configuration: `config.py`, environment variables loaded via python-dotenv.
- Shared extensions: `app/extensions.py` (SQLAlchemy, Migrate, JWTManager, RedisExtension, Swagger).
- API documentation: Flasgger, Swagger UI at `/apidocs/` by default.
- API prefix: `/api/v1`; baseline endpoint: `GET /api/v1/health`.
- Persistence stack: Flask-SQLAlchemy, Flask-Migrate, Psycopg 3 for PostgreSQL 17; SQLite is Android-local only.
- Validation: Marshmallow is the proposed installed library; verify actual dependencies before use.
- Tests: pytest under `tests/`.
- Client: Android application consuming JSON over HTTP(S).
- The initial eight-table schema is specified; runtime state and additional domain requirements require verification.

## Change discipline

- Inspect `requirements.txt` and current code before relying on an extension or version.
- Preserve the existing factory and Blueprint registration mechanism.
- Prefer existing conventions over introducing new abstractions.
- Keep changes scoped to the requested feature. Do not rewrite working modules for stylistic reasons.
- Do not add dependencies unless necessary; document the reason and update dependency records when approved or required by the task.
- Do not upgrade unrelated dependencies or edit generated files unnecessarily.
- Preserve existing user changes; never reset or discard uncommitted work.
- Do not invent domain requirements, production URLs, database credentials or deployment status.

## Date and time convention

- PostgreSQL absolute timestamps use TIMESTAMPTZ; ORM mappings use DateTime(timezone=True).
- Python domain timestamps are aware UTC datetime objects. Use the shared UTC clock and serialization utility.
- Public API absolute timestamps use ISO 8601 UTC strings with millisecond precision and `Z`; nullable timestamps are null.
- Integer durations and TTLs retain their documented units. JWT NumericDate stays epoch seconds.
- Calendar-based business rules use an explicit timezone; current daily analytics use UTC.

## Code conventions

- Use snake_case for modules, functions and variables; PascalCase for classes; UPPER_CASE for constants.
- Prefer explicit imports, type hints on new service/repository interfaces and small focused functions.
- Use meaningful names; avoid wildcard imports and circular dependencies.
- Use docstrings where contracts or non-obvious behavior need explanation.
- Keep reusable helpers in `app/utils/` only when they have a clear shared purpose.
- Avoid hard-coded environment-specific values in application modules.
- Keep local environment, caches, credentials and local database files out of version control.

## Documentation maintenance

- Maintain agent instructions in English, each file at most 300 lines.
- Update affected rules only when an architectural decision or established convention changes.
- Update API documentation with implementation changes; document schema changes only after confirmation.
- Apply the mandatory JSON response envelope and API response checklist in `docs/api-rules.md` whenever creating or modifying an API.
- If rules conflict with observed implementation, identify the discrepancy and resolve it within the requested scope; do not silently refactor unrelated code.
