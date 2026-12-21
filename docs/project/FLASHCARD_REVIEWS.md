# Flashcard review flow

Use the access JWT and prefix /api/v1. The [common envelope](API_CONTRACT.md) applies. The examples below show data or request bodies. Reads of status and preferences return 200 SUCCESS. Polling reads the state of an already committed graph. The graph commit itself still returns 200 and does not wait for flashcard generation.

## Startup

- Install requirements (including tzdata for local calendar dates on Windows). Upgrade versioned databases with `python -m flask --app run:app db upgrade` to revision `0013_adaptive_cards` before starting the API or worker. Stop old workers during migration and deploy LTUD-AI with AUTO_GRAPH support before restarting workers. The migration preserves existing cards, schedules and job progress. Downgrade refuses to discard multi-card history.
- `python run.py` starts the worker in the serving process. For WSGI or Flask CLI deployments, run `python -m flask --app run:app flashcards-worker` separately under a process supervisor. Configure DATABASE_URL, AI_SERVICE_URL and AI_INTERNAL_API_KEY in both processes. A worker without AI configuration exits and queued jobs remain pending.
- The worker calls the existing LTUD-AI service and therefore can incur model usage. Use a separate automatic quota bucket per account with DIAGNOSTIC_QUIZZES_PER_HOUR as the threshold. Wait for the quota window before retrying. No Redis queue, external task library or push provider is required.

## 04.2 and 05.2 · Automatic generation

