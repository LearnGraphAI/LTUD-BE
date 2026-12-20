# Implemented REST API Contract (Android handoff)

Base path: `/api/v1`. JSON bodies require `Content-Type: application/json`. Every REST JSON response has exactly `success`, `code`, `message`, `data`, `errors`, `meta`. Success uses `errors: null`; failure uses `data: null, meta: null`. Absent values are `null`; empty collections are `[]`. Validation errors map field names to message arrays, such as `{"email":["Not a valid email address."]}`. Auth success and service error responses set `Cache-Control: no-store`; validation errors and JWT callbacks do not consistently set it. Throttling sets `Retry-After` in seconds when known. Values below are illustrative placeholders, never actual credentials. Swagger UI lives at `/apidocs/` and its JSON at `/apispec_1.json`; these are outside the REST prefix.

## Date and time contract for Android

All absolute timestamps in public responses are ISO 8601 UTC strings with exactly three fractional digits and `Z`, for example `"2023-11-14T22:13:20.000Z"`. Nullable timestamps are JSON `null`. The client should parse them as instants, not local calendar times. The affected fields are:

| Endpoints | Response fields |
| --- | --- |
| `/users`, `/users/{id}`, `/users/me`, `/auth/register/verify`, `/auth/login`, `/auth/me` | `created_at` in each user object |
| `/subjects`, `/subjects/{id}` | `created_at`, `updated_at` |
| `/flashcards`, `/reviews/due`, `/reviews/{id}/submit` | `last_reviewed_at`, `next_review_at`, `created_at`, `updated_at` in flashcard objects; review summary `next_review_at` |
| `/subjects/{subject_id}/study-sessions` | `created_at` and `completed_at` in each session |
| Extract and resume preview | `expires_at` |
| Preview lists, scan detail and graph reads/commits | `created_at`, nullable `expires_at` and `confirmed_at` on scans where present. Concept notes include `created_at`. Nodes also have nullable `last_reviewed_at` and `next_review_at`. |
| `/subjects/{subject_id}/summary` | `summary_updated_at` |
| `/search` | `created_at` in each document result |

There are no public timestamp request parameters in the current implementation. `expires_in`, `refresh_expires_in`, `resend_after`, `Retry-After`, `interval_days` and durations remain integers in their documented units. JWT `iat`, `exp` and `nbf` remain epoch seconds.

`user`: `id` string, `full_name` string, `email` string or null, `avatar_url` string or null, `university` string or null, `major` string or null, `auth_provider` string (`EMAIL` or `GUEST`), `created_at` ISO 8601 UTC string with milliseconds and `Z` suffix. No hash, verification time or revocation state is serialized.

All `expires_in`, `refresh_expires_in`, `resend_after` and `Retry-After` values are integer **seconds**. Email identity: trim and lowercase; no Gmail plus/dot alias rewriting. Passwords: 8–128 Unicode characters, at most 1024 UTF-8 bytes, spaces allowed and never normalized. OTP: JSON string of exactly six ASCII digits, including leading zero. Unknown request properties yield `VALIDATION_ERROR`.

## Public routes

| Method and route | Required JSON | HTTP result | Success data |
| --- | --- | --- | --- |
| POST `/auth/register` | `full_name`, `email`, `password`; optional `university`, `major` | 202 `OTP_SENT` | `challenge_id`, `expires_in`, `resend_after` |
| POST `/auth/register/verify` | `challenge_id`, `otp` | 201 `REGISTER_SUCCESS` | `user` |
| POST `/auth/otp/resend` | `challenge_id` | 202 `OTP_SENT` | new `challenge_id`, `expires_in`, `resend_after` |
| POST `/auth/login` | `email`, `password` | 200 `LOGIN_SUCCESS` | `user`, `access_token`, `refresh_token`, `token_type`, `expires_in`, `refresh_expires_in` |
| POST `/auth/password/forgot` | `email` | 202 `PASSWORD_RESET_REQUESTED` or 404 `USER_NOT_FOUND` | `challenge_id`, `expires_in`, `resend_after` |
| POST `/auth/password/verify` | `challenge_id`, `otp` | 200 `OTP_VERIFIED` | `reset_token`, `expires_in` |
| POST `/auth/password/reset` | `reset_token`, `new_password` | 200 `PASSWORD_RESET_SUCCESS` | null |

Registration request fields: `full_name` is a required nonblank string of at most 255 characters; `email` is a required valid email string, trimmed/lowercased and at most 320 characters; `password` is a required string of 8–128 characters and at most 1024 UTF-8 bytes. `university` and `major` are optional strings or `null`, each at most 255 characters after trimming. Missing, `null`, empty and whitespace-only values become `null`; Unicode including Vietnamese is accepted. Other types and unknown fields return 422 `VALIDATION_ERROR` with field-name arrays under `errors`.

Example registration request and response:

```json
{"full_name":"Nguyen Van A","email":"student@example.com","password":"Example123","university":"PTIT","major":"Information Technology"}
```
```json
{"success":true,"code":"OTP_SENT","message":"Otp sent","data":{"challenge_id":"opaque-challenge","expires_in":300,"resend_after":60},"errors":null,"meta":null}
```

Registration verify request: `{"challenge_id":"opaque-challenge","otp":"012345"}`. Response: `{"success":true,"code":"REGISTER_SUCCESS","message":"Register success","data":{"user":{"id":"uuid-text","full_name":"Nguyen Van A","email":"student@example.com","avatar_url":null,"university":"PTIT","major":"Information Technology","auth_provider":"EMAIL","created_at":"2023-11-14T22:13:20.000Z"}},"errors":null,"meta":null}`. No account or JWT exists before OTP verification; verification does not log in. The server saves university and major in the initial OTP challenge and copies them to the user only after successful verification. Do not send registration fields in the verification request; extra fields produce 422 `VALIDATION_ERROR`.

