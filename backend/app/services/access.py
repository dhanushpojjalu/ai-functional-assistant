from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.access_models import ROLE_PERMISSIONS, AdminProfile, Permission, Profile, Project, Role, Status


class AccessDenied(Exception):
    pass


class ResourceNotFound(Exception):
    pass


class AccessConflict(Exception):
    pass


# Serialize all administrator-changing operations, including the first bootstrap.
_ADMIN_LOCK = text("SELECT pg_advisory_xact_lock(17340723, 3)")


def verified_profile(connection: Connection, user_id: UUID) -> Profile:
    # Legacy accounts get defaults the first time a verified user signs in.
    connection.execute(text("""
        INSERT INTO afa.profiles (id, name, email)
        SELECT id, coalesce(nullif(left(btrim(
            CASE WHEN jsonb_typeof(raw_user_meta_data -> 'name') = 'string'
                 THEN raw_user_meta_data ->> 'name' END
        ), 100), ''), 'User'), email
        FROM auth.users
        WHERE id = :id AND email_confirmed_at IS NOT NULL AND email IS NOT NULL
        ON CONFLICT (id) DO UPDATE SET email = excluded.email, updated_at = now()
        WHERE afa.profiles.email IS DISTINCT FROM excluded.email
    """), {"id": user_id})
    row = connection.execute(text("""
        SELECT p.* FROM afa.profiles p JOIN auth.users u ON u.id = p.id
        WHERE p.id = :id AND u.email_confirmed_at IS NOT NULL AND u.email IS NOT NULL
    """), {"id": user_id}).mappings().one_or_none()
    if row is None:
        raise AccessDenied("Confirm your email before using the application.")
    return Profile.model_validate(row)


def require_permission(profile: Profile, permission: Permission):
    if profile.status != Status.APPROVED:
        raise AccessDenied("An approved account is required.")
    if permission not in ROLE_PERMISSIONS[profile.role]:
        raise AccessDenied("You do not have permission for this operation.")


def list_users(connection: Connection, *, offset: int, limit: int, query: str = "", status: Status | None = None):
    rows = connection.execute(text("""
        SELECT p.*, (u.email_confirmed_at IS NOT NULL) AS email_verified
        FROM afa.profiles p JOIN auth.users u ON u.id = p.id
        WHERE p.status = coalesce(CAST(:status AS text), p.status)
          AND (strpos(lower(p.name), lower(:query)) > 0 OR strpos(lower(p.email), lower(:query)) > 0)
        ORDER BY p.created_at DESC, p.id DESC
        OFFSET :offset LIMIT :limit
    """), {"offset": offset, "limit": limit, "query": query, "status": status}).mappings()
    return [AdminProfile.model_validate(row) for row in rows]


def _admin_count(connection):
    return connection.execute(text("""
        SELECT count(*) FROM afa.profiles p JOIN auth.users u ON u.id = p.id
        WHERE p.role = 'ADMIN' AND p.status = 'APPROVED'
        AND u.email_confirmed_at IS NOT NULL AND u.email IS NOT NULL
    """)).scalar_one()


def _update_profile(connection, user_id, role, status):
    row = connection.execute(text("""
        UPDATE afa.profiles SET role = :role, status = :status, updated_at = now()
        WHERE id = :id RETURNING *
    """), {"id": user_id, "role": role.value, "status": status.value}).mappings().one()
    return Profile.model_validate(row)


def change_user(connection: Connection, actor_id: UUID, user_id: UUID, *, role=None, status=None):
    connection.execute(_ADMIN_LOCK)
    # Recheck the actor after taking the lock, in case another admin changed their access.
    require_permission(verified_profile(connection, actor_id), Permission.USER_ADMIN)
    row = connection.execute(text("""
        SELECT p.*, (u.email_confirmed_at IS NOT NULL AND u.email IS NOT NULL) AS email_verified
        FROM afa.profiles p JOIN auth.users u ON u.id = p.id
        WHERE p.id = :id
    """), {"id": user_id}).mappings().one_or_none()
    if row is None:
        raise ResourceNotFound("User not found.")
    target = Profile.model_validate(row)
    next_role, next_status = role or target.role, status or target.status
    if next_status == Status.APPROVED and not row["email_verified"]:
        raise AccessConflict("This user must confirm their email before approval.")
    if (
        row["email_verified"] and target.role == Role.ADMIN and target.status == Status.APPROVED
        and (next_role, next_status) != (Role.ADMIN, Status.APPROVED)
        and _admin_count(connection) <= 1
    ):
        raise AccessConflict("The last approved administrator must retain access.")
    if (next_role, next_status) == (target.role, target.status):
        return target
    return _update_profile(connection, user_id, next_role, next_status)


def bootstrap_admin(connection: Connection, user_id: UUID):
    connection.execute(_ADMIN_LOCK)
    target = verified_profile(connection, user_id)
    if target.role == Role.ADMIN and target.status == Status.APPROVED:
        return target
    if _admin_count(connection):
        raise AccessConflict("An approved administrator already exists.")
    if target.status == Status.REJECTED:
        raise AccessConflict("Select a verified account that has not been rejected.")
    return _update_profile(connection, user_id, Role.ADMIN, Status.APPROVED)


def list_projects(connection: Connection, profile: Profile):
    require_permission(profile, Permission.PROJECT_READ)
    if profile.role == Role.ADMIN:
        statement = text("SELECT * FROM afa.projects ORDER BY name, id")
    else:
        statement = text("""
            SELECT p.* FROM afa.projects p
            JOIN afa.project_members m ON p.id = m.project_id
            WHERE m.user_id = :user_id
            ORDER BY p.name, p.id
        """)
    return [
        Project.model_validate(row)
        for row in connection.execute(statement, {"user_id": profile.id}).mappings()
    ]


def require_project_access(connection: Connection, profile: Profile, project_id: UUID,
                           permission: Permission = Permission.PROJECT_READ) -> Project:
    require_permission(profile, Permission.PROJECT_READ)
    row = connection.execute(text("""
        SELECT p.*, m.role AS member_role FROM afa.projects p
        LEFT JOIN afa.project_members m ON m.project_id = p.id AND m.user_id = :user_id
        WHERE p.id = :project_id AND (:is_admin OR m.user_id IS NOT NULL)
    """), {
        "user_id": profile.id, "project_id": project_id, "is_admin": profile.role == Role.ADMIN,
    }).mappings().one_or_none()
    if row is None:
        raise ResourceNotFound("Project not found.")
    require_permission(profile, permission)
    if profile.role != Role.ADMIN and permission not in ROLE_PERMISSIONS[Role(row["member_role"])]:
        raise AccessDenied("Your project role does not allow this operation.")
    return Project.model_validate(row)
