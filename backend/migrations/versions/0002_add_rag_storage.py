"""Add private repository, analysis and vector storage."""

from alembic import op

revision = "0002_add_rag_storage"
down_revision = "0001_enable_vector"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE SCHEMA afa")
    op.execute("REVOKE ALL ON SCHEMA afa FROM PUBLIC, anon, authenticated, service_role")
    op.execute("""
        CREATE TABLE afa.repositories (
            id uuid PRIMARY KEY,
            identity text UNIQUE NOT NULL,
            name text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE afa.analysis_jobs (
            id uuid PRIMARY KEY,
            repository_id uuid NOT NULL REFERENCES afa.repositories(id),
            version text NOT NULL,
            commit_sha text,
            embedding_model text NOT NULL,
            status text NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (repository_id, version)
        )
    """)
    op.execute("""
        DO $migration$
        DECLARE vector_schema text;
        BEGIN
            SELECT n.nspname INTO STRICT vector_schema
            FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
            WHERE e.extname = 'vector';
            EXECUTE replace($ddl$
        CREATE TABLE afa.code_chunks (
            id uuid PRIMARY KEY,
            analysis_id uuid NOT NULL REFERENCES afa.analysis_jobs(id),
            file_path text NOT NULL,
            start_line integer NOT NULL CHECK (start_line > 0),
            end_line integer NOT NULL CHECK (end_line >= start_line),
            content text NOT NULL CHECK (length(content) > 0),
            embedding __vector_schema__.vector(1024) NOT NULL
        )
            $ddl$, '__vector_schema__', quote_ident(vector_schema));
        END;
        $migration$
    """)
    op.execute("CREATE INDEX code_chunks_analysis_id_idx ON afa.code_chunks (analysis_id)")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA afa FROM PUBLIC, anon, authenticated, service_role")


def downgrade():
    raise RuntimeError("Automatic downgrade would remove repository analysis data.")
