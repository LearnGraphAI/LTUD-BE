# AI flashcards

Use the owner's access JWT and the `/api/v1` prefix. Follow the [six-field response contract](API_CONTRACT.md).
Examples below show request bodies or the success `data` object. The backend owns source selection and scheduling.

For automatic generation at graph commit, SM-2 and reminders see [Flashcard review flow](FLASHCARD_REVIEWS.md).

## Generate a preview

POST `/subjects/{subject_id}/flashcards/generate` with a required `mode` and optional integer `card_count` from 1 to 20 (default 5). Supply only the selector listed below.

| Mode | Required selector | Scope |
| --- | --- | --- |
| DOCUMENT | `scan_id` | Completed same-subject scan. Use its document-specific concept notes and formulas. |
| SUBJECT | None | Active concepts across the subject. |
| CONCEPT | `node_ids` | Distinct active IDs in request order, 1 to card_count. Request at most 5 cards per selected node and 20 in total. |
| KNOWLEDGE_GAPS | None | GAP and FRAGILE concepts, lowest mastery first. |
| MISTAKES | None | Concepts with incorrect or partially correct attempts, most recent error first. |
| ROOT_CAUSE | None | Confirmed prerequisite gaps still present on the personalized learning path. |
| STUDY_SESSION | `session_id` | Completed version 1 or 2 micro-session, using its explanations and counterexamples in step order. |

Use active nodes only. DOCUMENT and SUBJECT prioritize concepts with fewer cards, then lower mastery. Select at most card_count concepts. Allocate one card per concept before assigning additional cards evenly in the same order.

```json
{"mode":"CONCEPT","node_ids":[3,8],"card_count":2}
```

A 200 response includes an editable preview. Generation creates no flashcards or review events.

```json
{
  "subject_id": 7,
  "cards": [
    {"node_id":3,"front":"What is FIFO?","back":"First in, first out.","difficulty":1},
    {"node_id":8,"front":"Which operation removes the top of a stack?","back":"Pop.","difficulty":1}
  ]
}
```

BE sends scoped notes, mastery, up to 50 recent front texts from selected concepts and, outside DOCUMENT, the most recent mistaken question and feedback when available. It excludes raw answers, private answer keys, user IDs and storage keys. Limit each summary and lesson to 4000 characters and each formula, question and feedback to 1000. Use one separate hourly generation quota per account with the configured `DIAGNOSTIC_QUIZZES_PER_HOUR` threshold.

For multiple concepts, interleave recent saved fronts by recency rank within each concept before applying the 50-card limit. In STUDY_SESSION preserve counterexamples in separate paragraphs within the lesson budget. Only the completed lesson is used as evidence for these cards.

LTUD-AI uses `/internal/v1/generate-flashcards`. Each draft cites a server-issued passage ID scoped to its concept. The reviewer checks factual support, standalone questions, source-specific details and duplicate meanings across new and excluded fronts. Normally this takes two model calls. Up to two more calls regenerate and review only rejected slots once. Persistent failures return 502 without a partial preview. Review cannot guarantee correctness or semantic uniqueness. BE rechecks sources after generation and maps canonical keys to node IDs. Render code and LaTeX as untrusted content.

## Confirm selected cards

For both automatic and manual generation, LTUD-AI reviews each card for a single task and a complete answer. It assigns difficulty independently of the learner’s mastery (1 recall, 2 application, 3 reasoning). The backend preserves that rating. A review quality score controls SM-2 separately.

Edit the preview locally and remove unwanted cards. POST the resulting object to `/flashcards/batch`. Include only `subject_id` and 1–20 `cards`. Each card needs an active same-subject `node_id`, nonblank `front` (up to 2000 characters), nonblank `back` (up to 5000) and integer `difficulty` (1 easy, 2 medium, 3 hard).

The preview is stateless. The batch endpoint validates the submitted content as user edits and does not require a preview token. BE checks duplicate fronts against the subject and within the batch after case folding and whitespace normalization. A conflict saves nothing. On success return 201 CREATED with `data.cards[]` containing the full saved Flashcard objects in input order. They start unsuspended, due immediately with ease factor 2.5 and zero repetitions, lapses and interval. Use GET `/reviews/due` and POST `/reviews/{flashcard_id}/submit` for SM-2.

## Maintain saved cards

All operations apply to the authenticated owner's cards, including AUTO_GRAPH. Both automatic generation and CONCEPT previews are capped at five cards per node per request. Manual creation and the other preview modes keep their own limits.

- POST `/flashcards` with e.g. `{"subject_id":7,"node_id":3,"front":"What is FIFO?","back":"First in, first out."}` creates a MANUAL card and returns 201 with the full Flashcard. node_id is optional. difficulty defaults to 2 and is_suspended to false.
- GET `/flashcards?subject_id=7&node_id=3&job_id=12` lists matching cards, newest first. Combine optional positive integer filters with is_suspended, page and limit. Use node_id to edit a whole concept, job_id for cards still linked to one graph commit. A different owner's cards never appear. Pagination counts use all active filters.
- GET `/flashcards/{flashcard_id}` returns 200 with one full Flashcard including content, linked node, provenance, suspension and SM-2 fields. Missing cards return 404 FLASHCARD_NOT_FOUND.
- PATCH `/flashcards/{flashcard_id}` takes one or more of `front`, `back`, `difficulty`, `node_id` (null unlinks) and `is_suspended` (boolean). Return the updated Flashcard with 200. Preserve SM-2 history and schedule. Changing node_id removes the generation job link and keeps the source_type.
- DELETE `/flashcards/{flashcard_id}` takes no body and permanently removes one card and its review events. To keep history while pausing reviews, PATCH with `{"is_suspended":true}`. Return 200 with `data.id`. A repeated deletion returns 404.

## Errors

Malformed JSON returns 400, invalid JWT 401, another owner 403, missing or out-of-scope sources 404, unsupported content type 415 and invalid fields or no eligible concepts 422. Incomplete scans or sessions, unsupported snapshots, stale preview sources and duplicate saves return 409. Refresh stale sources before retrying. A 429 includes Retry-After. Upstream failures, unavailability and timeouts use 502, 503 and 504. Generation never persists a partial result.
