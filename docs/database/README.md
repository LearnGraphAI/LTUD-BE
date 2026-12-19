# PostgreSQL Schema Registry

- Database: `learngraph_db`; schema: `public`; engine: PostgreSQL 17.
- Baseline: `docker/init/001_schema.sql`; eight learning tables, four authentication tables and flashcards.
- Migration history: reviewed baseline `0001_baseline`, `0002_timestamptz` for absolute timestamps, `0003_graph_upload_columns` for existing databases with the older scan/graph schema, then `0004_flashcards_table` for databases created before flashcards were added to the initialization SQL. Stamp only a verified existing baseline.
- Read affected table files and their references. The template is not a physical table.
- Use TIMESTAMPTZ UTC instants, BIGINT identity IDs, JSONB for JSON fields, BOOLEAN for flags. Keep users.id as TEXT.
- Source DDL takes precedence for auth_provider default (GUEST).
- No seed data, cloud sync or file upload implementation is included. Auth credentials use private tables/columns.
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
- [concept_nodes](concept_nodes.md)
- [concept_edges](concept_edges.md)
- [diagnostic_questions](diagnostic_questions.md)
- [quiz_attempts](quiz_attempts.md)
- [study_sessions](study_sessions.md)
- [flashcards](flashcards.md)

## Template

- [_table-template.md](_table-template.md)
