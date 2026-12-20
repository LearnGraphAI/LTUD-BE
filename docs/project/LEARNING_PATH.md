# Root cause analysis and personalized learning path

Use the [diagnostic contract](API_CONTRACT.md#diagnostic-quizzes-access-jwt-subject-owner-only) for grading and authentication.
All paths below follow `/api/v1/subjects/{subject_id}`. Supply the owner's access JWT. Examples show the `data` field of the standard six-field envelope.

## Verify a prerequisite

1. Submit a diagnostic answer. If the score is below 100, use the returned `attempt.attempt_id`.
2. Call `POST /quiz-attempts/{attempt_id}/root-cause` with an empty body or `{}`. This operation returns HTTP 200 and reuses saved results on repeat calls.
3. For practice sessions send probe answers to the [originating session](PRACTICE_QUIZZES.md), including after completion. For each legacy pending probe call `POST /diagnostic-quizzes/{quiz_id}/answers` with the probe question ID and choice, e.g. `{"question_id":48,"user_answer":"B"}`.
4. Refresh `GET /quiz-attempts/{attempt_id}/root-cause` using the **original** attempt ID. Check individual probe states even when a cause is already confirmed.
5. Reload the path after each assessment.

```json
{
  "attempt_id": 17, "node_id": 21, "quiz_id": "66cf9003ba024847ac502bcaee5619eb",
  "analysis": "The answer assumes a tentative distance can never decrease.",
  "status": "PENDING", "root_cause_node_id": null,
  "probes": [{
    "title": "Relaxation", "reason": "Check how a shorter route updates the estimate.",
    "status": "PENDING", "score": null,
    "question": {
      "question_id": 48, "node_id": 12, "parent_question_id": null,
      "question_type": "MCQ", "difficulty": 1, "is_archived": false,
      "question_text": "The current estimate is 8. A route costs 2 + 3. What is the new estimate?",
      "options_json": ["2", "5", "8", "13"]
    }
  }]
}
```

- BE traverses incoming PREREQUISITE edges using BFS with a visited set. Only active nodes in this subject participate. Select up to 12 non-mastered ancestors by shortest distance, lower mastery score, then ID.
- LTUD-AI receives the stored question, answer, score, feedback and candidate notes. It may propose up to three distinct keys and reasons. A second call generates one MCQ per proposal. The normal generation quota covers one analysis operation. Avoid personal details in answers.
- With no eligible nodes, reuse grading feedback locally. With no probes, return `NO_EVIDENCE`. No root is recorded in either case.
- Verification questions join the original quiz and count toward history. Same-node follow-ups use a separate link. A correct probe scores 100 and is `RULED_OUT`. An incorrect probe scores zero and is `CONFIRMED`. Save the deepest verified prerequisite, breaking equal distances by smaller node ID. This is a diagnostic inference based on one response per prerequisite.
- Unanswered probes start `PENDING` and become `STALE` if no longer eligible. With no confirmed or pending probe the result is `INCONCLUSIVE` for stale probes or `RULED_OUT` if all passed. Keep historical confirmations after mastery changes.
- Commit verification, mastery, coverage and any root change together. Reject client overrides and inconsistent AI output.

## Plan the next study period

`GET /knowledge-gaps` returns `{"gaps":[...]}` with every active GAP or FRAGILE node in study order and the same step fields except minutes.
`GET /learning-path?duration_minutes=15` accepts 10, 15 or 20 minutes, default 15.

```json
{
  "duration_minutes": 15, "allocated_minutes": 15, "remaining_count": 0,
  "steps": [
    {"node_id": 12, "title": "Relaxation", "mastery_score": 20, "mastery_status": "GAP",
     "is_root_cause": true, "action": "REVIEW", "minutes": 10},
    {"node_id": 21, "title": "Dijkstra", "mastery_score": 65, "mastery_status": "FRAGILE",
     "is_root_cause": false, "action": "REVIEW", "minutes": 5}
  ]
}
```

- Rebuild from current mastery and the active prerequisite graph on every read. No model calls are needed.
- Topologically order weak nodes and their prerequisites. Skip MASTERED steps. Mark untested prerequisites as `CHECK_PREREQUISITE`. Never report an untested concept as a gap.
- Among available steps, prioritize confirmed roots and their prerequisites, then lower mastery and smaller IDs. Apply historical priority only while both endpoints are weak and the prerequisite is still reachable.
- Reserve two minutes per step in a prefix that fits the budget. Allocate the rest by largest remainder weighted by 100 minus mastery, with weight 50 for checks. `remaining_count` counts omitted steps. An empty path allocates zero minutes.

## Errors

Use the standard diagnostic errors for authentication, input, quotas and upstream failures. Missing attempts and analyses return 404. Correct answers, archived nodes, stale probes and graph changes during generation can return 409. A cycle in the required subgraph returns 409 `PREREQUISITE_CYCLE`.
