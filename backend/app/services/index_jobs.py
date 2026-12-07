from uuid import uuid4

from sqlalchemy import text

from app.access_models import Permission
from app.index_models import AnalysisHistory, AnalysisJob
from app.services import access, projects, repositories

MANAGE = Permission.REPOSITORIES_MANAGE
ACTIVE = ("queued", "running")
_FROM = "FROM afa.analysis_jobs a JOIN afa.repositories r ON r.id = a.repository_id"
SNAPSHOT = """a.status = 'completed' AND a.reused_analysis_id IS NULL
    AND EXISTS (SELECT 1 FROM afa.code_chunks c WHERE c.analysis_id = a.id)"""


class IndexingError(RuntimeError):
    pass


def _require_public(repository):
    if repository.connection_status != "CONNECTED" or repository.visibility != "PUBLIC":
        raise access.AccessConflict("Validate a connected public repository before indexing.")


def enqueue(connection, profile, repository_id, model, retry_of=None):
    repository = repositories.get_repository(connection, profile, repository_id, MANAGE)
    actor = projects.lock_project(connection, profile, repository.project_id, MANAGE)
    repository = repositories.get_repository(connection, actor, repository_id, MANAGE)
    _require_public(repository)
    job_id = uuid4()
    row = connection.execute(text("""
        INSERT INTO afa.analysis_jobs (
            id, repository_id, version, branch, repository_version, embedding_model, status, stage, created_by, retry_of
        )
        VALUES (:id, :repository, :version, :branch, :repository_version, :model, 'queued', 'queued', :actor, :retry_of)
        ON CONFLICT (repository_id) WHERE branch IS NOT NULL AND status IN ('queued', 'running')
        DO NOTHING RETURNING *
    """), {
        "id": job_id, "version": str(job_id), "repository": repository_id, "branch": repository.branch,
        "repository_version": repository.updated_at, "model": model, "actor": actor.id, "retry_of": retry_of,
    }).mappings().one_or_none()
    if row is None:
        raise access.AccessConflict("An analysis job is already queued or running for this repository.")
    return AnalysisJob.model_validate({**row, "repository_name": repository.name})


def get_job(connection, profile, job_id, permission=Permission.PROJECT_READ):
    row = connection.execute(text(f"""
        SELECT a.*, r.name AS repository_name {_FROM} WHERE a.id = :id AND a.branch IS NOT NULL
    """), {"id": job_id}).mappings().one_or_none()
    if row is None:
        raise access.ResourceNotFound("Analysis job not found.")
    try:
        repositories.get_repository(connection, profile, row["repository_id"], permission)
    except access.ResourceNotFound:
        raise access.ResourceNotFound("Analysis job not found.") from None
    return AnalysisJob.model_validate(row)


def retry(connection, profile, job_id, model):
    original = get_job(connection, profile, job_id, MANAGE)
    if original.status != "failed":
        raise access.AccessConflict("Only failed analysis jobs can be retried.")
    return enqueue(connection, profile, original.repository_id, model, retry_of=original.id)


