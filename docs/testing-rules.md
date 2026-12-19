# Testing and Verification Rules

## Required coverage

- Use pytest and Flask test clients; keep tests under `tests/`.
- Add or update regression tests for changed behavior.
- Test successful requests, relevant validation failures, missing resources and conflicts when applicable.
- For protected endpoints, test unauthenticated, forbidden and authorized cases, including cross-owner access.
- Test service business rules independently where meaningful; isolate persistence with test repositories or disposable databases as appropriate.
- Verify transaction rollback and database constraints for relevant persistence changes.
- Preserve the baseline health test and response contract unless explicitly changed.

## Isolation

- Inspect existing test fixtures before creating new ones.
- Apply test-specific configuration before extension initialization; adapt the factory to accept overrides when necessary.
- Never use production or shared development databases for destructive tests.
- Use isolated temporary databases and synthetic data; clean up test state.
- Use SQLite for fast tests where appropriate. Verify PostgreSQL migrations, row locks and concurrent preview admission on an isolated PostgreSQL instance.
- Avoid real network calls in unit tests; mock external boundaries.

## Verification commands

Run from BE root with the existing virtual environment or equivalent interpreter:

```sh
python -m pytest -v
python -m flask --app run:app routes
```

Use targeted pytest paths during development. For API changes, also inspect the generated Swagger JSON and exercise the endpoint via the Flask test client or Swagger UI when available.

For approved persistence changes, inspect migration files and verify upgrade behavior against an isolated database. Never assume migration commands are harmless in an unknown environment.

## Completion criteria

- Changed modules import successfully and relevant routes are registered.
- Tests cover changed behavior and relevant failure paths.
- Swagger schemas match actual requests and responses.
- Confirmed database changes are represented in models, migrations and schema documentation.
- No unrelated modifications, exposed secrets or generated local artifacts are included.
- Report actual commands executed, pass/fail results and any skipped checks with reasons. Do not claim that unexecuted checks passed.
