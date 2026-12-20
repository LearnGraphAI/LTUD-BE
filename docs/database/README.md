# PostgreSQL Schema Registry

- Database: `learngraph_db`; schema: `public`; engine: PostgreSQL 17.
- Fresh database: `docker/init/001_schema.sql` creates 23 application tables and records `0015_quiz_feedback` in `alembic_version` within the same transaction. Never stamp a fresh snapshot again.
- Revision `0015_quiz_feedback` adds nullable feedback_details to [quiz attempts](quiz_attempts.md). Do not reconstruct feedback or evidence counts from newer answers. Downgrade refuses to discard recorded details.
- Revision `0014_quiz_sessions` follows `0014_merge_legacy_quiz` and adds [quizzes](quizzes.md) and [quiz sessions](quiz_sessions.md). Legacy attempts and probes retain null session links. The downgrade refuses to discard practice history.
- Revision `0014_merge_legacy_quiz` joins the historical local `0013_remove_quiz_management` revision with the flashcard chain. The original historical migration file is unavailable; its reconstructed revision has no schema operations. Databases at that revision receive `0012_flashcard_flow` and `0013_adaptive_cards` during upgrade.
- Revision `0013_adaptive_cards` adds generation_slot to [flashcards](flashcards.md) and failed_nodes to [generation jobs](flashcard_generation_jobs.md). Backfill failed_nodes from historical job counters. Keep existing cards in slot 1.
- Revision `0012_flashcard_flow` adds graph generation jobs, card provenance, SM-2 events and account reminder settings. Existing cards retain their schedules.
- Revision `0011_tutor_practice` adds nullable practice state to [tutor conversations](tutor_conversations.md). Existing threads start with no exercise.
- Revision `0010_tutor` follows `0009_root_cause`. It adds subject-owned conversations and ordered messages with citation snapshots.
- Revision `0009_root_cause` follows `0008_diagnostics`. It adds the analysis to [quiz attempts](quiz_attempts.md) and cross-concept probe links and reasons to [diagnostic questions](diagnostic_questions.md). All new columns are nullable.
- Revision `0008_diagnostics` follows `0007_merge_scan_flashcards`. It adds quiz grouping, follow-up links, question creation time and partial credit. Leave unknown legacy fields null.
- Existing database: back up the database and run `python -m flask --app run:app db upgrade`. The merge revision joins `0004_flashcards_table` and `0006_scan_previews`. Alembic applies the missing migrations from the other branch. Keep historical revision IDs unchanged.
- The upload branch adds R2 metadata and the third coordinate in `0003_graph_upload_columns`, then creates flashcards if absent in `0004_flashcards_table`. Upgrades retain the optional legacy `image_path` column where present.
- When adding migrations, update the snapshot DDL and revision marker together and compare both setup paths on disposable PostgreSQL databases.
- Revision `0006_scan_previews` adds resumable drafts and a durable R2 deletion queue.
- Revision `0005_scan_removal` adds edge provenance, per-source titles, legacy weights and node archival after `0004_summaries`.
- Migration history: reviewed baseline `0001_baseline`, `0002_timestamptz` for absolute timestamps, `0003_document_concepts` for scan provenance and `0004_summaries` for document and subject summaries. Stamp only a verified existing baseline.
- Read affected table files and their references. The template is not a physical table.
- Use TIMESTAMPTZ UTC instants, BIGINT identity IDs, JSONB for JSON fields, BOOLEAN for flags. Keep users.id as TEXT.
- Source DDL takes precedence for auth_provider default (GUEST).
- No application data is seeded. Auth credentials use private tables/columns.
- Do not expose shared guest_local identity across remote users.
- Cross-subject and graph invariants require service validation; JSON node IDs have no FK.

## Table index

- [users](users.md)
- [otp_challenges](otp_challenges.md)
- [password_reset_grants](password_reset_grants.md)
- [auth_sessions](auth_sessions.md)
- [auth_rate_limits](auth_rate_limits.md)
- [subjects](subjects.md)
- [document_scans](document_scans.md)
- [pending_storage_deletions](pending_storage_deletions.md)
- [document_concepts](document_concepts.md)
- [concept_nodes](concept_nodes.md)
- [concept_edges](concept_edges.md)
- [document_edges](document_edges.md)
- [quizzes](quizzes.md)
- [quiz_sessions](quiz_sessions.md)
- [diagnostic_questions](diagnostic_questions.md)
- [quiz_attempts](quiz_attempts.md)
- [study_sessions](study_sessions.md)
- [flashcards](flashcards.md)
- [flashcard_generation_jobs](flashcard_generation_jobs.md)
- [flashcard_reviews](flashcard_reviews.md)
- [flashcard_reminder_settings](flashcard_reminder_settings.md)
- [tutor_conversations](tutor_conversations.md)
- [tutor_messages](tutor_messages.md)

## Template

- [_table-template.md](_table-template.md)
