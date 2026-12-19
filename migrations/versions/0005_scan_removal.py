"""Record edge weights and concept titles per scan, support archiving reviewed nodes."""

from alembic import op

revision = "0005_scan_removal"
down_revision = "0004_summaries"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE concept_nodes ADD COLUMN IF NOT EXISTS is_archived BOOLEAN NOT NULL DEFAULT FALSE")
    op.execute("ALTER TABLE document_concepts ADD COLUMN IF NOT EXISTS source_title TEXT")
    op.execute("ALTER TABLE concept_edges ADD COLUMN IF NOT EXISTS legacy_weight DOUBLE PRECISION")
    op.execute("""
        CREATE TABLE IF NOT EXISTS document_edges (
            document_id BIGINT NOT NULL REFERENCES document_scans(id) ON DELETE CASCADE,
            edge_id BIGINT NOT NULL REFERENCES concept_edges(id) ON DELETE CASCADE,
            source_weight DOUBLE PRECISION NOT NULL CHECK (source_weight BETWEEN 0 AND 1),
            created_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (document_id, edge_id)
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS idx_document_edges_edge ON document_edges(edge_id)")
    op.execute("""
        UPDATE document_concepts dc SET source_title = n.title
        FROM concept_nodes n JOIN document_scans d ON n.subject_id = d.subject_id
        WHERE dc.document_id = d.id AND dc.node_id = n.id AND dc.source_title IS NULL
    """)
    # Old graphs lack per-scan weights. Only infer a source for a single-document
    # subject when that document actually contains both endpoints.
    op.execute("""
        INSERT INTO document_edges (document_id, edge_id, source_weight, created_at)
        SELECT d.id, e.id, e.weight, d.created_at
        FROM concept_edges e JOIN document_scans d ON d.subject_id = e.subject_id
        JOIN document_concepts a ON a.document_id = d.id AND a.node_id = e.source_node_id
        JOIN document_concepts b ON b.document_id = d.id AND b.node_id = e.target_node_id
        WHERE d.status = 'COMPLETED' AND e.weight BETWEEN 0 AND 1
          AND NOT EXISTS (SELECT 1 FROM document_scans other WHERE other.subject_id = d.subject_id
                          AND other.status = 'COMPLETED' AND other.id <> d.id)
          AND NOT EXISTS (SELECT 1 FROM document_edges de WHERE de.edge_id = e.id)
    """)
    op.execute("""
        UPDATE concept_edges e SET legacy_weight = e.weight
        WHERE legacy_weight IS NULL AND NOT EXISTS (SELECT 1 FROM document_edges de WHERE de.edge_id = e.id)
    """)


def downgrade():
    op.drop_table("document_edges")
    op.drop_column("concept_edges", "legacy_weight")
    op.drop_column("document_concepts", "source_title")
    op.drop_column("concept_nodes", "is_archived")
