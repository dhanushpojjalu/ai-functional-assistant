"""Add optional, private account profile details."""
from alembic import op

revision = "0009_profile_details"
down_revision = "0008_documents"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE afa.profiles
            ADD COLUMN phone_number varchar(32),
            ADD COLUMN designation varchar(100),
            ADD COLUMN department varchar(100)
    """)


def downgrade():
    raise RuntimeError("Automatic downgrade would discard saved profile details.")