def history(connection, profile, *, repository_id=None, project_id=None, limit=20, offset=0):
    if repository_id is not None:
        repositories.get_repository(connection, profile, repository_id)
        scope = "r.id = :scope"
    else:
        access.require_project_access(connection, profile, project_id)
        scope = "r.project_id = :scope"
    params = {"scope": repository_id or project_id, "limit": limit + 1, "offset": offset}
    select = f"""
        SELECT a.*, r.name AS repository_name {_FROM}
        WHERE r.disconnected_at IS NULL AND a.branch IS NOT NULL AND {scope}
    """
    rows = connection.execute(text(select + """
        ORDER BY a.created_at DESC, a.id DESC LIMIT :limit OFFSET :offset
    """), params).mappings().all()
    active = connection.execute(text(select + """
        AND a.status IN ('queued', 'running')
        ORDER BY (a.status = 'running') DESC, a.created_at, a.id LIMIT 1
    """), params).mappings().one_or_none()
    latest = connection.execute(text(select + f"""
        AND {SNAPSHOT} ORDER BY a.finished_at DESC, a.id DESC LIMIT 1
    """), params).mappings().one_or_none()
    return AnalysisHistory(
        active=AnalysisJob.model_validate(active) if active else None,
        latest_completed=AnalysisJob.model_validate(latest) if latest else None,
        items=[AnalysisJob.model_validate(row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


def claim(connection, lease_seconds):
    # The lock makes recovery and claiming one short operation even with multiple worker containers.
    if not connection.execute(text("SELECT pg_try_advisory_xact_lock(574203, 5)")).scalar_one():
        return None
    connection.execute(text("""
        UPDATE afa.analysis_jobs SET status = 'failed', stage = 'failed', lease_until = NULL,
            finished_at = clock_timestamp(), error_message = 'The indexing worker was interrupted. Retry the job.'
        WHERE branch IS NOT NULL AND status = 'running' AND lease_until <= clock_timestamp()
    """))
    row = connection.execute(text("""
        WITH next_job AS (
            SELECT id FROM afa.analysis_jobs
            WHERE branch IS NOT NULL AND status = 'queued'
              AND NOT EXISTS (
                  SELECT 1 FROM afa.analysis_jobs WHERE branch IS NOT NULL AND status = 'running'
              )
            ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        UPDATE afa.analysis_jobs a SET status = 'running', stage = 'cloning', progress = 5,
            started_at = clock_timestamp(), lease_until = clock_timestamp() + make_interval(secs => :lease)
        FROM next_job WHERE a.id = next_job.id RETURNING a.*
    """), {"lease": lease_seconds}).mappings().one_or_none()
    return dict(row) if row else None


def current_repository(connection, job, *, lock=False):
    if job["created_by"] is None:
        raise IndexingError("The account that queued this job is unavailable.")
    try:
        actor = access.verified_profile(connection, job["created_by"])
        repository = repositories.get_repository(connection, actor, job["repository_id"], MANAGE)
        if lock:
            actor = projects.lock_project(connection, actor, repository.project_id, MANAGE)
            repository = repositories.get_repository(connection, actor, job["repository_id"], MANAGE)
        _require_public(repository)
    except (access.AccessDenied, access.ResourceNotFound, access.AccessConflict):
        raise IndexingError("The repository is no longer connected or available for indexing.") from None
    if repository.branch != job["branch"] or repository.updated_at != job["repository_version"]:
        raise IndexingError("The repository changed after this job was queued. Start a new analysis.")
    return repository


def renew(connection, job_id, lease, stage, progress, **values):
    fields = {
        "commit_sha", "index_key", "clone_bytes", "clone_ms", "extraction_ms",
        "files_discovered", "files_processed", "chunks_generated", "embeddings_generated", "embedding_ms",
    }
    if values.keys() - fields:
        raise ValueError("Invalid job progress fields.")
    assignment = ", ".join([f"{field} = :{field}" for field in values])
    if assignment:
        assignment = ", " + assignment
    changed = connection.execute(text("""
        UPDATE afa.analysis_jobs SET stage = :stage, progress = :progress,
            lease_until = clock_timestamp() + make_interval(secs => :lease)
    """ + assignment + """
        WHERE id = :id AND status = 'running' AND lease_until > clock_timestamp()
    """), {"id": job_id, "lease": lease, "stage": stage, "progress": progress, **values}).rowcount
    if changed != 1:
        raise IndexingError("The indexing worker lost its job lease. Retry the job.")


def compatible_snapshot(connection, job, key):
    return connection.execute(text(f"""
        SELECT a.id FROM afa.analysis_jobs a
        WHERE a.repository_id = :repository AND a.index_key = :key AND {SNAPSHOT}
    """), {"repository": job["repository_id"], "key": key}).scalar_one_or_none()


def complete(connection, job, reused=None):
    current_repository(connection, job, lock=True)
    row = connection.execute(text("""
        UPDATE afa.analysis_jobs a SET status = 'completed', stage = 'completed', progress = 100,
            finished_at = clock_timestamp(), lease_until = NULL, reused_analysis_id = :reused
        WHERE a.id = :id AND a.status = 'running' AND a.lease_until > clock_timestamp()
          AND (EXISTS (
              SELECT 1 FROM afa.analysis_jobs s WHERE s.id = :reused AND s.repository_id = a.repository_id
                AND s.status = 'completed' AND s.index_key = a.index_key AND s.reused_analysis_id IS NULL
          ) OR (
              a.chunks_generated > 0 AND a.chunks_generated = a.embeddings_generated
              AND a.chunks_generated = (SELECT count(*) FROM afa.code_chunks c WHERE c.analysis_id = a.id)
          ))
    """), {"id": job["id"], "reused": reused}).rowcount
    if row != 1:
        raise IndexingError("The analysis could not be published. Retry the job.")


def fail(connection, job_id, message):
    connection.execute(text("""
        UPDATE afa.analysis_jobs SET status = 'failed', stage = 'failed', error_message = :message,
            finished_at = clock_timestamp(), lease_until = NULL
        WHERE id = :id AND status = 'running'
    """), {"id": job_id, "message": message})
