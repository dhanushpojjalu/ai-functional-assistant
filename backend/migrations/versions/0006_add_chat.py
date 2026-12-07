"""Store project-scoped conversations and completed chat turns."""

from alembic import op

revision = "0006_add_chat"
down_revision = "0005_add_indexing_jobs"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE afa.conversations (
            id uuid PRIMARY KEY,
            project_id uuid NOT NULL REFERENCES afa.projects(id),
            user_id uuid NOT NULL REFERENCES afa.profiles(id) ON DELETE CASCADE,
            title text NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 120),
            repository_ids uuid[] CHECK (cardinality(repository_ids) BETWEEN 1 AND 20),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("""
        CREATE TABLE afa.messages (
            id uuid PRIMARY KEY,
            conversation_id uuid NOT NULL REFERENCES afa.conversations(id) ON DELETE CASCADE,
            request_id uuid NOT NULL,
            role text NOT NULL CHECK (role IN ('user', 'assistant')),
            content text NOT NULL CHECK (length(content) BETWEEN 1 AND 8192),
            status text NOT NULL CHECK (status IN ('question', 'answered', 'insufficient', 'no_analysis')),
            sources jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(sources) = 'array'),
            snapshot_ids uuid[] NOT NULL DEFAULT '{}',
            timings jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(timings) = 'object'),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (request_id, role),
            CHECK ((role = 'user') = (status = 'question'))
        )
    """)
    op.execute("CREATE INDEX conversations_owner_idx ON afa.conversations (user_id, project_id, updated_at DESC, id)")
    op.execute("CREATE INDEX messages_conversation_idx ON afa.messages (conversation_id, created_at DESC, id)")
    op.execute("ALTER TABLE afa.conversations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE afa.messages ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON afa.conversations, afa.messages FROM PUBLIC, anon, authenticated, service_role")


def downgrade():
    raise RuntimeError("Automatic downgrade would remove user conversations.")
