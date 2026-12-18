# Backend Agent Instructions

## Scope

These instructions apply to the entire BE repository. All paths are relative to BE root. Follow higher-priority instructions and applicable nested AGENTS.md files. Treat the existing implementation as evidence, not permission to ignore security or explicit requirements.

## Workspace and file location

- Make all repository reads and edits in the existing backend checkout that contains this `AGENTS.md`, `app/`, and `docs/`.
- Do not create or switch to a separate workspace, worktree, checkout, or copied project directory unless the user explicitly asks for it.
- If the active tool workspace points elsewhere, set the command working directory explicitly to the backend checkout root. Use the checkout location supplied by the user or the active workspace context.

## Required reading

Read `docs/project-rules.md` and `docs/architecture-rules.md` before changing code. Read every additional document applicable to the task:

| Task | Required additional files |
| --- | --- |
| Routes, controllers, schemas, API contracts, Swagger | `docs/api-rules.md` |
| Services, repositories, models, persistence, migrations | `docs/database-rules.md`, `docs/database/README.md` |
| Authentication, authorization, secrets, deployment | `docs/security-rules.md` |
| Any implementation or bug fix | `docs/testing-rules.md` |
| Android integration or API compatibility | `docs/api-rules.md`, `docs/security-rules.md` |
| Documentation changes | The affected rule files and `docs/project-rules.md` |

For cross-layer tasks, read all applicable documents. For persistence tasks, read the database index and the Markdown files for all affected tables, including inbound and outbound references. Read `docs/database/_table-template.md` when documenting a new approved table. The template is not an approved schema; never infer tables or relationships from placeholders.

## Execution protocol

1. Inspect relevant source files, tests, configuration and existing contracts before editing.
2. Identify the affected layers and preserve unrelated behavior and user changes.
3. Implement the smallest coherent change consistent with the architecture.
4. Update Swagger, tests and confirmed schema documentation where applicable.
5. Run relevant checks in the existing environment; never claim unexecuted checks passed.
6. Report changed files, verification results, assumptions and unresolved blockers.

## Non-negotiable constraints

- Use Python, Flask, Flask Blueprints, Flasgger and the existing application factory.
- Keep HTTP handling, business logic and persistence separated.
- Do not introduce unrequested frameworks, dependencies, database entities or breaking API changes.
- Never expose secrets or run destructive database operations without explicit authorization.
- Keep every Markdown instruction file under or equal to 300 lines; split by responsibility if needed.
- Write agent-facing documentation in English using actionable instructions, not end-user tutorials.

## API response requirements

- For every new or modified API, follow `docs/api-rules.md`, including its **API Response Standards** and completion checklist.
- Treat the six-field JSON envelope as the required API contract. Update existing endpoints only when they are in scope; do not refactor unrelated APIs as part of another task.

## Date and time convention

- Store absolute instants as PostgreSQL TIMESTAMPTZ and map them with SQLAlchemy DateTime(timezone=True).
- Use timezone-aware UTC Python datetime values and `utc_now()` from `app/utils/datetime_utils.py`.
- Serialize public absolute timestamps with `iso_utc()` as ISO 8601 UTC, millisecond precision and `Z`; preserve nullable values as JSON null.
- Parse incoming timestamps with explicit timezone and normalize to UTC; reject naive values.
- Keep durations, TTLs and countdowns as integers with explicit units. JWT NumericDate claims remain epoch seconds.
- Use an explicit timezone for calendar-based rules; existing daily analytics use UTC.
- Keep schema, ORM, Swagger, API contracts and tests synchronized. Do not add epoch-millisecond domain timestamps.

## Logging requirements

- Use the shared Python logging configuration in `app/utils/logging_config.py`; do not create module-specific handlers or formats.
- Configure logging centrally through `create_app()`. API request outcomes are recorded by the shared request hooks; do not add duplicate per-route request logs.
- Use the shared logger from routes, controllers, services, repositories and utilities for useful diagnostic events.
- Never use `print()` for business debugging. Logs are terminal-only through `StreamHandler`; do not write logs to files or databases.
- Never log passwords or hashes, OTPs, tokens, authorization headers, keys, SMTP passwords, database credentials, request/response bodies, or unmasked personal information.
- Do not silently ignore exceptions. Log unexpected exceptions with the shared logger while returning safe API errors without stack traces or internal configuration.
- Preserve the shared timestamp, level, module and request ID format; do not add custom logging formats or handlers.
