"""Track per-scan concept sources, including the known legacy source."""

from alembic import op

revision = "0003_document_concepts"
down_revision = "0002_timestamptz"
branch_labels = None
depends_on = None


def upgrade():
    # Fresh Docker volumes already contain the table from 001_schema.sql.
    op.execute("""
        CREATE TABLE IF NOT EXISTS document_concepts (
            document_id BIGINT NOT NULL REFERENCES document_scans(id) ON DELETE CASCADE,
            node_id BIGINT NOT NULL REFERENCES concept_nodes(id) ON DELETE CASCADE,
            source_summary TEXT NOT NULL,
            source_formula_latex TEXT,
            created_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (document_id, node_id)
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS idx_document_concepts_node ON document_concepts(node_id)")
    op.execute("""
        INSERT INTO document_concepts
            (document_id, node_id, source_summary, source_formula_latex, created_at)
        SELECT n.document_id, n.id, n.summary, n.formula_latex, n.created_at
        FROM concept_nodes n
        JOIN document_scans d ON d.id = n.document_id AND d.subject_id = n.subject_id
        ON CONFLICT (document_id, node_id) DO NOTHING
    """)


def downgrade():
    # Legacy nodes retain the aggregate and primary document, not individual sources.
    op.drop_table("document_concepts")
