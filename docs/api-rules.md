# REST API and Swagger Rules

## Contracts

- Use Flask Blueprints and the existing `/api/v1` prefix; avoid duplicating the prefix within routes.
- Use resource-oriented paths and appropriate HTTP verbs for new endpoints.
- Keep JSON property names consistent with existing contracts; use snake_case for new fields unless a contract requires otherwise.
- Use the response contract below for new and modified REST APIs. Existing endpoints outside task scope may be migrated separately; do not preserve a legacy contract when changing that endpoint.
- Use 200 for successful reads/updates, 201 for creation, and 202 for accepted asynchronous work. Use the applicable 4xx/5xx status for failures; never return 200 for a failed request.
- Never return a body with 204. Never expose stack traces in API responses.

## Validation and serialization

- Validate body, path and query parameters at the HTTP boundary; use existing schemas or Marshmallow where appropriate.
- Reject malformed JSON and invalid input predictably; define required, optional and nullable fields explicitly.
- Do not trust client-provided ownership, roles or server-controlled fields.
- Serialize responses explicitly; never dump ORM internals or password hashes.
- For collection endpoints, introduce bounded pagination when needed and document ordering, filters and limits.
- Use ISO 8601 UTC timestamps with millisecond precision and `Z` for all absolute timestamp contracts. Reject inputs without an explicit timezone and normalize valid offsets to UTC. Keep nullable timestamps as null.

## API Response Standards

### Envelope and shared helpers

- Every REST API response with a JSON body must contain exactly these top-level fields: `success`, `code`, `message`, `data`, `errors`, and `meta`. Do not add, remove, or rename top-level fields.
- Use JSON booleans, `UPPER_SNAKE_CASE` result codes, `snake_case` JSON names, UTF-8 `application/json`, and ISO 8601 UTC timestamps.
- Return `null` for absent values and `[]` for empty collections. `data` must be an object, array, or null; `errors` and `meta` must be objects or null.
- Exceptions are file downloads, streaming responses, Swagger UI, and HTTP responses that have no body by definition (including 204).
- Controllers must return `success_response()` or `error_response()` from `app/utils/response.py`; do not construct response dictionaries or call `jsonify()` in controllers. Success responses set `success=true`, `errors=null`; errors set `success=false`, `data=null`, `meta=null`.
- Services return domain data or raise a suitable domain exception. They must not create Flask responses, call response helpers, or choose HTTP status codes. Routes declare endpoint/method, Swagger, and access decorators, then delegate to controllers.
- Shared response utilities own the envelope; keep module-specific business logic out of `app/utils/`.

### Status and result codes

- Keep HTTP status and `success` consistent. Use 200 (success), 201 (created), 202 (accepted/in progress), 400 (invalid request), 401 (authentication required/invalid), 403 (forbidden), 404 (not found), 405 (method not allowed), 409 (conflict), 415 (unsupported media type), 422 (input validation), 429 (rate limited), 500 (internal error), 502 (upstream error), 503 (unavailable), and 504 (upstream timeout) as applicable.
- Use stable, meaningful `UPPER_SNAKE_CASE` codes. Reuse an existing code for the same meaning; clients must make decisions from status and `code`, not `message`.
- Examples include `SUCCESS`, `CREATED`, `PROCESSING`, `BAD_REQUEST`, `VALIDATION_ERROR`, `INVALID_CREDENTIALS`, `UNAUTHORIZED`, `TOKEN_EXPIRED`, `INVALID_TOKEN`, `FORBIDDEN`, `NOT_FOUND`, `USER_NOT_FOUND`, `EMAIL_ALREADY_EXISTS`, `DATABASE_UNAVAILABLE`, `RATE_LIMIT_EXCEEDED`, `AI_SERVICE_ERROR`, `AI_SERVICE_TIMEOUT`, `INTERNAL_SERVER_ERROR`, and `SERVICE_UNAVAILABLE`.
- Never expose stack traces, SQL, credentials, tokens, password hashes, or other internal details. Log diagnostic details on the backend and return safe messages.

### Validation, pagination, and asynchronous work

- Represent validation errors as a map from field names to arrays of messages, for example `{"email": ["Email is invalid"]}`. Use `VALIDATION_ERROR` and default to HTTP 422 for syntactically valid requests with invalid field values. Malformed request syntax may use 400.
- For paginated collections, put metadata under `meta.pagination` with `page`, `limit`, `total_items`, `total_pages`, `has_next`, and `has_previous`. Pages start at 1; require a positive integer limit, cap its maximum, and validate parameters before querying. Empty results use `data: []`.
- AI endpoints follow the same envelope. For accepted long-running work, return HTTP 202 with code `PROCESSING` and job/status data; do not describe unfinished work as complete. Use background processing only when supported by the existing system.

### Global errors and Swagger

- Normalize Flask HTTP exceptions, unhandled exceptions, SQLAlchemy/database failures, JWT callbacks, request validation failures, and external-service errors through global handlers or the appropriate boundary handler. Preserve meaningful original headers such as `Allow`, `Retry-After`, and `WWW-Authenticate`.
- JWT callbacks must return the same error envelope for missing, invalid, and expired tokens. Do not let a global handler turn a failure into HTTP 200.
- Document actual success and error responses for each endpoint in Flasgger, including all six envelope fields, field nullability/types, status codes, examples, and pagination metadata where relevant. Reuse Swagger 2 schemas via `$ref` when supported by the existing setup. Do not document a legacy `{status, message}` envelope.
- Keep implementation and Swagger synchronized. The six-field contract is binding even when the current implementation or a legacy example differs.

### Agent checklist

- [ ] JSON responses have exactly the six required top-level fields; absent values are null and empty lists are `[]`.
- [ ] Controllers use the shared response helpers; services do not return HTTP responses.
- [ ] Status, result code, validation error map, and pagination metadata are correct where applicable.
- [ ] Swagger matches success and failure responses and documents authentication/parameters.
- [ ] Responses contain no secrets or internal diagnostics; relevant success and failure paths have tests.

## Swagger / Flasgger

- Document every new public endpoint using Flasgger-compatible docstring YAML or the existing documentation mechanism.
- Match the configured specification version; the baseline uses Swagger 2-style `responses.schema`, not OpenAPI 3 syntax.
- Include tags, summary, parameters, request body where applicable, security requirements, response schemas, relevant error codes and safe examples.
- For Swagger 2 JSON requests use `in: body` with a schema; document path/query parameters separately.
- Document Bearer authentication with a Swagger 2 `apiKey` security definition in the Authorization header when JWT-protected endpoints are added. Apply security only to protected operations or override global security for public endpoints.
- Keep example credentials fake; never use real tokens or personal data.
- Verify the generated spec (baseline `/apispec_1.json`) and Swagger UI (`/apidocs/`) when available.
- Do not treat Swagger metadata as runtime validation unless validation is explicitly configured and tested.

## Android interoperability

- Maintain predictable JSON types, nullability, status codes and content types for Retrofit/OkHttp clients.
- Keep URLs configurable on clients; never hard-code LAN IPs into server business logic.
- Android Emulator commonly reaches the development host via `10.0.2.2`; physical devices require a reachable host address.
- Use HTTPS in production. Any cleartext exception must be development-only.
- CORS is a browser concern; do not enable permissive CORS solely for native Android networking.