Resend request: `{"challenge_id":"opaque-challenge"}`. Response is the same `OTP_SENT` envelope as registration, with a **new** `challenge_id`. Replace the saved ID. The predecessor is unusable after successful delivery. For registration, the new challenge retains email, full name, password hash, university and major; Android sends only the challenge ID. Password recovery resend remains separate and has no registration fields.

Login request: `{"email":"student@example.com","password":"Example123"}`. Response: `{"success":true,"code":"LOGIN_SUCCESS","message":"Login success","data":{"user":{"id":"uuid-text","full_name":"Nguyen Van A","email":"student@example.com","avatar_url":null,"university":"PTIT","major":"Information Technology","auth_provider":"EMAIL","created_at":"2023-11-14T22:13:20.000Z"},"access_token":"access-jwt","refresh_token":"refresh-jwt","token_type":"Bearer","expires_in":900,"refresh_expires_in":604800},"errors":null,"meta":null}`. Login failures for absent, guest, unsupported, unverified and wrong-password accounts share `INVALID_CREDENTIALS`.

Forgot request: `{"email":"student@example.com"}`. When the address belongs to a verified EMAIL account with a password, the response is `{"success":true,"code":"PASSWORD_RESET_REQUESTED","message":"Password recovery requested","data":{"challenge_id":"opaque-challenge","expires_in":300,"resend_after":60},"errors":null,"meta":null}`. Otherwise the endpoint returns 404 `USER_NOT_FOUND` with null `data` and creates no challenge.

Recovery verify request: `{"challenge_id":"opaque-challenge","otp":"012345"}`. Response: `{"success":true,"code":"OTP_VERIFIED","message":"Otp verified","data":{"reset_token":"opaque-reset-token","expires_in":600},"errors":null,"meta":null}`. Keep the reset token only until reset succeeds or expires.

Reset request: `{"reset_token":"opaque-reset-token","new_password":"another long password"}`. Response: `{"success":true,"code":"PASSWORD_RESET_SUCCESS","message":"Password reset success","data":null,"errors":null,"meta":null}`. Old sessions are revoked. Navigate to login; no JWT is returned.

## Protected routes and token handling

Use `Authorization: Bearer <access_token>` for `GET /auth/me`, `POST /auth/logout`, `GET /users/me`, and `PUT /users/me`. Use `Authorization: Bearer <refresh_token>` **only** for `POST /auth/refresh`.

| Method and route | Success | Data |
| --- | --- | --- |
| POST `/auth/refresh` | 200 `TOKEN_REFRESHED` | New `access_token`, `refresh_token`, `token_type: "Bearer"`, `expires_in`, `refresh_expires_in` |
| POST `/auth/logout` | 200 `LOGOUT_SUCCESS` | null |
| GET `/auth/me` | 200 `SUCCESS` | `user` |
| GET `/users/me` | 200 `SUCCESS` | Safe `user` object (`id`, `full_name`, `email`, `avatar_url`, `university`, `major`, `auth_provider`, `created_at`) |
| PUT `/users/me` | 200 `SUCCESS` | Updated safe `user` object (`full_name`, `avatar_url`, `university`, `major` writable) |

Refresh response example: `{"success":true,"code":"TOKEN_REFRESHED","message":"Token refreshed","data":{"access_token":"new-access-jwt","refresh_token":"new-refresh-jwt","token_type":"Bearer","expires_in":900,"refresh_expires_in":604800},"errors":null,"meta":null}`. Save both new tokens atomically; reuse of the previous refresh token revokes the whole session family. Logout revokes that family, including outstanding access/refresh tokens. `/auth/me` response: `{"success":true,"code":"SUCCESS","message":"Success","data":{"user":{"id":"uuid-text","full_name":"Nguyen Van A","email":"student@example.com","avatar_url":null,"university":"PTIT","major":"Information Technology","auth_provider":"EMAIL","created_at":"2023-11-14T22:13:20.000Z"}},"errors":null,"meta":null}`. `/users/me` `GET`/`PUT` response returns the safe user object directly in `data`: `{"success":true,"code":"SUCCESS","message":"Request successful","data":{"id":"uuid-text","full_name":"Nguyen Van A","email":"student@example.com","avatar_url":null,"university":"PTIT","major":"Information Technology","auth_provider":"EMAIL","created_at":"2023-11-14T22:13:20.000Z"},"errors":null,"meta":null}`. `PUT /users/me` accepts `full_name` (nonblank, 1–255 chars), `avatar_url` (nullable `http`/`https` URL, max 2048 chars), `university` (nullable, max 255 chars), and `major` (nullable, max 255 chars); at least one writable field is required and unknown/read-only fields (`email`, `id`, `auth_provider`, `created_at`) return 422 `VALIDATION_ERROR`. Logout response: `{"success":true,"code":"LOGOUT_SUCCESS","message":"Logout success","data":null,"errors":null,"meta":null}`.

## Errors and limits

