"""Add durable indexing state while retaining existing analysis snapshots."""

from alembic import op

revision = "0005_add_indexing_jobs"
down_revision = "0004_add_project_repositories"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE afa.analysis_jobs
            ADD COLUMN branch text,
            ADD COLUMN repository_version timestamptz,
            ADD COLUMN stage text CHECK (stage IN ('queued', 'cloning', 'extracting', 'embedding', 'completed', 'failed')),
            ADD COLUMN progress smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
            ADD COLUMN files_discovered integer NOT NULL DEFAULT 0 CHECK (files_discovered >= 0),
            ADD COLUMN files_processed integer NOT NULL DEFAULT 0 CHECK (files_processed BETWEEN 0 AND files_discovered),
            ADD COLUMN chunks_generated integer NOT NULL DEFAULT 0 CHECK (chunks_generated >= 0),
            ADD COLUMN embeddings_generated integer NOT NULL DEFAULT 0 CHECK (embeddings_generated BETWEEN 0 AND chunks_generated),
            ADD COLUMN error_message text CHECK (length(error_message) <= 240),
            ADD COLUMN created_by uuid REFERENCES afa.profiles(id) ON DELETE SET NULL,
            ADD COLUMN started_at timestamptz,
            ADD COLUMN finished_at timestamptz,
            ADD COLUMN lease_until timestamptz,
            ADD COLUMN retry_of uuid REFERENCES afa.analysis_jobs(id),
            ADD COLUMN reused_analysis_id uuid REFERENCES afa.analysis_jobs(id),
            ADD COLUMN index_key text,
            ADD COLUMN clone_bytes bigint CHECK (clone_bytes >= 0),
            ADD COLUMN clone_ms integer CHECK (clone_ms >= 0),
            ADD COLUMN extraction_ms integer CHECK (extraction_ms >= 0),
            ADD COLUMN embedding_ms integer CHECK (embedding_ms >= 0),
            ADD CONSTRAINT managed_indexing_state CHECK (
                branch IS NULL OR (
                    repository_version IS NOT NULL AND stage IS NOT NULL
                    AND (status = 'running') = (lease_until IS NOT NULL)
                    AND (status IN ('completed', 'failed')) = (finished_at IS NOT NULL)
                    AND (status <> 'completed' OR (progress = 100 AND commit_sha IS NOT NULL AND index_key IS NOT NULL))
                )
            )
    """)
    op.execute("""
        CREATE UNIQUE INDEX analysis_jobs_active_repository_idx ON afa.analysis_jobs (repository_id)
        WHERE branch IS NOT NULL AND status IN ('queued', 'running')
    """)
    op.execute("""
        CREATE UNIQUE INDEX analysis_jobs_one_running_idx ON afa.analysis_jobs ((true))
        WHERE branch IS NOT NULL AND status = 'running'
    """)
    op.execute("""
        CREATE INDEX analysis_jobs_queue_idx ON afa.analysis_jobs (created_at, id)
        WHERE branch IS NOT NULL AND status = 'queued'
    """)
    op.execute("""
        CREATE INDEX analysis_jobs_history_idx ON afa.analysis_jobs (repository_id, created_at DESC, id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX analysis_jobs_compatible_snapshot_idx ON afa.analysis_jobs (repository_id, index_key)
        WHERE branch IS NOT NULL AND status = 'completed' AND reused_analysis_id IS NULL
    """)


def downgrade():
    raise RuntimeError("Automatic downgrade would remove persisted indexing history.")
