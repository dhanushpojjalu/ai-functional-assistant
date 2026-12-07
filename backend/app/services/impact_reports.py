from json import dumps
from uuid import uuid4

from sqlalchemy import text

from app.access_models import Permission
from app.impact_models import ImpactReport, ReportSummary
from app.services import access, chat_history, impact, projects, vector_store

PERMISSION = Permission.IMPACT_RUN


def _visible(connection, project, ids):
    return {s.id for s in vector_store.project_snapshots(connection, project, snapshot_ids=list(ids))}


def _load(connection, actor, report_id, *, lock=False):
    access.require_permission(actor, PERMISSION)
    params = {"id": report_id, "owner": actor.id}
    project = connection.scalar(text("SELECT project_id FROM afa.impact_reports WHERE id=:id AND user_id=:owner"), params)
    if project is None:
        raise access.ResourceNotFound("Impact report not found.")
    if lock:
        projects.lock_project(connection, actor, project, PERMISSION)
    else:
        access.require_project_access(connection, actor, project, PERMISSION)
    row = connection.execute(text("SELECT * FROM afa.impact_reports WHERE id=:id AND user_id=:owner"), params).mappings().one_or_none()
    if row is None or set(row["snapshot_ids"]) != _visible(connection, project, row["snapshot_ids"]):
        raise access.ResourceNotFound("Impact report or its sources are unavailable.")
    return ImpactReport.model_validate(row)


def history(connection, actor, project, limit, offset):
    access.require_project_access(connection, actor, project, PERMISSION)
    rows = connection.execute(text(f"""
        SELECT i.id, i.project_id, i.title, i.status, i.created_at, i.updated_at FROM afa.impact_reports i
        WHERE i.project_id=:project AND i.user_id=:owner AND NOT EXISTS (
            SELECT 1 FROM unnest(i.snapshot_ids) AS pinned(id) WHERE NOT EXISTS (
                SELECT 1 FROM afa.analysis_jobs a JOIN afa.repositories r ON r.id=a.repository_id
                WHERE a.id=pinned.id AND r.project_id=i.project_id AND {vector_store._VALID_SNAPSHOT}
            )
        ) ORDER BY i.updated_at DESC,i.id DESC LIMIT :limit OFFSET :offset
    """), {"project": project, "owner": actor.id, "limit": limit, "offset": offset}).mappings().all()
    return [ReportSummary.model_validate(r) for r in rows]


def change(connection, actor, report_id, title=None):
    _load(connection, actor, report_id, lock=True)
    params = {"id": report_id, "owner": actor.id, "title": title}
    if title is None:
        connection.execute(text("DELETE FROM afa.impact_reports WHERE id=:id AND user_id=:owner"), params)
        return
    connection.execute(text("""
        UPDATE afa.impact_reports SET title=:title, updated_at=clock_timestamp() WHERE id=:id AND user_id=:owner
    """), params)
    return _load(connection, actor, report_id)


def _retry(connection, actor, project, data):
    report_id = connection.scalar(text("""
        SELECT id FROM afa.impact_reports WHERE project_id=:project AND user_id=:owner AND request_id=:request
    """), {"project": project, "owner": actor.id, "request": data.request_id})
    if report_id:
        report = _load(connection, actor, report_id)
        if report.requirement != data.requirement or set(report.repository_ids or []) != set(data.repository_ids or []):
            raise access.AccessConflict("This request identifier already belongs to another report.")
        return report


def generate(engine, shared, settings, ollama, profile, project, data):
    with engine.connect() as c:
        actor = access.verified_profile(c, profile.id)
        access.require_project_access(c, actor, project, PERMISSION)
        existing = _retry(c, actor, project, data)
        if existing:
            return existing
        snapshots = chat_history.resolve_scope(c, project, settings.ollama_embed_model, data.repository_ids)
        if not snapshots:
            raise access.AccessConflict("Connect and analyze a repository before requesting a report.")
    result, timings = impact.analyze(engine, shared, settings, ollama, project, snapshots, data.requirement)
    ids = [s.id for s in snapshots]
    with engine.begin() as c:
        actor = projects.lock_project(c, actor, project, PERMISSION)
        c.execute(text("SELECT id FROM afa.profiles WHERE id=:id FOR SHARE"), {"id": actor.id})
        access.require_project_access(c, access.verified_profile(c, actor.id), project, PERMISSION)
        existing = _retry(c, actor, project, data)
        if existing:
            return existing
        if _visible(c, project, ids) != set(ids):
            raise access.AccessConflict("Source access changed during analysis. Try again.")
        row = c.execute(text("""
            INSERT INTO afa.impact_reports
                (id, project_id, user_id, request_id, title, requirement, repository_ids, snapshot_ids, result, status, timings)
            VALUES (:id,:project,:owner,:request,:title,:requirement,:repos,:snapshots,
                    CAST(:result AS jsonb),:status,CAST(:timings AS jsonb)) RETURNING *
        """), {"id": uuid4(), "project": project, "owner": actor.id, "request": data.request_id,
               "title": data.title or " ".join(data.requirement.split())[:100], "requirement": data.requirement,
               "repos": data.repository_ids, "snapshots": ids, "result": result.model_dump_json(),
               "status": "review_required" if result.sources else "insufficient", "timings": dumps(timings)}).mappings().one()
        return ImpactReport.model_validate(row)