| HTTP | Code | Meaning |
| --- | --- | --- |
| 400 | `INVALID_REQUEST` | Malformed or non-JSON object request |
| 422 | `VALIDATION_ERROR` | Missing, invalid or extra field |
| 409 | `EMAIL_ALREADY_EXISTS` | Register or final verification conflict |
| 404 | `USER_NOT_FOUND` | Email has no verified password account for recovery |
| 401 | `INVALID_CREDENTIALS` | Generic login failure |
| 400 | `OTP_INVALID`, `OTP_EXPIRED`, `OTP_ALREADY_USED` | Challenge unusable, expired or consumed |
| 429 | `OTP_ATTEMPTS_EXCEEDED`, `RATE_LIMITED` | OTP attempts exhausted or request limit |
| 400 | `RESET_TOKEN_INVALID` | Reset grant invalid, expired or consumed |
| 401 | `UNAUTHORIZED`, `TOKEN_EXPIRED`, `TOKEN_REVOKED` | JWT missing/invalid, expired or revoked |
| 503 | `EMAIL_SERVICE_UNAVAILABLE`, `DATABASE_UNAVAILABLE`, `SERVICE_UNAVAILABLE` | Mail, database or secret configuration unavailable |
| 500 | `INTERNAL_ERROR` | Sanitized unexpected error |

Error example: `{"success":false,"code":"OTP_INVALID","message":"Otp invalid","data":null,"errors":null,"meta":null}`. Default OTP lifetime 300 seconds; resend cooldown 60 seconds; 5 failed attempts per challenge; 5 OTP requests per email/purpose/hour and 30 per IP/purpose/hour; 20 verifications per email/purpose/hour and 100 per IP/purpose/hour; 10 failed logins per email/15 minutes and 50 per IP/15 minutes. These limits and token durations are server configurable. Registration and password recovery expose account availability. Password recovery applies its per-email and per-IP request limits before looking up the account.

## Android screen flow

1. `RegisterActivity`: submit full name, email, password, university and major in the initial registration request; save `challenge_id`, show OTP, verify using only challenge ID and OTP, then open `LoginActivity`.
2. `LoginActivity`: submit credentials, securely save both JWTs, enter the authenticated main screen.
3. `ForgotPasswordActivity`: submit email and show the email field error on `USER_NOT_FOUND`. On success, verify OTP, hold the reset token briefly, reset, then return to login.
4. OTP screen: on resend use the new server challenge ID and `resend_after`; never generate or validate OTP locally.
5. Session: send access JWT to protected routes, rotate both tokens together on refresh, clear local session after unrecoverable auth failure or logout. Keep guest state separate. Do not log passwords, OTPs or tokens or save tokens in plaintext preferences.

Legacy `/users` still creates unauthenticated guest records using client `id` and `full_name`. It rejects `email` and `auth_provider` on create and `email` on patch. Listing shows guests only; registered user reads/mutations require that account's access JWT. Guest IDs are client supplied and have no remote ownership guarantee; the Android app must not treat them as authenticated accounts. Google Sign-In and linking are not implemented.

## Shared response shapes

`SafeUser` has `id`, `full_name`, `email`, `avatar_url`, `university`, `major`, `auth_provider`, `created_at`. IDs and text fields are strings; `email`, `avatar_url`, `university`, `major` may be null. `auth_provider` is `EMAIL` or `GUEST`. No hash, OTP or session state is returned.

`Subject` has `id` (integer), `user_id` (string), `name` (string), `code` and `description` (string or null), `color_hex` (string), `coverage_percent`, `document_count`, `gap_count` (integers), `created_at`, `updated_at` (UTC timestamps). The counts are computed for the response.

`Flashcard` has `id`, `subject_id` (integers), `user_id` (string), `node_id` (integer or null), `subject_name`, nullable `node_title`, `source_type` (LEGACY, MANUAL, BATCH or AUTO_GRAPH), `front`, `back` (strings), `difficulty` (1–3), `is_suspended` (boolean), `repetitions`, `interval_days`, `lapses` (integers), `ease_factor` (number), `last_reviewed_at` (timestamp or null), `next_review_at`, `created_at`, `updated_at` (UTC timestamps).

For paginated responses, `meta.pagination` contains `page`, `limit`, `total_items`, `total_pages` (integers), `has_next`, `has_previous` (booleans). Pages start at 1; an empty result has `data: []` and `total_pages: 0` except legacy `GET /users`, whose current page calculation is documented below.

## Health endpoints (public)

| Method and path | Success `data` | Failure |
| --- | --- | --- |
| GET `/health` | 200 `SUCCESS`: `{status: "healthy", version: string}` | Global 5xx envelope if unexpected failure |
| GET `/health/database` | 200 `SUCCESS`: `{connected: true}` | 503 `DATABASE_UNAVAILABLE` |
| GET `/health/redis` | 200 `SUCCESS`: `{connected: true}` | 503 `REDIS_UNAVAILABLE` |

These endpoints need no JWT and perform no writes. Database and Redis health checks report connection availability; `GET /health` reports Flask process health.

## Guest and profile endpoints

| Method and path | Auth | Request | Success `data` | Common failures |
| --- | --- | --- | --- | --- |
| GET `/users` | Public | `page` positive integer, default 1; `limit` 1–100, default 20 | 200 `SUCCESS`: guest `SafeUser[]`, `meta.pagination` | 422 `VALIDATION_ERROR` |
| POST `/users` | Public | JSON `id`, `full_name` required strings (1–255 chars); optional nullable `avatar_url`, `university`, `major` strings | 201 `CREATED`: guest `SafeUser` | 400 `BAD_REQUEST`, 422 `VALIDATION_ERROR`, 409 `USER_ALREADY_EXISTS` |
| GET `/users/{user_id}` | Guest public; EMAIL owner requires access JWT | `user_id` string path | 200 `SUCCESS`: `SafeUser` | 401 `UNAUTHORIZED`, 403 `FORBIDDEN`, 404 `USER_NOT_FOUND` |
| PATCH `/users/{user_id}` | Guest public; EMAIL owner requires access JWT | At least one of `full_name`, `avatar_url`, `university`, `major`; nullable except `full_name` | 200 `SUCCESS`: updated `SafeUser` | 400 `BAD_REQUEST`, 401, 403, 404, 422 |
| DELETE `/users/{user_id}` | Guest public; EMAIL owner requires access JWT | None | 200 `SUCCESS`: null | 401, 403, 404 |
| GET `/users/me` | Access JWT for verified EMAIL account | None | 200 `SUCCESS`: `SafeUser` directly | 401 `UNAUTHORIZED` or `TOKEN_REVOKED` |
| PUT `/users/me` | Access JWT for verified EMAIL account | At least one of `full_name`, `avatar_url`, `university`, `major` | 200 `SUCCESS`: updated `SafeUser` directly | 400 `INVALID_REQUEST`, 401, 422 `VALIDATION_ERROR` |

