import asyncio
import json
from functools import cache
from threading import Event
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from app.access_models import Permission
from app.chat_models import ChatAnswer, ChatQuestion, ChatRepository, Conversation, ConversationCreate, ConversationRename, Message
from app.dependencies import AppSettings, CurrentProfile, Database, get_settings
from app.services import access, chat, chat_history, projects, vector_store
from app.services.inference import InferenceBusy, InferenceCancelled, coordination_engine
from app.services.ollama import OllamaClient, OllamaError

router = APIRouter(tags=["assistant"])
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@cache
def get_shared_engine():
    try:
        return coordination_engine(get_settings())
    except ValueError:
        raise HTTPException(503, "Shared AI coordination is unavailable.") from None


SharedEngine = Annotated[object, Depends(get_shared_engine)]
PROGRESS_MEDIA = "application/x-ndjson"


def _chat_error(error):
    if isinstance(error, InferenceBusy):
        return HTTPException(503, "Ollama is busy. If a repository is indexing, retry after its current batch.",
                             headers={"Retry-After": "3"})
    if isinstance(error, chat.ChatTimeout):
        return HTTPException(504, "The assistant took too long. Try a shorter question.")
    if isinstance(error, InferenceCancelled):
        return HTTPException(408, "The assistant request was cancelled.")
    if isinstance(error, OllamaError):
        if str(error) == "Ollama request timed out.":
            return HTTPException(504, "The local AI model timed out. Try again.")
        return HTTPException(503, "The local AI model is unavailable. Check Ollama and the configured models.")
    return None


def _progress_response(complete, cancelled):
    async def events():
        updates = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def report(stage):
            if not cancelled.is_set():
                try:
                    loop.call_soon_threadsafe(updates.put_nowait, {"type": "progress", "stage": stage})
                except RuntimeError:
                    cancelled.set()

        async def run():
            try:
                answer = await asyncio.to_thread(complete, report)
                await updates.put({"type": "answer", "answer": answer.model_dump(mode="json")})
            except Exception as error:
                mapped = _chat_error(error)
                if mapped is not None:
                    status, message = mapped.status_code, mapped.detail
                elif isinstance(error, access.ResourceNotFound):
                    status, message = 404, "The requested project or conversation is unavailable."
                elif isinstance(error, access.AccessDenied):
                    status, message = 403, "You do not have access to this conversation."
                elif isinstance(error, access.AccessConflict):
                    status, message = 409, str(error)
                elif isinstance(error, chat_history.ChatInputError):
                    status, message = 422, str(error)
                elif isinstance(error, SQLAlchemyError):
                    status, message = 503, "Database access is temporarily unavailable."
                else:
                    status, message = 500, "The assistant could not complete the request."
                await updates.put({"type": "error", "status": status, "message": message})

        task = asyncio.create_task(run())
        try:
            while True:
                event = await updates.get()
                yield json.dumps(event, separators=(",", ":")) + "\n"
                if event["type"] != "progress":
                    break
        finally:
            cancelled.set()
            task.cancel()

    return StreamingResponse(events(), media_type=PROGRESS_MEDIA, headers={"X-Accel-Buffering": "no"})


@router.post("/projects/{project_id}/chat", response_model=ChatAnswer)
async def ask(project_id: UUID, data: ChatQuestion, request: Request, profile: CurrentProfile,
              engine: Database, shared_engine: SharedEngine, settings: AppSettings):
    cancelled = Event()

    async def watch_disconnect():
        while not cancelled.is_set():
            if await request.is_disconnected():
                cancelled.set()
                return
            await asyncio.sleep(0.25)

    def complete(progress=lambda _stage: None):
        with httpx.Client(trust_env=False) as http:
            return chat.ask(engine, shared_engine, settings, OllamaClient(settings, http),
                            profile, project_id, data, cancelled.is_set, progress)

    if PROGRESS_MEDIA in request.headers.get("accept", ""):
        return _progress_response(complete, cancelled)
    watcher = asyncio.create_task(watch_disconnect())
    try:
        return await asyncio.to_thread(complete)
    except (InferenceBusy, chat.ChatTimeout, InferenceCancelled, OllamaError) as error:
        raise _chat_error(error) from None
    finally:
        cancelled.set()
        watcher.cancel()


@router.get("/projects/{project_id}/chat/repositories", response_model=list[ChatRepository])
def available_repositories(project_id: UUID, profile: CurrentProfile, engine: Database, settings: AppSettings):
    with engine.connect() as connection:
        access.require_project_access(connection, profile, project_id, Permission.AI_ASK)
        snapshots = vector_store.project_snapshots(connection, project_id, model=settings.ollama_embed_model)
    return [ChatRepository(
        repository_id=item.repository_id, repository=item.repository, provider=item.provider,
        branch=item.branch, commit_sha=item.commit_sha, snapshot_id=item.id,
    ) for item in sorted(snapshots, key=lambda item: item.repository.casefold())]


@router.get("/projects/{project_id}/conversations", response_model=list[Conversation])
def conversations(project_id: UUID, profile: CurrentProfile, engine: Database, limit: Limit = 30, offset: Offset = 0):
    with engine.connect() as connection:
        return chat_history.list_conversations(connection, profile, project_id, limit, offset)


@router.post("/projects/{project_id}/conversations", response_model=Conversation, status_code=201)
def create(project_id: UUID, data: ConversationCreate, profile: CurrentProfile, engine: Database, settings: AppSettings):
    with engine.begin() as connection:
        actor = projects.lock_project(connection, profile, project_id, Permission.AI_ASK)
        chat_history.resolve_scope(connection, project_id, settings.ollama_embed_model, data.repository_ids)
        return chat_history.create_conversation(connection, actor, project_id, data.title, data.repository_ids)


@router.get("/conversations/{conversation_id}/messages", response_model=list[Message])
def messages(conversation_id: UUID, profile: CurrentProfile, engine: Database, limit: Limit = 40, offset: Offset = 0):
    with engine.connect() as connection:
        return chat_history.list_messages(connection, profile, conversation_id, limit, offset)


@router.patch("/conversations/{conversation_id}", response_model=Conversation)
def rename(conversation_id: UUID, data: ConversationRename, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        return chat_history.change_conversation(connection, profile, conversation_id, data.title)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete(conversation_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        chat_history.change_conversation(connection, profile, conversation_id)
    return Response(status_code=204)
