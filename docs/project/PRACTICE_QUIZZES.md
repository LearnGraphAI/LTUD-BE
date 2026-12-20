# Practice quizzes and retakes

Use revision `0015_quiz_feedback` and the matching LTUD-AI service. Run `python -m flask --app run:app db upgrade` on an existing versioned database after backup. The new snapshot already includes this revision. Keep using `diagnostic-quizzes` for pre-existing adaptive questions and Micro-session reassessments. They retain their original answers and do not acquire practice sessions.

## HTTP contract

Use an access JWT and the owning subject's base path `/api/v1/subjects/{subject_id}/quizzes`. All responses use the [standard six-field envelope](API_CONTRACT.md). The examples below show request bodies. IDs for sessions, questions and attempts are different positive integers. The quiz ID is a 32-character lowercase hex string.

| Method and relative path | Action and response data |
| --- | --- |
| POST base | Generate and save a fixed paper. Returns 201 with detail and a null session. |
| GET base | List quizzes newest first. Optional status NOT_STARTED, IN_PROGRESS or COMPLETED refers to the latest session. |
| GET /{quiz_id} | Return detail for the latest session, or preview the paper if never started. |
| PATCH /{quiz_id} | Send `{"title":"FIFO"}` (1–200 characters). Returns paper metadata. |
| DELETE /{quiz_id} | Hide the paper and retain learning evidence. Returns metadata. |
| POST /{quiz_id}/sessions | Resume the open session (200) or start a new one (201). Reuse stored questions and do not call AI. |
| GET /{quiz_id}/sessions | List session summaries, highest number first. |
| GET /{quiz_id}/sessions/{session_id} | Read progress or review a specific completed result. |
| POST /{quiz_id}/sessions/{session_id}/answers | Send `{"question_id":42,"user_answer":"B"}`. Returns 201 on grading or 200 on an identical replay. |
| POST /{quiz_id}/sessions/{session_id}/complete | Finalize the session and return detail. Repeating returns the original result. |

Omit the body or send `{}` for start, delete and complete. Reads, edits, deletion and completion return 200. For both lists use `page` (default 1) and `limit` (1–100, default 20) with `meta.pagination`. See Swagger's Practice quizzes group for exact schemas.

## All subjects and card metadata

Use `GET /api/v1/quizzes?status=IN_PROGRESS&page=1&limit=20` for the owner's cross-subject library. Omit status for all states. An optional positive `subject_id` filters by one owned subject. The existing subject-scoped list remains available. Filter before pagination, with creation time and quiz ID descending across all matching subjects. Soft-deleted papers are hidden.

Both lists and paper details include subject_id, subject_name, nullable subject_code, mcq_count and open_count. Fall back to the subject name if its code is missing. The counts reflect the actual fixed questions only. Each list entry includes completed_session_count separately from session_count. During retake #4, for example, the counts can be 3 and 4.

Each question in a paper detail includes `source_documents`, an array of objects such as `{"scan_id":6,"title":"Ch.06"}`. Show these as related documents. The list reflects current completed links in the same subject, restricted to the selected scan for DOCUMENT quizzes. It can be empty. It does not establish which text was used by the model.

## Generate

```json
{
  "source_type": "CONCEPT",
  "node_ids": [12, 18],
  "question_count": 10,
  "difficulty": 2,
  "question_types": ["MCQ", "SOCRATIC_OPEN"]
}
```

Choose 5 (default) or 10 questions. Use 1 for basic, 2 for application (default) or 3 for reasoning. The service requests Vietnamese content. Ask for either type or both (default). Each requested type appears at least once.

| source_type | Extra fields | Evidence |
| --- | --- | --- |
| SUBJECT | None | Active subject concepts |
| CONCEPT | node_ids, 1–50 unique IDs | Selected active graph nodes |
| DOCUMENT | scan_id | One completed scan, linked per-document notes and extracted Markdown when available |
| KNOWLEDGE_GAPS | None | GAP and FRAGILE concepts in learning path priority order |