Guest creation accepts a client-supplied ID; list results include guests only and sort by `created_at DESC`, then `id ASC`. `GET /users` reports `total_pages = ceil(total_items / limit)`; the empty case is 0. `POST /users` and `PATCH /users/{user_id}` reject unknown/read-only fields. Guest IDs have no ownership proof, so guest access must not be treated as account authentication. `PUT /users/me` trims text; `full_name` must be nonblank and at most 255 characters, `avatar_url` must be a nullable HTTP(S) URL of at most 2048 characters, and `university`/`major` are nullable strings of at most 255 characters. Blank optional values become null.

## Subjects (access JWT; owner only)

| Method and path | Request | Success `data` | Common failures |
| --- | --- | --- | --- |
| GET `/subjects` | `page` ≥1 default 1, `limit` 1–100 default 20; optional `search` up to 100 chars; `sort` default `updated_at_desc` | 200 `SUCCESS`: `Subject[]`; `meta.pagination` and `meta.summary` | 401, 422 `VALIDATION_ERROR` |
| GET `/subjects/{subject_id}` | Positive integer path | 200 `SUCCESS`: `Subject` | 401, 403 `FORBIDDEN`, 404 `SUBJECT_NOT_FOUND` |
| POST `/subjects` | JSON `name` required; optional `code`, `description`, `color_hex`, `coverage_percent` | 201 `CREATED`: `Subject` | 400 `INVALID_REQUEST`, 401, 422 |
| PUT `/subjects/{subject_id}` | At least one writable subject field | 200 `SUCCESS`: updated `Subject` | 400, 401, 403, 404, 422 |
| DELETE `/subjects/{subject_id}` | None | 200 `SUCCESS`: null | 401, 403, 404 |

`sort` accepts `updated_at_desc`, `updated_at_asc`, `name_asc`, `name_desc`, `coverage_desc`. Search matches name or code case-insensitively; `%` and `_` are treated literally. `meta.summary` has integer `total_subjects`, `total_documents`, `total_gaps` and numeric `average_coverage_percent`. `name` is 1–255 nonblank characters; `code` is nullable ≤64; `description` nullable ≤2000; `color_hex` matches `#RRGGBB` (default `#4F46E5`); `coverage_percent` is an integer 0–100 (default 0). `user_id`, counts and timestamps are server controlled. Unknown fields return 422.

`GET /subjects/{subject_id}/study-sessions` defaults to `status=COMPLETED` ordered by completion time and ID descending. Use `status=IN_PROGRESS` to resume unfinished sessions ordered by creation time and ID descending. Optional `page` starts at 1 and `limit` defaults to 100 with a maximum of 100. The six-field envelope has `data.sessions[]` with `id`, `subject_id`, `duration_minutes`, `created_at` and nullable `completed_at`. Times use ISO UTC. Empty history returns `sessions: []` with standard `meta.pagination`. Owner JWT required. Invalid pagination or status returns 422.

See [AI Micro-session](MICRO_SESSION.md) for lessons and reassessment and [Socratic AI Tutor](AI_TUTOR.md) for `/tutor/conversations`, message history and grounded replies.
- POST `/subjects/{subject_id}/study-sessions` creates a lesson for the current path.
- GET `/study-sessions/{session_id}` resumes or reviews a saved lesson.
- PATCH `/study-sessions/{session_id}/progress` submits `step_index`, `drill_index` (defaults to 0) and `user_answer` (A–D). Pass all drills in sequence.
- POST `/study-sessions/{session_id}/complete` records completion after all drills pass.
- POST `/study-sessions/{session_id}/reassess` generates or resumes linked diagnostic quizzes.

## Document scans and knowledge graph (access JWT, subject owner only)

Create a subject first. Extraction synchronously saves a draft with Markdown, nodes, edges and any document summary. Only commit merges it into the subject graph.

Nested validation errors use dotted field names such as `existing_nodes.0.title` and arrays of messages. Use `Authorization: Bearer <access_token>`. Invalid credentials return 401. Cross-owner access returns 403 `FORBIDDEN`. Missing resources return 404 `SUBJECT_NOT_FOUND` or `SCAN_NOT_FOUND`. All operations can return 503 `DATABASE_UNAVAILABLE`. AI failures include 502 `AI_SERVICE_ERROR`, 503 `SERVICE_UNAVAILABLE` or `AI_SERVICE_ERROR` and 504 `AI_SERVICE_TIMEOUT`.

