from sqlalchemy import text

from app.access_models import ROLE_PERMISSIONS, Permission, Role
from app.project_models import EligibleUserPage, Member, ProjectView
from app.services import access

_PROJECT_QUERY = """
    SELECT p.*, m.role AS membership_role,
        (SELECT count(*) FROM afa.repositories r
         WHERE r.project_id = p.id AND r.disconnected_at IS NULL
         AND r.connection_status = 'CONNECTED') AS connected_repositories,
        (SELECT count(*) FROM afa.repositories r
         WHERE r.project_id = p.id AND r.disconnected_at IS NULL) AS repository_count
    FROM afa.projects p
    LEFT JOIN afa.project_members m ON m.project_id = p.id AND m.user_id = :user_id
    WHERE (:is_admin OR m.user_id IS NOT NULL)
"""


def _project_view(row, profile):
    permissions = ROLE_PERMISSIONS[profile.role]
    if profile.role != Role.ADMIN:
        permissions = permissions & ROLE_PERMISSIONS[Role(row["membership_role"])]
    return ProjectView.model_validate({**row, "permissions": sorted(permissions)})


def list_projects(connection, profile):
    access.require_permission(profile, Permission.PROJECT_READ)
    rows = connection.execute(text(_PROJECT_QUERY + " ORDER BY p.name, p.id"), {
        "user_id": profile.id, "is_admin": profile.role == Role.ADMIN,
    }).mappings()
    return [_project_view(row, profile) for row in rows]


def get_project(connection, profile, project_id):
    access.require_permission(profile, Permission.PROJECT_READ)
    row = connection.execute(text(_PROJECT_QUERY + " AND p.id = :project_id"), {
        "user_id": profile.id, "is_admin": profile.role == Role.ADMIN, "project_id": project_id,
    }).mappings().one_or_none()
    if row is None:
        raise access.ResourceNotFound("Project not found.")
    return _project_view(row, profile)


def lock_project(connection, profile, project_id, permission):
    # A writer must still have access after any writer ahead of it commits.
    access.require_project_access(connection, profile, project_id, permission)
    connection.execute(text("SELECT id FROM afa.projects WHERE id = :id FOR UPDATE"), {"id": project_id})
    fresh = access.verified_profile(connection, profile.id)
    access.require_project_access(connection, fresh, project_id, permission)
    return fresh


def create_project(connection, profile, data):
    current = access.verified_profile(connection, profile.id)
    access.require_permission(current, Permission.PROJECT_MANAGE)
    project_id = connection.execute(text("""
        INSERT INTO afa.projects (name, description, created_by)
        VALUES (:name, :description, :creator) RETURNING id
    """), {"name": data.name, "description": data.description, "creator": current.id}).scalar_one()
    if current.role == Role.PM:
        connection.execute(text("""
            INSERT INTO afa.project_members (project_id, user_id, role) VALUES (:id, :creator, 'PM')
        """), {"id": project_id, "creator": current.id})
    return get_project(connection, current, project_id)


def update_project(connection, profile, project_id, data):
    current = lock_project(connection, profile, project_id, Permission.PROJECT_MANAGE)
    connection.execute(text("""
        UPDATE afa.projects SET name = coalesce(:name, name), description = coalesce(:description, description),
            updated_at = clock_timestamp() WHERE id = :id
    """), {"id": project_id, "name": data.name, "description": data.description})
    return get_project(connection, current, project_id)


_MEMBER_QUERY = """
    SELECT m.user_id, p.name, m.role, m.created_at, p.role AS account_role,
        (p.status = 'APPROVED' AND u.email_confirmed_at IS NOT NULL AND u.email IS NOT NULL) AS active
    FROM afa.project_members m
    JOIN afa.profiles p ON p.id = m.user_id
    JOIN auth.users u ON u.id = p.id
    WHERE m.project_id = :project_id
"""


def list_members(connection, profile, project_id):
    access.require_project_access(connection, profile, project_id, Permission.MEMBERS_MANAGE)
    rows = connection.execute(text(_MEMBER_QUERY + " ORDER BY p.name, m.user_id"), {"project_id": project_id}).mappings()
    return [Member.model_validate(row) for row in rows]


