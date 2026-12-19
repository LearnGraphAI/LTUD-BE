# Table: document_concepts

## Metadata

- Physical table: `public.document_concepts` in `docker/init/001_schema.sql`.
- ORM: `DocumentConcept` in `app/models/learning.py`.
- Revision: `0003_document_concepts` created this table. `0005_scan_removal` adds source_title.
- Purpose: preserve the note and formula extracted for a concept within a scan.

## Columns and constraints

```sql
CREATE TABLE document_concepts (
    document_id BIGINT NOT NULL REFERENCES document_scans(id) ON DELETE CASCADE,
    node_id BIGINT NOT NULL REFERENCES concept_nodes(id) ON DELETE CASCADE,
    source_summary TEXT NOT NULL,
    source_title TEXT,
    source_formula_latex TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (document_id, node_id)
);
CREATE INDEX idx_document_concepts_node ON document_concepts(node_id);
```

## Primary key and indexes

- `document_concepts_pkey`: (document_id, node_id), both supplied by the service.
- `idx_document_concepts_node`: lookup sources by node_id.

## Outbound references

| FK | Column | Referenced table | Target | Cardinality | On delete | On update |
|---|---|---|---|---|---|---|
| document_concepts_document_id_fkey | document_id | [document_scans](document_scans.md) | id | N:1 | CASCADE | NO ACTION |
| document_concepts_node_id_fkey | node_id | [concept_nodes](concept_nodes.md) | id | N:1 | CASCADE | NO ACTION |

## Inbound references and ORM-only relationships

None.

## Business invariants and history

- Verify ownership and same subject before writing, and use a single transaction for the scan and graph.
- A commit replaces that scan's source set. Keep the first link timestamp on updates.
- Store source_title with each new note. Previously linked notes inherit the last known concept title.
- Rebuild combined summaries from original source notes. Never use the combined summary as a new scan note.
- Revision `0003_document_concepts` backfills only surviving same-subject document pointers with the
  current note, formula and node creation time. Historical edits and other scan associations cannot
  be inferred. Re-extract original documents to recover accurate source notes if needed.
- Downgrade drops all per-source records and retains the legacy aggregate and primary pointer.
