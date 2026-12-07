from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.access_models import Permission
from app.project_models import Repository
from app.services import access, projects
from app.services.repository_providers import Validation, parse_source

_VISIBLE = "project_id IS NOT NULL AND disconnected_at IS NULL"
_MANAGE = Permission.REPOSITORIES_MANAGE
_DUPLICATE = "This repository and branch already exist in the project."


def list_repositories(connection, profile, project_id):
    access.require_project_access(connection, profile, project_id)
    rows = connection.execute(text(f"""
        SELECT * FROM afa.repositories WHERE project_id = :project_id AND {_VISIBLE}
        ORDER BY name, branch, id
    """), {"project_id": project_id}).mappings()
    return [Repository.model_validate(row) for row in rows]


def get_repository(connection, profile, repository_id, permission=Permission.PROJECT_READ):
    access.require_permission(profile, Permission.PROJECT_READ)
    row = connection.execute(text(f"""
        SELECT * FROM afa.repositories WHERE id = :id AND {_VISIBLE}
    """), {"id": repository_id}).mappings().one_or_none()
    if row is None:
        raise access.ResourceNotFound("Repository not found.")
    try:
        access.require_project_access(connection, profile, row["project_id"], permission)
    except access.ResourceNotFound:
        raise access.ResourceNotFound("Repository not found.") from None
    return Repository.model_validate(row)


def _values(validation):
    source = validation.source
    return {
        "provider": source.provider.value, "path": source.path, "url": source.url,
        "branch": source.branch, "name": source.name, "default_branch": validation.default_branch,
        "visibility": validation.visibility, "status": validation.status, "error": validation.error,
    }


def register(engine, profile, project_id, data, provider):
    with engine.connect() as connection:
        access.require_project_access(connection, profile, project_id, _MANAGE)
    source = parse_source(data.provider, data.url, data.branch)
    validation = provider.validate(project_id, source)
    with engine.begin() as connection:
        projects.lock_project(connection, profile, project_id, _MANAGE)
        repository_id = uuid4()
        row = connection.execute(text("""
            INSERT INTO afa.repositories AS r
                (id, identity, project_id, provider, provider_path, url, branch, name, default_branch,
                 visibility, connection_status, validation_error, last_validated_at)
            VALUES (:id, :identity, :project_id, :provider, :path, :url, :branch, :name, :default_branch,
                    :visibility, :status, :error, clock_timestamp())
            ON CONFLICT (project_id, provider, provider_path, branch) WHERE project_id IS NOT NULL
            DO UPDATE SET disconnected_at = NULL, url = excluded.url, name = excluded.name,
                visibility = excluded.visibility, connection_status = excluded.connection_status,
                validation_error = excluded.validation_error, default_branch = excluded.default_branch,
                last_validated_at = excluded.last_validated_at, updated_at = clock_timestamp()
            WHERE r.disconnected_at IS NOT NULL RETURNING *
        """), {
            **_values(validation), "id": repository_id, "identity": f"managed:{repository_id}", "project_id": project_id,
        }).mappings().one_or_none()
        if row is None:
            raise access.AccessConflict(_DUPLICATE)
        return Repository.model_validate(row)


def _write_validation(connection, repository_id, validation):
    try:
        row = connection.execute(text("""
            UPDATE afa.repositories SET provider = :provider, provider_path = :path, url = :url, branch = :branch,
                name = :name, default_branch = :default_branch, visibility = :visibility, connection_status = :status,
                validation_error = :error, last_validated_at = CASE WHEN :status = 'NOT_VALIDATED'
                THEN NULL ELSE clock_timestamp() END, updated_at = clock_timestamp()
            WHERE id = :id RETURNING *
        """), {**_values(validation), "id": repository_id}).mappings().one()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != "repositories_project_source_idx":
            raise
        raise access.AccessConflict(_DUPLICATE) from None
    return Repository.model_validate(row)


def update(connection, profile, repository_id, data):
    current = get_repository(connection, profile, repository_id, _MANAGE)
    actor = projects.lock_project(connection, profile, current.project_id, _MANAGE)
    current = get_repository(connection, actor, repository_id, _MANAGE)
    source = parse_source(data.provider or current.provider, data.url or current.url, data.branch or current.branch)
    if (source.provider, source.url, source.branch) == (current.provider, current.url, current.branch):
        return current
    has_analysis = connection.execute(text("""
        SELECT EXISTS (SELECT 1 FROM afa.analysis_jobs WHERE repository_id = :id)
    """), {"id": repository_id}).scalar_one()
    if has_analysis:
        raise access.AccessConflict("Disconnect this repository and register a new source to retain its analysis history.")
    return _write_validation(connection, repository_id, Validation(source, "NOT_VALIDATED"))


def revalidate(engine, profile, repository_id, provider):
    with engine.connect() as connection:
        snapshot = get_repository(connection, profile, repository_id, _MANAGE)
    source = parse_source(snapshot.provider, snapshot.url, snapshot.branch)
    validation = provider.validate(snapshot.project_id, source)
    with engine.begin() as connection:
        actor = projects.lock_project(connection, profile, snapshot.project_id, _MANAGE)
        current = get_repository(connection, actor, repository_id, _MANAGE)
        if current.updated_at != snapshot.updated_at:
            raise access.AccessConflict("Repository changed during validation. Try again.")
        if getattr(validation, "rate_limited", False) and current.connection_status == "CONNECTED":
            return current.model_copy(update={"validation_error": validation.error})
        return _write_validation(connection, repository_id, validation)


def disconnect(connection, profile, repository_id):
    repository = get_repository(connection, profile, repository_id, _MANAGE)
    actor = projects.lock_project(connection, profile, repository.project_id, _MANAGE)
    get_repository(connection, actor, repository_id, _MANAGE)
    connection.execute(text("""
        UPDATE afa.repositories SET disconnected_at = clock_timestamp(), updated_at = clock_timestamp()
        WHERE id = :id
    """), {"id": repository_id})
