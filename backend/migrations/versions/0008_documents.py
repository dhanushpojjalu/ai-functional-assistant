"""Private reproducible document exports."""
from alembic import op

revision = "0008_documents"
down_revision = "0007_impact_reports"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE afa.documents (
            id uuid PRIMARY KEY,
            project_id uuid NOT NULL REFERENCES afa.projects(id),
            user_id uuid NOT NULL REFERENCES afa.profiles(id),
            title text NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 120),
            kind text NOT NULL CHECK (kind IN ('impact','conversation','overview','rules','workflow')),
            format text NOT NULL CHECK (format IN ('docx','pdf')),
            impact_id uuid REFERENCES afa.impact_reports(id) ON DELETE CASCADE,
            conversation_id uuid REFERENCES afa.conversations(id) ON DELETE CASCADE,
            repository_ids uuid[] NOT NULL,
            snapshot_ids uuid[] NOT NULL,
            content jsonb NOT NULL CHECK (jsonb_typeof(content)='object'),
            status text NOT NULL DEFAULT 'ready' CHECK (status='ready'),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK ((kind='impact') = (impact_id IS NOT NULL)),
            CHECK ((kind='conversation') = (conversation_id IS NOT NULL))
        )
    """)
    op.execute("CREATE INDEX documents_history_idx ON afa.documents (user_id,project_id,updated_at DESC,id)")
    op.execute("CREATE INDEX documents_impact_idx ON afa.documents (impact_id) WHERE impact_id IS NOT NULL")
    op.execute("CREATE INDEX documents_conversation_idx ON afa.documents (conversation_id) WHERE conversation_id IS NOT NULL")
    op.execute("ALTER TABLE afa.documents ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON afa.documents FROM PUBLIC, anon, authenticated, service_role")


def downgrade():
    raise RuntimeError("Automatic downgrade would remove saved documents.")