| Method and path | Purpose and request | Success `data` | Common failures |
| --- | --- | --- | --- |
| POST `/subjects/{subject_id}/scans/presign-upload` | Create a `PENDING` scan; JSON `document_title`, `mime_type`, `file_size_bytes` required, nullable `filename` optional | 201 `CREATED`: `scan_id`, `storage_key`, `upload_url`, `upload_method: "PUT"`, `upload_headers: {"Content-Type": mime_type}`, `expires_in` (seconds) | 400 `INVALID_REQUEST`, 401, 403, 404 `SUBJECT_NOT_FOUND`, 409 `PREVIEW_LIMIT_REACHED`, 413 `IMAGE_TOO_LARGE`/`FILE_TOO_LARGE`, 422 `VALIDATION_ERROR`, 502 `STORAGE_ERROR`, 503 `SERVICE_UNAVAILABLE` |
| POST `/ai/documents/extract-graph` | Extract graph from an uploaded image or PDF scan; JSON `subject_id`, `scan_id` required, optional `existing_nodes` | 200 `SUCCESS`: `ExtractedGraph` plus `scan_id`, temporary `file_url` | 400 `INVALID_REQUEST`/`BAD_REQUEST`/`FILE_NOT_UPLOADED`/`EMPTY_FILE`, 401, 403, 404 `SUBJECT_NOT_FOUND`/`SCAN_NOT_FOUND`, 409 `SCAN_FAILED`/`PREVIEW_LIMIT_REACHED`/`SCAN_STATE_CHANGED`, 410 `SCAN_EXPIRED`, 413, 422 `VALIDATION_ERROR`/`NO_CONCEPTS`/`UNREADABLE_DOCUMENT`, 502 `AI_SERVICE_ERROR`/`STORAGE_ERROR`, 503, 504 `AI_SERVICE_TIMEOUT` |
| POST `/ai/documents/extract-graph-pdf` | Same request and response as extraction, but requires a PDF scan | 200 `SUCCESS`: `ExtractedPdfGraph` plus `scan_id`, temporary `file_url` | Same extraction failures; non-PDF scan returns 422 `VALIDATION_ERROR` |
| GET `/scans/previews` | List active previews across the current user's subjects | 200 `SUCCESS`: `previews`, `total` | 401 |
| GET `/subjects/{subject_id}/scans/previews` | List active previews in one subject | 200 `SUCCESS`: `previews` | 401, 403, 404 |
| GET `/subjects/{subject_id}/scans/{scan_id}/preview` | Resume a saved preview | 200 `SUCCESS`: saved extraction with a new signed URL | 401, 403, 404, 409 `SCAN_FAILED`/`SCAN_NOT_IN_PREVIEW`, 410 `SCAN_EXPIRED`, 502 `STORAGE_ERROR`, 503 `SERVICE_UNAVAILABLE` |
| GET `/subjects/{subject_id}/scans/{scan_id}/summary` | Read or generate a completed scan's summary | 200 `SUCCESS` with `scan_id`, `document_summary`, `cached` | 401, 403, 404, 409 `SCAN_NOT_COMPLETED`/`SUMMARY_SOURCE_CHANGED`, 422 `SUMMARY_SOURCE_EMPTY`/`VALIDATION_ERROR`, 502, 503, 504 |
| GET `/subjects/{subject_id}/summary` | Read or rebuild the subject summary | 200 `SUCCESS` with `subject_id`, `subject_summary`, `summary_updated_at`, `cached` | 401, 403, 404, 409 `SUMMARY_SOURCE_CHANGED`, 422 `NO_COMPLETED_DOCUMENTS`/`SUMMARY_SOURCE_EMPTY`/`VALIDATION_ERROR`, 502, 503, 504 |
| POST `/subjects/{subject_id}/graph/commit` | Confirm a saved preview with JSON `{"scan_id":7}` | 200 `SUCCESS`: `subject`, `scan`, `nodes`, `edges`, `stats`, `warnings`, `flashcard_generation` | 400 `INVALID_REQUEST`, 401, 403, 404 `SUBJECT_NOT_FOUND`/`SCAN_NOT_FOUND`, 409 `SCAN_FAILED`/`SCAN_NOT_IN_PREVIEW`, 410 `SCAN_EXPIRED`, 422 `VALIDATION_ERROR`, 503 `DATABASE_UNAVAILABLE` |
| GET `/subjects/{subject_id}/graph` | Load the saved graph and scan list | 200 `SUCCESS`: `subject`, `nodes`, `edges`, `scans` | 401, 403, 404 `SUBJECT_NOT_FOUND` |
| GET `/subjects/{subject_id}/scans/{scan_id}` | Load scan details, including `extracted_markdown` | 200 `SUCCESS`: `Scan` with `concepts` and nullable `file_url` | 401, 403, 404 `SUBJECT_NOT_FOUND`/`SCAN_NOT_FOUND`, 410 `SCAN_EXPIRED` |
| PATCH `/subjects/{subject_id}/scans/{scan_id}` | Rename a completed image or PDF. Send only `document_title` (1–255 characters, nonblank after trimming). | 200 `SUCCESS`: `id`, `subject_id`, `title` | 400 `INVALID_REQUEST`, 401, 403, 404 `SUBJECT_NOT_FOUND`/`SCAN_NOT_FOUND`, 409 `SCAN_NOT_COMPLETED`, 422 `VALIDATION_ERROR`, 503 `DATABASE_UNAVAILABLE` |
| DELETE `/subjects/{subject_id}/scans/{scan_id}` | Delete the scan and queue R2 object deletion | 200 `SUCCESS`: null | 401, 403, 404 `SUBJECT_NOT_FOUND`/`SCAN_NOT_FOUND` |
| POST `/ai/graph/layout` | Ask AI to recompute graph positions without saving them | 200 `SUCCESS`: `nodes`, `edges`, `warnings` | 400 `INVALID_REQUEST`, 401, 422, 502, 503, 504 |