def _member_row(connection, ids):
    return connection.execute(text(_MEMBER_QUERY + " AND m.user_id = :user_id"), ids).mappings().one_or_none()


def _require_assignable(connection, user_id):
    target = connection.execute(text("""
        SELECT p.id FROM afa.profiles p JOIN auth.users u ON u.id = p.id
        WHERE p.id = :id AND p.status = 'APPROVED' AND u.email_confirmed_at IS NOT NULL
            AND u.email IS NOT NULL FOR SHARE OF p
    """), {"id": user_id}).scalar_one_or_none()
    if target is None:
        raise access.ResourceNotFound("Approved user not found. Check the account ID and approval status.")


def add_member(connection, profile, project_id, data):
    lock_project(connection, profile, project_id, Permission.MEMBERS_MANAGE)
    _require_assignable(connection, data.user_id)
    ids = {"project_id": project_id, "user_id": data.user_id}
    inserted = connection.execute(text("""
        INSERT INTO afa.project_members (project_id, user_id, role)
        VALUES (:project_id, :user_id, :role)
        ON CONFLICT (project_id, user_id) DO NOTHING RETURNING user_id
    """), {**ids, "role": data.role.value}).scalar_one_or_none()
    if inserted is None:
        raise access.AccessConflict("This user is already a project member.")
    return Member.model_validate(_member_row(connection, ids))


def _check_manager(connection, ids, role):
    row = _member_row(connection, ids)
    if row is None:
        raise access.ResourceNotFound("Project member not found.")
    if row["role"] == Role.PM and row["account_role"] == Role.PM and row["active"] and role != Role.PM:
        other = connection.execute(text("""
            SELECT EXISTS (
                SELECT 1 FROM afa.project_members m
                JOIN afa.profiles p ON p.id = m.user_id
                JOIN auth.users u ON u.id = p.id
                WHERE m.project_id = :project_id AND m.user_id <> :user_id
                  AND m.role = 'PM' AND p.role = 'PM' AND p.status = 'APPROVED'
                  AND u.email_confirmed_at IS NOT NULL AND u.email IS NOT NULL
            )
        """), ids).scalar_one()
        if not other:
            raise access.AccessConflict("Assign another approved project manager before removing this manager.")


def update_member(connection, profile, project_id, user_id, role):
    lock_project(connection, profile, project_id, Permission.MEMBERS_MANAGE)
    ids = {"project_id": project_id, "user_id": user_id}
    _check_manager(connection, ids, role)
    _require_assignable(connection, user_id)
    connection.execute(text("""
        UPDATE afa.project_members SET role = :role WHERE project_id = :project_id AND user_id = :user_id
    """), {**ids, "role": role.value})
    return Member.model_validate(_member_row(connection, ids))


def remove_member(connection, profile, project_id, user_id):
    lock_project(connection, profile, project_id, Permission.MEMBERS_MANAGE)
    ids = {"project_id": project_id, "user_id": user_id}
    _check_manager(connection, ids, None)
    connection.execute(text("""
        DELETE FROM afa.project_members WHERE project_id = :project_id AND user_id = :user_id
    """), ids)


def search_eligible_users(connection, profile, project_id, search):
    access.require_project_access(connection, profile, project_id, Permission.MEMBERS_MANAGE)
    rows = connection.execute(text("""
        SELECT p.id, p.name, p.role, CASE WHEN :see_email THEN p.email END AS email
        FROM afa.profiles p
        JOIN auth.users u ON u.id = p.id
        WHERE p.status = 'APPROVED' AND u.email_confirmed_at IS NOT NULL AND u.email IS NOT NULL
          AND (strpos(lower(p.name), lower(:query)) > 0
               OR (:see_email AND strpos(lower(p.email), lower(:query)) > 0))
          AND NOT EXISTS (
              SELECT 1 FROM afa.project_members m WHERE m.project_id = :project_id AND m.user_id = p.id
          )
        ORDER BY lower(p.name), p.id
        LIMIT :limit OFFSET :offset
    """), {
        "see_email": profile.role == Role.ADMIN, "project_id": project_id, "query": search.query,
        "limit": search.limit + 1, "offset": search.offset,
    }).mappings().all()
    return EligibleUserPage(
        items=rows[:search.limit],
        next_offset=search.offset + search.limit if len(rows) > search.limit else None,
    )
