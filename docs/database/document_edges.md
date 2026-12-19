# Table: document_edges

## Metadata

- Physical table: `public.document_edges` in `docker/init/001_schema.sql`.
- ORM: `DocumentEdge` in `app/models/learning.py`.
- Revision: `0005_scan_removal` after `0004_summaries`.
- Purpose: preserve a directed edge's individual weights by scan within one subject.

## Columns, keys and constraints

```sql
CREATE TABLE document_edges (
    document_id BIGINT NOT NULL REFERENCES document_scans(id) ON DELETE CASCADE,
    edge_id BIGINT NOT NULL REFERENCES concept_edges(id) ON DELETE CASCADE,
    source_weight DOUBLE PRECISION NOT NULL CHECK (source_weight BETWEEN 0 AND 1),
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (document_id, edge_id)
);
CREATE INDEX idx_document_edges_edge ON document_edges(edge_id);
```

- Primary key: `document_edges_pkey` (document_id, edge_id), both supplied by the service.
- `document_edges_source_weight_check` restricts the source weight to [0, 1].
- `idx_document_edges_edge` supports lookups across scans for one edge.
- created_at records the first association in UTC. Keep it on weight updates.

## Outbound references

| FK | Column | Referenced table | Target | Cardinality | On delete | On update |
|---|---|---|---|---|---|---|
| document_edges_document_id_fkey | document_id | [document_scans](document_scans.md) | id | N:1 | CASCADE | NO ACTION |
| document_edges_edge_id_fkey | edge_id | [concept_edges](concept_edges.md) | id | N:1 | CASCADE | NO ACTION |

## Inbound references and ORM-only relationships

None.

## Business invariants and history

- Validate subject ownership and both active endpoints in the service.
- Replace only the submitted document's contributions. Aggregate duplicate triplets by maximum weight.
- Remove edges when all known contributions disappear or either endpoint is retired.
- Revision `0005_scan_removal` only attributes a pre-existing edge to a scan when one completed
  scan exists for its subject and both endpoints are linked to that scan. Other historical weights
  stay on the edge as legacy_weight because their precise source is unknown.
- Downgrading loses source weights and archival visibility. Restore a verified backup to recover them.
