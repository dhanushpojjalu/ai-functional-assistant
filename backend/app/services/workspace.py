from sqlalchemy import text

from app.access_models import Permission, Role
from app.project_models import WorkspaceRepository, WorkspaceView
from app.services import access, projects
from app.services.index_jobs import SNAPSHOT

_REPOSITORY_SCOPE = """
    FROM afa.repositories r
    JOIN afa.projects p ON p.id = r.project_id
    LEFT JOIN afa.project_members m ON m.project_id = p.id AND m.user_id = :user_id
    WHERE r.disconnected_at IS NULL AND (:is_admin OR m.user_id IS NOT NULL)
"""


def get_workspace(connection, profile):
    access.require_permission(profile, Permission.PROJECT_READ)
    params = {"user_id": profile.id, "is_admin": profile.role == Role.ADMIN}
    authorized_projects = projects.list_projects(connection, profile)
    repositories = connection.execute(text("""
        SELECT r.*, p.name AS project_name
    """ + _REPOSITORY_SCOPE + " ORDER BY r.updated_at DESC, r.id"), params).mappings().all()
    jobs = connection.execute(text("""
        WITH visible AS (SELECT r.id
    """ + _REPOSITORY_SCOPE + """)
        SELECT count(*) AS analysis_jobs,
               count(*) FILTER (WHERE a.branch IS NOT NULL AND a.status IN ('queued', 'running')) AS active_analysis_jobs,
               count(*) FILTER (WHERE a.branch IS NOT NULL AND a.status = 'failed') AS failed_analysis_jobs,
               count(DISTINCT a.repository_id) FILTER (WHERE
    """ + SNAPSHOT + """) AS analyzed_repositories
        FROM afa.analysis_jobs a JOIN visible v ON v.id = a.repository_id
    """), params).mappings().one()
    return WorkspaceView(
        projects=authorized_projects,
        repositories=[WorkspaceRepository.model_validate(row) for row in repositories],
        connected_repositories=sum(project.connected_repositories for project in authorized_projects),
        **jobs,
    )
