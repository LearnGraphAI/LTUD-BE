# Socratic AI Tutor

Use the subject owner's access JWT with the `/api/v1` prefix. Apply migration `0011_tutor_practice` before using
these routes on an existing database. Send JSON objects only. Use the standard six-field response envelope.
Success responses use private, no-store caching.

## Endpoints

| Method and path | Request | Success data |
| --- | --- | --- |
| POST `/tutor/conversations` | subject_id, optional title, mode and mode selector | 201 CREATED, conversation |
| GET `/tutor/conversations` | Optional subject_id, page, limit | 200 SUCCESS, conversation array ordered by updated_at then id descending |
| GET `/tutor/conversations/{conversation_id}/messages` | Optional page, limit | 200 SUCCESS, message array ordered by id ascending |
| POST `/tutor/conversations/{conversation_id}/messages` | content | 201 CREATED, object with user_message and assistant_message |
| PATCH `/tutor/conversations/{conversation_id}` | title only | 200 SUCCESS, updated conversation |
| DELETE `/tutor/conversations/{conversation_id}` | No body | 200 SUCCESS, deleted id in an object |

All IDs are positive signed 64-bit integers. Page defaults to 1 (max 1000000). Limit defaults to 20 (1–100).
Both list endpoints include `meta.pagination` with page, limit, total_items, total_pages, has_next and has_previous.
No results means an empty data array. Reject unknown fields and duplicate query parameters.

## Create and continue

Example POST to `/api/v1/tutor/conversations`

```json
{"subject_id":7,"mode":"SOCRATIC","node_id":15,"title":"Queue operations"}
```

Use the returned id in POST `/api/v1/tutor/conversations/42/messages`

```json
{"content":"Vì sao phần tử thêm vào trước lại ra trước?"}
```

The title defaults to the subject name. Titles use 1–255 characters. Content uses 1–4000.
Creation validates the scope without calling AI. Keep mode and scope fixed so prior turns cannot mix sources.

| Mode | Selector | Behavior |
| --- | --- | --- |
| SOCRATIC (default) | Optional node_id | One guiding question with a hint |
| EXPLAIN | Optional node_id | Explanation with an example |
| PRACTICE | Optional node_id | New exercise or feedback on the previous exercise |
| DOCUMENT_QA | Required scan_id | Only the completed scan's Markdown and document summary |
| MISTAKE_REVIEW | Required attempt_id | Incorrect quiz question, options, feedback, analysis and any confirmed prerequisite still linked |
| KNOWLEDGE_GAP | Optional node_id | GAP or FRAGILE target and relevant recovery steps |
| STUDY_SESSION | Required session_id | Current unfinished lesson or final lesson when complete, from a v1 or v2 snapshot |

Do not combine selectors. Select only active same-subject nodes. The backend ranks titles and keys
by term overlap then lower mastery and id. It uses up to three anchors when no node is selected and
expands upstream prerequisites to at most six concepts in total. A short follow-up includes the previous
learner message in retrieval. Relevant recovery steps use the existing learning path. Skip dirty subject summaries.
For documents rank overlapping 2000-character windows by query terms and send up to five plus the summary.
This is lexical retrieval. It can miss paraphrases and material outside the selected passages.

## Response data and lifecycle

- Conversation fields are id, subject_id, title, mode, scope, created_at and updated_at. Scope is an object containing the selector or an empty object.
- Message fields are id, conversation_id, role (USER or ASSISTANT), content, sources, insufficient_context and created_at. All public instants use UTC milliseconds ending in Z.
- User messages have no sources. A supported answer cites 1–4 references. Each has kind, reference_id, title and an excerpt up to 240 characters. Markdown windows also have a zero-based character offset. DOCUMENT refers to a scan, CONCEPT to a node, MISTAKE to an attempt, LESSON to a session and PATH or SUBJECT to the subject.
- Render content and source text as untrusted input. A clarification has insufficient_context true and no citations. Source IDs are checked against the retrieved material. This does not guarantee factual correctness.
- The internal service receives the last four complete turns, current message and selected evidence. Do not forward account IDs, JWTs, storage keys, original quiz responses or private answer keys. User-provided text may contain personal information.
- A turn uses a separate per-account quota, `TUTOR_MESSAGES_PER_HOUR` (default 60). External calls run outside write locks. Recheck history and evidence under lock and commit both messages together. Tutor messages do not change mastery or study progress.
- A source removed later can leave its historical excerpt and dialogue visible. New turns revalidate scope. Deleting a thread or its subject removes its messages and reference snapshots.

## Tutor behavior

- SOCRATIC combines a short hint with one guiding question. The AI service drafts and independently checks each generated turn. It allows one additional generation for invalid structure, citations or formatting. A failed review never saves the unreviewed draft.
- Pass ordered `learning_path` and `confirmed_causes` separately for recovery modes. For MISTAKE_REVIEW use only the selected attempt's verified prerequisite. Never present every path step as a cause.
- PRACTICE retains the current exercise and its latest assessment beyond four turns. NEW replaces the exercise, HINT preserves the assessment and CORRECT, PARTIAL or INCORRECT evaluate the latest attempt. These fields stay internal. Practice does not change diagnostic scores.
- Explicit requests for hidden quiz keys in STUDY_SESSION can be refused locally by LTUD-AI with `insufficient_context=true` and no citations. The normal per-account message quota still applies.
- Requests to reproduce a prior quiz answer verbatim can be handled without generation. Return the confirmed cause from the selected attempt and explain that the original answer is unavailable. An absence of evidence cannot rule out another weakness.

## Failure handling

Malformed JSON returns 400, invalid JWT 401, another owner 403, missing or cross-subject scope 404,
unsupported content type 415, invalid request or no eligible material 422. A stale turn returns 409
TUTOR_CONTEXT_CHANGED. Refresh history before resubmitting. Incomplete scans, correct attempts and
unsupported lessons also return 409. Quota exhaustion returns 429 with Retry-After. AI failure, unavailable
service and timeout use 502, 503 and 504. Failed generations save neither half of a turn.
