"""Associate registered repositories with private application projects."""

from alembic import op

revision = "0004_add_project_repositories"
down_revision = "0003_add_access_control"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE afa.repositories
            ADD COLUMN project_id uuid REFERENCES afa.projects(id),
            ADD COLUMN provider text CHECK (provider IN ('GITHUB', 'GITLAB')),
            ADD COLUMN provider_path text,
            ADD COLUMN url text,
            ADD COLUMN branch text,
            ADD COLUMN default_branch text,
            ADD COLUMN visibility text CHECK (visibility IN ('PUBLIC', 'PRIVATE', 'INTERNAL')),
            ADD COLUMN connection_status text NOT NULL DEFAULT 'NOT_VALIDATED'
                CHECK (connection_status IN ('NOT_VALIDATED', 'CONNECTED', 'VALIDATION_FAILED')),
            ADD COLUMN validation_error text,
            ADD COLUMN last_validated_at timestamptz,
            ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now(),
            ADD COLUMN disconnected_at timestamptz,
            ADD CONSTRAINT repositories_managed_details CHECK (
                (project_id IS NULL AND provider IS NULL AND provider_path IS NULL AND url IS NULL AND branch IS NULL)
                OR (project_id IS NOT NULL AND provider IS NOT NULL AND provider_path IS NOT NULL
                    AND url IS NOT NULL AND branch IS NOT NULL)
            )
    """)
    op.execute("""
        CREATE UNIQUE INDEX repositories_project_source_idx
        ON afa.repositories (project_id, provider, provider_path, branch)
        WHERE project_id IS NOT NULL
    """)
    op.execute("ALTER TABLE afa.repositories ENABLE ROW LEVEL SECURITY")


def downgrade():
    raise RuntimeError("Automatic downgrade would remove repository connection metadata.")