Upload flow: after presign, send raw file bytes directly to `upload_url` with HTTP `PUT` and exactly the returned `Content-Type` header; this R2 request does not use the Flask bearer JWT. The presign response does not upload the file. The upload URL expires after `expires_in` seconds (default 300). Allowed MIME values are `image/jpeg`, `image/jpg` (normalized to `image/jpeg`), `image/png`, `image/webp`, and `application/pdf`; default maximum sizes are 5 MiB for images and 20 MiB for PDFs. `document_title` is 1–255 characters; optional `filename` is nullable and at most 255 characters; `file_size_bytes` is positive. Call extraction only after PUT succeeds; the backend checks the R2 object and actual size. Extraction routes automatically use the PDF AI pipeline for PDF scans; `/extract-graph-pdf` explicitly rejects non-PDF scans. The AI service URL/key are server configuration and must not be sent by Android.

Extraction request example: `{"subject_id":1,"scan_id":7}`. `existing_nodes` may contain up to 500 objects with nonblank `canonical_key` (max 128) and `title` (max 255). The backend adds stored nodes of the subject to that list, deduplicated by `canonical_key`, and forwards at most 500. `ExtractedGraph` contains `extracted_markdown`, `ocr_engine_used`, `used_vision_fallback`, `nodes`, `edges`, `warnings`. `ExtractedPdfGraph` instead contains `total_pages`, `pages_processed`, `vision_fallback_pages`, `ocr_engines_used`, `extracted_markdown`, `nodes`, `edges`, `warnings`. Both responses and the resume endpoint include `scan_id`, `subject_id`, `document_title`, `status` (`PREVIEW`), `expires_at`, nullable `file_url` and nullable `document_summary`. OCR diagnostics depend on the source. The signed URL cannot outlive the preview.

Both preview lists contain unexpired `PREVIEW` rows ordered by `expires_at` descending, then `id` descending. The global list returns `id`, `subject_id`, `subject_name`, `title`, `mime_type`, `status`, `created_at` and `expires_at` per row. Its `total` counts visible rows only. The per-subject list returns `Scan` metadata with `file_url: null`. Empty lists use `previews: []`. Neither list is paginated.

After checking the R2 object, the server reserves one of five slots per user across subjects and sets `PROCESSING`. Success saves a `PREVIEW` for 24 hours. Repeating extraction returns the saved preview with a fresh signed URL and the original deadline. Confirmation, cancellation, expiry or failure frees the slot.

If extraction fails after processing starts, the scan becomes `FAILED`. Both extraction routes and graph commit reject this ID with HTTP 409 `SCAN_FAILED`. Request a new presigned upload and PUT the file again. Failed scans can be deleted manually. Daily cleanup runs at 00:00 UTC+7 for expired drafts.

Each extracted node has `canonical_key`, `title`, `summary`, nullable `formula_latex`, nullable `category`, integer `level`, `tier` (`PRIMARY`, `SECONDARY`, `MUTED`), `suggested_radius_dp`, and normalized `pos_x`, `pos_y`, `pos_z` in [0, 1]. Each edge has `source_canonical_key`, `target_canonical_key`, `relation_type` (`PREREQUISITE`, `PART_OF`, `RELATED`) and `weight` in [0, 1]. `PREREQUISITE` points from prerequisite to dependent concept. The server merges the saved preview once when the client confirms its ID. Sending nodes with an active preview returns HTTP 422. Full graph payloads remain supported for legacy manual snapshots without expiry or confirmation timestamps.

Existing nodes match by normalized `canonical_key`; commit updates their title/summary/formula and preserves mastery, while new nodes start `UNEXPLORED` with score 0. Existing edge weights take the maximum; self-loops, orphan edges and prerequisite cycles are skipped with `warnings`. If the AI layout service is configured and `recompute_layout=true`, commit attempts warm-start layout; its failure produces a warning and retains existing positions. Commit marks the scan `COMPLETED`. `stats` reports `nodes_created`, `nodes_updated`, `edges_created`, `total_nodes`, `total_edges`.

Saved `Scan` has `id`, `subject_id`, `title`, `storage_key`, nullable `file_url`, `mime_type`, nullable `file_size_bytes`, nullable `original_filename`, `status` (`PENDING`, `PROCESSING`, `PREVIEW`, `COMPLETED`, `FAILED`), `created_at`, nullable `expires_at` and nullable `confirmed_at`. Commit clears `expires_at` and sets `confirmed_at`. Older completed scans may have no confirmation time. Detail and commit include nullable `extracted_markdown` and `document_summary`. Detail adds `concepts[]` with `node_id`, `source_summary`, nullable `source_formula_latex` and `created_at`. Each saved node identifies its primary source via nullable `document_id` and all linked scans via `document_ids[]`. Saved graph nodes add database IDs, subject/document IDs, mastery fields, computed presentation fields and review/creation timestamps. Saved edges add IDs and source/target node IDs. `GET /subjects/{id}/graph` returns an empty `nodes`/`edges` array when the subject has no graph; its scan list includes only completed documents and omits Markdown. Deleting a draft leaves the graph intact. Deleting a completed document removes its contributions, preserves shared concepts and archives unsupported concepts with learning history. R2 deletion is queued in the same database transaction and retried on failure.

### Summary contracts

Use the saved `document_summary` in the preview until commit. The document summary endpoint requires a `COMPLETED` scan. Missing summaries are generated from saved Markdown or the original concept notes. An unreadable source returns `SUMMARY_SOURCE_EMPTY`.

The subject summary uses 1–500 completed scans in ascending ID order. It backfills missing document summaries before synthesis. Committing or deleting a document, changing its summary or renaming the subject invalidates the cached result. Drafts do not contribute. A cache hit returns `cached: true`. Both endpoints return `Cache-Control: private, no-store`. Retry a `SUMMARY_SOURCE_CHANGED` conflict with a fresh GET.