For a long scan the service samples ten passages across the Markdown above 30,000 characters. Older scans without Markdown use their source notes. When more concepts are available than questions, sample across ordered IDs or take the first priority gaps. No page numbers are inferred. To generate a similar paper, POST the stored `source_config` to the base path. The source is revalidated and the new paper has a separate history.

## Standalone questions

Deploy the supporting AI service before the BE change. The backend sets `require_standalone=true` on generation only and validates `standalone_checked=true` before persistence. Do not send either field from Android. Explicit references to sibling questions also fail local validation. A failed review or unresolved dependency returns 502 without saving the draft. A timeout can return 504.

Budget one generation request and one isolated review per question. Each flagged item allows one stem repair and one fresh review. This checks for missing scenario data. It cannot guarantee that every wording is unambiguous. Existing papers, session history and retakes reuse stored questions without retroactive edits or new review calls.

## Progress, results and history

- Retain the returned session_id for writes. Resume via GET or POST sessions. Submit one final answer per question. MCQ accepts A–D. Open answers allow up to 4,000 characters. Keep unsent edits locally.
- Each accepted answer returns attempt, correct_answer, explanation and updated mastery. The attempt contains attempt_id, user_answer, is_correct, score (0–100), ai_feedback and timestamp. Replays do not create evidence. Answers cannot be edited after grading.
- Detail returns metadata, questions, nullable session, mastery and totals (correct, partial, incorrect, unanswered). Only graded questions expose keys during practice. Completed sessions also show skipped answers and explanations. Use the first unanswered question to resume.
- Complete after at least one graded answer. Unanswered questions count as zero for the quiz and create no mastery evidence. Score out of ten equals the sum of scores divided by ten times the question count. Each question has equal weight.
- Session summaries contain session_id, number, status, started_at, completed_at and score. All timestamps use UTC ISO 8601. The library returns session_count, latest_session, answered_count, best_score and change_from_first in points out of ten. The change is null while the latest session is open.
- Mastery uses the latest grade per distinct question and up to 999 prior questions for that node. A single low observation is FRAGILE. GAP requires at least two independent questions. The session records scores and statuses at start and after grading for each concept. Completed snapshots stay fixed.
- Use attempt_id for [Root Cause Analysis](LEARNING_PATH.md) or Tutor MISTAKE_REVIEW. Submit prerequisite probes through the originating session's answers route even after completion. They never increase paper length or change the final score. Flashcard generation can use CONCEPT with selected node_ids or KNOWLEDGE_GAPS for subject-wide review.

## Essay feedback and evidence

For an open practice answer the server requests detailed feedback as part of the same AI call. Read these fields under `attempt` in both the grading response and the session detail. Keep ai_feedback as a summary and fallback. Render correct_answer separately as the reference answer.

```json
{
  "score": 75,
  "ai_feedback": "Đúng nguyên lý, cần giải thích thêm.",
  "strengths": ["Nêu đúng thứ tự FIFO."],
  "missing_points": ["Chưa giải thích vì sao A được lấy ra trước B."]
}
```

Each list allows at most five points. Zero credit has no strengths. Full credit has no missing points. Partial credit has both. MCQs and older grades without structured data return empty arrays. Invalid upstream details fail grading before writes. Replays return stored feedback.

For each item in `mastery`, read `evidence_count` and `has_sufficient_evidence`. The latter is true at two or more distinct graded questions, regardless of the score. This indicator does not change mastery classification. The count starts with existing evidence, uses the latest submission per question and is capped at 1,000. Retaking a question replaces its grade without increasing the count. For historical snapshots predating these fields both values are null. Keep the existing status display when evidence availability is unknown.

## Errors

Expect 401 for missing credentials, 403 for another owner, 404 for missing or hidden resources, 422 for invalid selectors or no eligible concepts and 429 for diagnostic quota limits. AI failures return 502, 503 or 504. A failed grade does not consume a question.

Handle 409 for ALREADY_ANSWERED, QUIZ_COMPLETED, QUIZ_EMPTY, NODE_ARCHIVED, SCAN_NOT_COMPLETED, PREREQUISITE_CYCLE or DIAGNOSTIC_CHANGED. Refresh changed state before retrying. Start a retake only after the user requests it. Replaying a start after completion creates a new session.
