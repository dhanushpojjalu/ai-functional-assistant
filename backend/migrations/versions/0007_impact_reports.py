"""Private enhancement impact reports pinned to completed analyses."""
from alembic import op

revision = "0007_impact_reports"
down_revision = "0006_add_chat"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE afa.impact_reports (
            id uuid PRIMARY KEY,
            project_id uuid NOT NULL REFERENCES afa.projects(id),
            user_id uuid NOT NULL REFERENCES afa.profiles(id),
            request_id uuid NOT NULL,
            title text NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 120),
            requirement text NOT NULL CHECK (length(trim(requirement)) BETWEEN 8 AND 1600),
            repository_ids uuid[] CHECK (cardinality(repository_ids) BETWEEN 1 AND 20),
            snapshot_ids uuid[] NOT NULL CHECK (cardinality(snapshot_ids) > 0),
            result jsonb NOT NULL CHECK (jsonb_typeof(result) = 'object'),
            status text NOT NULL CHECK (status IN ('review_required','insufficient')),
            timings jsonb NOT NULL CHECK (jsonb_typeof(timings) = 'object'),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (user_id,project_id,request_id)
        )
    """)
    op.execute("CREATE INDEX impact_history_idx ON afa.impact_reports (user_id,project_id,updated_at DESC,id)")
    op.execute("ALTER TABLE afa.impact_reports ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON afa.impact_reports FROM PUBLIC, anon, authenticated, service_role")


def downgrade():
    raise RuntimeError("Automatic downgrade would delete impact reports.")