| Summary | Fields |
| --- | --- |
| `document_summary` | `overview` string, `key_points` (1–12 strings), `important_formulas` (0–10 objects with `name` and `latex`), `key_takeaways` (1–8 strings) |
| `subject_summary` | `overview` string, `topics` (1–20 objects with `title` and `concepts` of 1–20 strings), `key_takeaways` (1–12 strings), `source_document_ids` (ordered integer scan IDs) |

Example response from `GET /subjects/3/scans/7/summary`

```json
{
  "success": true, "code": "SUCCESS", "message": "Summary loaded",
  "data": {
    "scan_id": 7, "cached": true,
    "document_summary": {
      "overview": "Breadth-first search", "key_points": ["Visit nodes by level."],
      "important_formulas": [], "key_takeaways": ["Use a queue for BFS."]
    }
  },
  "errors": null, "meta": null
}
```

Example response from `GET /subjects/3/summary`

```json
{
  "success": true, "code": "SUCCESS", "message": "Summary loaded",
  "data": {
    "subject_id": 3, "cached": false, "summary_updated_at": "2026-12-18T08:30:00.000Z",
    "subject_summary": {
      "overview": "Graph traversal", "topics": [{"title": "Traversal", "concepts": ["BFS"]}],
      "key_takeaways": ["Use a queue for BFS."], "source_document_ids": [7, 8]
    }
  },
  "errors": null, "meta": null
}
```

### Layout

Standalone layout request accepts 1–1000 `nodes` with `canonical_key` and optional nullable `pos_x`, `pos_y`, `pos_z` in [0, 1], plus up to 5000 `edges` in the same shape as above. It returns the AI layout's nodes (positions and computed presentation fields), edges and warnings. It does not check subject ownership because no subject ID is supplied; it requires a valid access JWT and does not persist coordinates. Commit already performs layout by default, so clients normally do not need this route.

## Root cause analysis and personalized learning path

Use the same owner JWT and envelope as diagnostic quizzes. See [verification, examples and study order](LEARNING_PATH.md).

| Operation | Input | Success |
| --- | --- | --- |
| POST `/subjects/{subject_id}/quiz-attempts/{attempt_id}/root-cause` | Empty body or `{}` | 200, saved analysis and verification questions |
| GET `/subjects/{subject_id}/quiz-attempts/{attempt_id}/root-cause` | Scored attempt ID | 200, analysis with current verification status |
| GET `/subjects/{subject_id}/knowledge-gaps` | No parameters | 200, all active GAP and FRAGILE nodes in study order |
| GET `/subjects/{subject_id}/learning-path` | Optional `duration_minutes` of 10, 15 (default) or 20 | 200, timed steps |

## Diagnostic quizzes (access JWT, subject owner only)

| Operation | Input | Success |
| --- | --- | --- |
| POST `/subjects/{subject_id}/diagnostic-quizzes` | Exactly one of `node_ids` or `scan_id`, optional `question_count` and `question_types` | 201 CREATED, quiz |
| GET `/subjects/{subject_id}/diagnostic-quizzes` | `page` (1–2147483647, default 1), `limit` (1–100, default 20) | 200, summaries ordered by creation time then quiz ID descending, standard `meta.pagination` |
| GET `/subjects/{subject_id}/diagnostic-quizzes/{quiz_id}` | Server-issued 32 lowercase hex characters | 200, quiz with attempts and pending questions |
| POST `/subjects/{subject_id}/diagnostic-quizzes/{quiz_id}/answers` | `{"question_id":42,"user_answer":"B"}` | 201 CREATED for a new answer, 200 SUCCESS for a replay |

For the cross-subject library `GET /quizzes`, fixed papers, structured feedback and session history use [practice quizzes and sessions](PRACTICE_QUIZZES.md). For adaptive diagnostics generate with `{"node_ids":[1,2],"question_count":3,"question_types":["MCQ","SOCRATIC_OPEN"]}` or `{"scan_id":7}`. IDs are positive integers. Select 1–50 distinct active nodes directly or through a COMPLETED scan's concept links. Use the current merged notes for those nodes. The AI input allows 4,000 summary and 1,000 formula characters per concept, 60,000 total. Request 3–5 questions (default 5) and one or both distinct types (default both). Each successful generation creates a new quiz.

- A summary contains `quiz_id`, `created_at`, `question_count` and `answered_count`, including follow-ups. A quiz contains `quiz_id`, `created_at` and ordered `questions[]`. Legacy questions without quiz IDs stay outside this list.
- Each question contains `question_id`, `node_id`, nullable `parent_question_id`, `question_text`, `question_type`, `difficulty` (1–3), `options_json` (four strings in A–D order or null), `is_archived` and nullable `attempt`. Keep answer keys and reference explanations on the server.
- Submit one nonblank answer up to 4,000 characters. MCQ requires A–D, case-insensitive. Send only the question ID and answer. The server resolves the stored key and evaluates through LTUD-AI. Open grading sends learner text to the model. Avoid personal details.
- The result contains `attempt`, nullable `follow_up_question` (same question shape without attempt), `node_id`, current `mastery_score`, `mastery_status` and `coverage_percent`. A partial or incorrect open answer creates a new open question within the quiz. Use its ID for the next submission.
- Attempts include `attempt_id`, `question_id`, `user_answer`, `score` (0–100), `is_correct` (true at 100), `ai_feedback` and `timestamp`. Times use UTC with milliseconds and Z. Replaying the same normalized answer returns the saved attempt and current progress.
- Mastery uses the latest 1,000 scored questions for that node across quizzes, including follow-ups. Round the arithmetic mean half up. Defaults are GAP below 50, FRAGILE from 50, MASTERED from 80, configured by `DIAGNOSTIC_FRAGILE_MIN` and `DIAGNOSTIC_MASTERED_MIN`. Untested nodes retain existing state. Coverage is the rounded percentage of active nodes marked MASTERED, as for graph commits.
- Errors include 400 malformed JSON, 401 invalid JWT, 403 forbidden, 404 unknown subject, scan, node, quiz or question, 415 wrong media type, 422 invalid input or NO_CONCEPTS. A 409 indicates SCAN_NOT_COMPLETED, NODE_ARCHIVED, ALREADY_ANSWERED (different answer) or DIAGNOSTIC_CHANGED (refresh and retry).
- Hourly per-account limits default to 60 generations and 360 grading requests, configured by `DIAGNOSTIC_QUIZZES_PER_HOUR` and `DIAGNOSTIC_ANSWERS_PER_HOUR`. A 429 RATE_LIMITED includes Retry-After in seconds. AI or storage errors can return 502, 503 or 504. Failed grading or assessment persists no attempt or mastery update.

