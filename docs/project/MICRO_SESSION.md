# AI Micro-session

Use the subject owner's access JWT with the `/api/v1` prefix. Responses use the [shared envelope](API_CONTRACT.md).
The examples below show the request body or the success `data` field. All indexes start at zero.

## Start and resume

1. Call `POST /subjects/{subject_id}/study-sessions` with `{"duration_minutes":15}`. Accept 10, 15 or 20 minutes. An empty body or `{}` selects 15. Each successful POST creates a new session (201).
2. Use `GET /subjects/{subject_id}/study-sessions?status=IN_PROGRESS` to find unfinished sessions. Omit the filter for completed history. Both lists support `page` and `limit`.
3. Fetch `GET /study-sessions/{session_id}` to resume (200). Current steps, content and original durations survive changes to the live learning path. Mastery fields are snapshots at creation.

BE builds the [learning path](LEARNING_PATH.md) on the server. It sends the ordered concept keys, titles, study notes, formulas, allotted minutes, mastery and confirmed cause flags to LTUD-AI. Where available, include the latest linked completed document overview and the most recent incorrect attempt's feedback and analysis. Limit the summary to 4000 characters and each optional context field to 1000. Exclude user IDs, raw answers, storage locations and private quiz answers.

The internal `POST /internal/v1/generate-micro-session` returns one lesson per key. Check exact coverage, distinct drills and the original snapshot before committing. Do not keep a database lock during inference. Each initial lesson request consumes one separate hourly study quota using the configured `DIAGNOSTIC_QUIZZES_PER_HOUR` limit.

LTUD-AI generates the draft and reviews it in two model calls. Each step uses its own time budget. One paragraph and one recall question are added at each threshold. Counterexamples are capped at three. Answer positions are balanced across each block of four questions, with no consecutive repeats. Store the order returned by AI.

| Minutes per step | Paragraphs and drills each | Counterexamples |
| --- | --- | --- |
| 2–4 | 1 | 1 |
| 5–6 | 2 | 2 |
| 7–9 | 3 | 3 |
| 10–14 | 4 | 3 |
| 15–19 | 5 | 3 |
| 20 | 6 | 3 |

## Session data

This excerpt shows the first four-minute step of a ten-minute session. The remaining steps are omitted.

```json
{
  "id": 41,
  "subject_id": 7,
  "duration_minutes": 10,
  "is_completed": false,
  "created_at": "2026-12-19T10:00:00.000Z",
  "completed_at": null,
  "completed_steps": 0,
  "current_step_index": 0,
  "reassessment_quiz_ids": [],
  "steps": [
    {
      "step_index": 0,
      "node_id": 3,
      "title": "Negative edges",
      "minutes": 4,
      "action": "REVIEW",
      "mastery_score": 20,
      "mastery_status": "GAP",
      "is_root_cause": true,
      "analogy_explanation": "A discount reduces the total cost of a route. A negative edge works the same way.",
      "counter_examples": ["A negative edge need not improve a label. A cost of 8 followed by -2 yields 6. The existing label of 5 stays unchanged."],
      "current_drill_index": 0,
      "active_recall_drills": [
        {"drill_index": 0, "question_text": "A route costs 9 before a new edge of weight -4. What is its new cost?",
         "options_json": ["13", "5", "9", "4"], "user_answer": null, "is_correct": null, "feedback": null}
      ],
      "user_answer": null,
      "is_correct": null,
      "feedback": null,
      "completed_at": null
    }
  ]
}
```

## Practice and finish

- Render the analogy and counterexamples, then use the step's `current_drill_index` to select the next drill. Options follow A–D order. Use the allocated minutes as study guidance.
- Call `PATCH /study-sessions/41/progress` with `{"step_index":0,"drill_index":0,"user_answer":"B"}`. The index defaults to zero for single-drill clients. BE checks answers locally and returns the updated session (200). A wrong choice saves feedback and keeps the same index. A correct choice advances to the next drill. Replaying a choice is safe. Skipping or changing a passed drill returns 409.
- Read `user_answer`, `is_correct` and `feedback` on each drill. The same fields on the step mirror the latest attempted drill. Once all drills in a step pass, its `current_drill_index` becomes null and BE records the step completion time.
- When `current_step_index` is null, call `POST /study-sessions/41/complete` with an empty body or `{}`. Return the completed session (200) and keep its first completion time on replay. Only completed sessions count toward study analytics.
- Read and practice operations do not change mastery or generate additional AI content. Never send client scores, completion flags or node selections.

## Reassessment

Call `POST /study-sessions/41/reassess` with an empty body or `{}` after completion. The first request creates fresh diagnostic quizzes (201). Repeating the call returns the same quizzes with current attempts (200). Data contains `session_id` and `quizzes[]`, each with the [diagnostic quiz shape](API_CONTRACT.md#diagnostic-quizzes-access-jwt-subject-owner-only).

Cover all studied nodes in path order in groups of up to five. Each group consumes one diagnostic generation and contains 3–5 questions, both MCQ and SOCRATIC_OPEN. Save all groups and session links atomically. Submit answers via `POST /subjects/{subject_id}/diagnostic-quizzes/{quiz_id}/answers`. This updates mastery and coverage through the usual grading flow. Refresh the path and knowledge gaps.

## Failures

Use 401 for missing authentication, 403 for another owner, 404 for an unknown subject or session, and 422 for invalid fields. A 409 can indicate an empty path, changed or archived targets, unsupported historical session content, a skipped or locked step, incomplete practice or reassessment before completion. Check the returned code. Quota failures use 429 with Retry-After. AI and storage failures use 502, 503 or 504. Retry failed reassessments without recreating the lesson.