- POST `/subjects/{subject_id}/graph/commit` queues one job in the graph transaction if and only if the commit inserts new concept rows. A preview, repeated commit, note update or reactivation does not generate extra cards for existing nodes. Existing graphs are not backfilled. Keep the [manual preview and batch flow](AI_FLASHCARDS.md) for user-selected study material.
- Read `data.flashcard_generation` from the commit. For example, `{"job_id":12,"status":"PENDING","total_nodes":16,"reason":null}` identifies the job for this commit. Poll GET `/subjects/{subject_id}/flashcards/generation-status?job_id=12` for this job only. An invalid ID returns 422. An unknown job or a job outside the subject returns 404 FLASHCARD_JOB_NOT_FOUND.
- An update with no inserted nodes returns `{"job_id":null,"status":"SKIPPED","total_nodes":0,"reason":"NO_NEW_NODES"}`. Clear the progress for this commit and skip polling. SKIPPED is a commit result only.
- GET `/subjects/{subject_id}/flashcards/generation-status` without job_id reports the newest active job for that subject, otherwise the newest finished job. IDLE has null job_id and zero counts. Jobs have PENDING, PROCESSING, COMPLETED, PARTIALLY_COMPLETED or FAILED status. Poll every few seconds while pending or processing. Counts refer to that job, even after a card is edited or removed. Refresh the subject list after completion.
- A worker locks one ready job with SKIP LOCKED. The lease expires after twice AI_SERVICE_TIMEOUT_SECONDS plus 60 seconds. Only the current lease can commit results. Send up to four new active nodes to LTUD-AI in internal AUTO_GRAPH mode without card_count. The model plans 1–5 distinct learning objectives per node from the note and formula, generates one card per objective, then reviews the cards. A batch can contain up to 20 cards. The planning call adds model usage per batch. Check the exact key set and the per-node bounds before writing. Recheck notes and duplicate fronts under the subject lock. Save the validated batch, its SM-2 state and progress in one transaction. AI calls can repeat after a crash, but stale workers cannot save a second batch.
- Use `processed_nodes / total_nodes` for progress while total_nodes is positive. Count successful nodes as `processed_nodes - failed_nodes`. The independent `generated_cards` counter can exceed total_nodes. After completion request GET `/flashcards?job_id=12` for the saved cards. Use the [CRUD endpoints](AI_FLASHCARDS.md#maintain-saved-cards) to manage them.
- A failed batch retries the leading node alone after 10 and 20 seconds. After three failed attempts at that position, count that node as failed and continue. Missing and archived nodes also count as failed. If no card succeeds the job ends FAILED. A failed job leaves the graph usable. Manual generation remains available for recovery.

```json
{"job_id":12,"status":"PROCESSING","total_nodes":16,"processed_nodes":8,"generated_cards":19,"failed_nodes":0}
```

GET `/flashcards?subject_id=7` returns paginated cards and meta.pagination.total_items. Cards include subject_name, nullable node_title and source_type. Values are MANUAL for a single creation, BATCH for a user-confirmed batch, AUTO_GRAPH for automatic generation and LEGACY for pre-migration cards of unknown origin. Use next_review_at and the local timezone to render date labels. New cards are due immediately.

## 05.1 · Today

GET `/reviews/overview` accepts an optional subject_id. The preview has at most five eligible cards in review order. A suspended card or one linked to an archived node is ineligible. Overdue cards count as due now. later_today counts future cards before the next local midnight. upcoming groups the following seven local dates and omits empty dates. reviewed_today counts distinct cards with saved events during the local day. Existing analytics still use UTC and concept-level activity. Android displays the paginated through-today queue total on the review summary.

```json
{
  "due_count": 0,
  "due_cards": [],
  "reviewed_today": 2,
  "later_today": 1,
  "upcoming": [{"date":"2026-12-21","count":3}],
  "reminder": {"enabled":false,"time":"20:00","timezone":"Asia/Ho_Chi_Minh"}
}
```

## 05.3 and 05.4 · Review and completion

- GET `/reviews/due` accepts optional subject_id and pagination. Both front and back are included. Flip locally. Keep the current batch in Android and fetch page 1 again when drained because submitting a review shrinks the queue. Use the initial total for session progress.
- POST `/reviews/{flashcard_id}/submit` accepts integer quality 0–5. Suggested buttons are Khó 2 (failed recall), Vừa 4 and Dễ 5. The first interval is one day for all three. Different ratings update ease, repetitions and lapses. The next successful interval after one success is six days.
- For a through-today session, send `include_later_today=true` in the list query and `"include_later_today":true` in the rating body. Eligibility includes overdue cards and cards scheduled strictly before the next local midnight in the reminder timezone, even with reminders off. With the flag omitted or false, both endpoints use the current instant. SM-2 uses the actual submission time. Through-today ratings schedule the next review no earlier than the next local midnight, including on 25-hour days.
- Send a unique request_id per action, reusing it on transport retry. This optional string accepts 1–128 ASCII letters, digits, dot, underscore, colon or hyphen. A matching replay returns 200 with the original review event and current card. Reusing the key with another card or quality returns 409 REVIEW_REQUEST_CONFLICT. Without a key an immediate second submission receives 409 FLASHCARD_NOT_DUE.
- A new rating returns 409 for FLASHCARD_SUSPENDED, NODE_ARCHIVED or FLASHCARD_NOT_DUE. A successful event and SM-2 update commit together. No concept mastery changes. Use data.review.quality and next_review_at for completion, then refresh overview.
- GET `/reviews/history` accepts optional subject_id, page (1–1000000) and limit (1–100, default 20). Returns review events ordered by reviewed_at then id descending with meta.pagination. History begins at upgrade. Deleting a card removes its events.

```json
{"quality":4,"request_id":"review-285","include_later_today":true}
```

## 05.5 · Local reminders

GET `/reviews/reminder` returns the account setting. PUT `/reviews/reminder` replaces all three fields. Supported times are 08:00, 20:00 and 21:00. Send a valid IANA timezone. The default is disabled at 20:00 in Asia/Ho_Chi_Minh. The timezone applies to the calendar even with reminders off.

```json
{"enabled":true,"time":"20:00","timezone":"Asia/Ho_Chi_Minh"}
```

The backend stores the preference. Notification delivery requires Android integration. When implementing reminders, schedule or cancel the local notification after a successful save, check due cards at reminder time when online and skip the request on Cancel. The backend does not send FCM notifications.

## Errors

Use 401 for invalid JWT, 403 for another owner, 404 for missing subject or card, 422 for invalid values and 503 for unavailable database. PUT accepts JSON only (415 for wrong media type, 400 for malformed JSON). Review conflicts are listed above. The existing submit endpoint retains 400 for non-JSON input.
