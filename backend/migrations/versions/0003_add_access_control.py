"""Add profiles and project access in the private application schema."""

from alembic import op

revision = "0003_add_access_control"
down_revision = "0002_add_rag_storage"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE afa.profiles (
            id uuid PRIMARY KEY REFERENCES auth.users(id),
            name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100),
            email text NOT NULL CHECK (length(btrim(email)) BETWEEN 1 AND 320),
            role text NOT NULL DEFAULT 'VIEWER' CHECK (role IN ('ADMIN', 'PM', 'BA', 'VIEWER')),
            status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE afa.projects (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
            description text NOT NULL DEFAULT '' CHECK (length(description) <= 2000),
            created_by uuid NOT NULL REFERENCES afa.profiles(id),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE afa.project_members (
            project_id uuid NOT NULL REFERENCES afa.projects(id),
            user_id uuid NOT NULL REFERENCES afa.profiles(id),
            role text NOT NULL CHECK (role IN ('ADMIN', 'PM', 'BA', 'VIEWER')),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (project_id, user_id)
        )
    """)
    op.execute("CREATE INDEX projects_created_by_idx ON afa.projects (created_by)")
    op.execute("CREATE INDEX project_members_user_id_idx ON afa.project_members (user_id, project_id)")
    op.execute("CREATE INDEX profiles_created_at_idx ON afa.profiles (created_at DESC, id DESC)")
    op.execute("""
        CREATE INDEX profiles_approved_admin_idx ON afa.profiles (id)
        WHERE role = 'ADMIN' AND status = 'APPROVED'
    """)
    # The Auth service supplies the ID and email. Only bounded display text is read from metadata.
    op.execute("""
        CREATE FUNCTION afa.provision_auth_profile() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
        AS $body$
        BEGIN
            IF new.email IS NOT NULL AND length(btrim(new.email)) BETWEEN 1 AND 320 THEN
                INSERT INTO afa.profiles (id, name, email)
                VALUES (
                    new.id,
                    coalesce(nullif(left(btrim(
                        CASE WHEN jsonb_typeof(new.raw_user_meta_data -> 'name') = 'string'
                             THEN new.raw_user_meta_data ->> 'name' END
                    ), 100), ''), 'User'),
                    new.email
                )
                ON CONFLICT (id) DO NOTHING;
            END IF;
            RETURN new;
        END;
        $body$
    """)
    op.execute("REVOKE ALL ON FUNCTION afa.provision_auth_profile() FROM PUBLIC, anon, authenticated, service_role")
    op.execute("""
        CREATE TRIGGER afa_provision_auth_profile
        AFTER INSERT ON auth.users
        FOR EACH ROW EXECUTE FUNCTION afa.provision_auth_profile()
    """)
    for table in ("profiles", "projects", "project_members"):
        op.execute(f"ALTER TABLE afa.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON TABLE afa.{table} FROM PUBLIC, anon, authenticated, service_role")


def downgrade():
    raise RuntimeError("Automatic downgrade would remove profiles and project permissions.")