## Flashcards and reviews (access JWT; owner only)
See [Review flow](FLASHCARD_REVIEWS.md) for GET `/subjects/{subject_id}/flashcards/generation-status` (optional `job_id`), GET `/reviews/overview`, GET `/reviews/history` and GET/PUT `/reviews/reminder`. See [AI flashcards](AI_FLASHCARDS.md) for POST `/subjects/{subject_id}/flashcards/generate`, POST `/flashcards/batch`, GET, PATCH and DELETE `/flashcards/{flashcard_id}`.
| Method and path | Request | Success `data` | Common failures |
| --- | --- | --- | --- |
| POST `/flashcards` | JSON `subject_id`, `front`, `back` required; optional `node_id`, `difficulty`, `is_suspended` | 201 `CREATED`: `Flashcard` | 400 `INVALID_REQUEST`, 401, 403, 404 `SUBJECT_NOT_FOUND`, 422 |
| GET `/flashcards` | `page` ≥1 default 1, `limit` 1–100 default 20; optional `subject_id` or `subjectId`, `node_id`, `job_id`, `is_suspended` (boolean) | 200 `SUCCESS`: `Flashcard[]`, `meta.pagination` | 401, 403, 404, 422 |
| GET `/reviews/due` | Same pagination and optional subject filter | 200 `SUCCESS`: due, unsuspended `Flashcard[]`, `meta.pagination` | 401, 403, 404, 422 |
| POST `/reviews/{flashcard_id}/submit` | Integer path; JSON `quality` integer 0–5, optional `request_id` | 200 `SUCCESS`: `{flashcard: Flashcard, review: ReviewSummary}` | 400, 401, 403, 404 `FLASHCARD_NOT_FOUND`, 409, 422, 503 |

`subject_id` and nonnull `node_id` must be positive integers; node must belong to the subject. `front` is nonblank ≤2000 characters, `back` nonblank ≤5000; both are trimmed. `difficulty` is 1, 2 or 3 (default 2); `is_suspended` defaults false. List order is `created_at DESC, id DESC`. Due cards have `next_review_at <= now` in UTC and `is_suspended=false`. Exclude cards linked to archived nodes. Order by `next_review_at ASC, id ASC`. `ReviewSummary` has `id`, `flashcard_id`, `reviewed_at`, `quality`, `previous_interval_days`, `new_interval_days`, `ease_factor`, `repetitions`, `next_review_at`. The review updates SM-2 scheduling and the returned flashcard.

## Analytics and search (access JWT; owner only)

| Method and path | Request | Success `data` | Common failures |
| --- | --- | --- | --- |
| GET `/analytics/overview` | Optional positive integer `subject_id` or `subjectId` | 200 `SUCCESS`: `AnalyticsOverview` | 401, 403, 404 `SUBJECT_NOT_FOUND`, 422 |
| GET `/search` | Required `q` of 1–100 nonblank chars; `type=all|subjects|documents|concepts` default `all`; `limit` 1–50 default 10 | 200 `SUCCESS`: `SearchResults`, `meta.counts` | 401, 422 |

`AnalyticsOverview` contains `streak: {current_days, longest_days}` (integers, UTC calendar days), `study_time: {total_minutes, completed_sessions}` (integers), `due_reviews_count` (integer count of due concept nodes), `ebbinghaus_retention: {average_retention_percent, reviewed_concepts_count, average_stability_days, curve}` and `weak_concepts[]`. Each curve item has integer `day` and numeric `retention_percent`. Each weak concept has `node_id`, `subject_id` (integers), `subject_name`, `title`, `mastery_status` (strings), `mastery_score`, `incorrect_attempts`, `total_attempts` (integers), `accuracy_percent` (number or null). Daily analytics streaks use UTC independently of the flashcard timezone.

`SearchResults` contains `query` (string) and three arrays: `subjects`, `documents`, `concepts`. Subject matches have `id`, `name`, `code`, `description`, `color_hex`, `coverage_percent`. Document matches have `id`, `subject_id`, `subject_name`, `title`, `status`, `created_at`. Concept matches have `id`, `subject_id`, `subject_name`, `title`, `summary`, `mastery_status`, `mastery_score`. Search is case-insensitive, treats `%`/`_` literally, and applies `limit` separately to each selected array. Unselected types return `[]`. `meta.counts` contains `subjects`, `documents`, `concepts`, `total` integers. Subject and document arrays sort by recent update/creation; concepts sort by mastery score ascending then ID descending.

Manual curl example (replace placeholders):

```sh
curl -X POST http://localhost:5000/api/v1/auth/register -H "Content-Type: application/json" -d '{"full_name":"Nguyen Van A","email":"student@example.com","password":"Example123","university":"PTIT","major":"Information Technology"}'
curl -H "Authorization: Bearer ACCESS_JWT" http://localhost:5000/api/v1/auth/me
```
