from uuid import UUID

from fastapi import APIRouter, HTTPException, Response

from app.chat_models import ConversationRename
from app.dependencies import AppSettings, CurrentProfile, Database
from app.document_models import DocumentCreate, DocumentDetail, DocumentSummary, Format
from app.routes.chat import Limit, Offset
from app.services import document_render, documents
from app.services.chat_history import ChatInputError

router = APIRouter(tags=["documents"])


@router.post("/projects/{project_id}/documents", response_model=DocumentDetail, status_code=201)
def create(project_id: UUID, data: DocumentCreate, profile: CurrentProfile, engine: Database, settings: AppSettings):
    with engine.begin() as c:
        return documents.create(c, profile, project_id, data, settings)


@router.get("/projects/{project_id}/documents", response_model=list[DocumentSummary])
def history(project_id: UUID, profile: CurrentProfile, engine: Database, limit: Limit = 30, offset: Offset = 0):
    with engine.connect() as c:
        return documents.history(c, profile, project_id, limit, offset)


@router.get("/documents/{identifier}", response_model=DocumentDetail)
def detail(identifier: UUID, profile: CurrentProfile, engine: Database):
    with engine.connect() as c:
        return documents.read(c, profile, identifier)


@router.get("/documents/{identifier}/download")
def download(identifier: UUID, profile: CurrentProfile, engine: Database, format: Format | None = None):
    doc = detail(identifier, profile, engine)
    fmt = format or doc.format
    try:
        binary = document_render.render(doc, fmt)
    except ChatInputError:
        raise
    except Exception:
        raise HTTPException(500, "Document rendering failed.") from None
    # Rendering happens outside a database transaction. Check access again before delivery.
    with engine.connect() as c:
        from app.services import access
        documents.read(c, access.verified_profile(c, profile.id), identifier)
    return Response(binary, media_type=document_render.MIME[fmt],
                    headers={"Content-Disposition": f'attachment; filename="afa-{identifier}.{fmt}"',
                             "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@router.patch("/documents/{identifier}", response_model=DocumentDetail)
def rename(identifier: UUID, data: ConversationRename, profile: CurrentProfile, engine: Database):
    with engine.begin() as c:
        return documents.change(c, profile, identifier, data.title)


@router.delete("/documents/{identifier}", status_code=204)
def remove(identifier: UUID, profile: CurrentProfile, engine: Database):
    with engine.begin() as c:
        documents.change(c, profile, identifier)
    return Response(status_code=204)
