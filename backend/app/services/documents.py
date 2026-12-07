from uuid import uuid4

from sqlalchemy import text

from app.access_models import Permission
from app.document_models import DocumentDetail, DocumentSummary
from app.services import access, document_content, projects, vector_store

PERMISSION = Permission.DOCUMENT_EXPORT
# The same visibility predicate protects metadata, preview, mutations and download.
_VISIBLE = f"""
    NOT EXISTS (SELECT 1 FROM unnest(d.repository_ids) pin(id) WHERE NOT EXISTS (
        SELECT 1 FROM afa.repositories r WHERE r.id=pin.id AND r.project_id=d.project_id
        AND r.disconnected_at IS NULL AND r.connection_status='CONNECTED'))
    AND NOT EXISTS (SELECT 1 FROM unnest(d.snapshot_ids) pin(id) WHERE NOT EXISTS (
        SELECT 1 FROM afa.analysis_jobs a JOIN afa.repositories r ON r.id=a.repository_id
        WHERE a.id=pin.id AND r.project_id=d.project_id AND {vector_store._VALID_SNAPSHOT}))
"""


def history(c, actor, project, limit, offset):
    access.require_project_access(c, actor, project, PERMISSION)
    rows = c.execute(text(f"""
        SELECT id,project_id,title,kind,format,status,created_at,updated_at FROM afa.documents d
        WHERE d.project_id=:project AND d.user_id=:owner AND {_VISIBLE}
        ORDER BY updated_at DESC,id DESC LIMIT :limit OFFSET :offset
    """), {"project": project, "owner": actor.id, "limit": limit, "offset": offset}).mappings()
    return [DocumentSummary.model_validate(row) for row in rows]


def read(c, actor, identifier, *, lock=False):
    access.require_permission(actor, PERMISSION)
    args = {"id": identifier, "owner": actor.id}
    project = c.scalar(text("SELECT project_id FROM afa.documents WHERE id=:id AND user_id=:owner"), args)
    if project is None:
        raise access.ResourceNotFound("Document not found.")
    if lock:
        projects.lock_project(c, actor, project, PERMISSION)
    else:
        access.require_project_access(c, actor, project, PERMISSION)
    row = c.execute(text(f"SELECT * FROM afa.documents d WHERE id=:id AND user_id=:owner AND {_VISIBLE}"), args).mappings().one_or_none()
    if row is None:
        raise access.ResourceNotFound("Document or source is unavailable.")
    return DocumentDetail.model_validate(row)


def create(c, actor, project_id, data, settings):
    actor = projects.lock_project(c, actor, project_id, PERMISSION)
    project = access.require_project_access(c, actor, project_id, PERMISSION)
    content, repos, snapshots = document_content.assemble(c, actor, project, data, settings.ollama_embed_model)
    identifier = uuid4()
    c.execute(text("""
        INSERT INTO afa.documents (id,project_id,user_id,title,kind,format,impact_id,conversation_id,
                                   repository_ids,snapshot_ids,content)
        VALUES (:id,:project,:owner,:title,:kind,:format,:impact,:conversation,:repos,:snapshots,CAST(:content AS jsonb))
    """), {"id": identifier, "project": project_id, "owner": actor.id, "title": data.title, "kind": data.kind,
           "format": data.format, "impact": data.impact_id, "conversation": data.conversation_id,
           "repos": repos, "snapshots": snapshots, "content": content.model_dump_json()})
    return read(c, access.verified_profile(c, actor.id), identifier)


def change(c, actor, identifier, title=None):
    read(c, actor, identifier, lock=True)
    params = {"id": identifier, "owner": actor.id, "title": title}
    if title is None:
        c.execute(text("DELETE FROM afa.documents WHERE id=:id AND user_id=:owner"), params)
        return
    document_content.check_text(title)
    c.execute(text("UPDATE afa.documents SET title=:title,updated_at=clock_timestamp() WHERE id=:id AND user_id=:owner"), params)
    return read(c, actor, identifier)
