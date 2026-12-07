import asyncio
import json
from contextlib import nullcontext
from os import environ
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

from app.access_models import Role, Status
from app.config import Settings
from app.database import create_database_engine
from app.dependencies import get_auth_client, get_engine
from app.main import app
from app.routes.chat import get_shared_engine
from app.services import access, vector_store
from app.services.chat_prompt import REVIEW_FORMAT
from app.services.inference import InferenceBusy, InferenceCancelled, coordination_engine, inference_slot
from app.services.ollama import OllamaError
from app.services.source import Chunk
from app.services.supabase_auth import InvalidAccessToken
from test_access_integration import TransactionEngine, seed_auth_user
from test_access_tokens import FakeAuth, token_for

pytestmark = pytest.mark.skipif(environ.get("RUN_PROJECT_DB_INTEGRATION") != "1",
                                reason="Requires migrated hosted PostgreSQL.")


def test_shared_inference_lock_releases_after_error_and_cancellation():
    engine = coordination_engine(Settings())
    try:
        with pytest.raises(RuntimeError, match="fixture"):
            with inference_slot(engine, 5):
                with pytest.raises(InferenceBusy), inference_slot(engine, 1):
                    pytest.fail("Separate database session acquired an active slot.")
                with pytest.raises(InferenceCancelled), inference_slot(engine, 1, lambda: True):
                    pytest.fail("Cancelled request acquired a slot.")
                raise RuntimeError("fixture")
        with inference_slot(engine, 5) as wait:
            assert wait < 5
    finally:
        engine.dispose()


def _repository(connection, project, name, *, disconnected=False):
    id = uuid4()
    connection.execute(text("""
        INSERT INTO afa.repositories (id,identity,name,project_id,provider,provider_path,url,branch,
                                      visibility,connection_status,disconnected_at)
        VALUES (:id,:identity,:name,:project,'GITHUB',:path,:url,'main','PUBLIC','CONNECTED',
                CASE WHEN :disconnected THEN clock_timestamp() END)
    """), {"id": id, "identity": f"managed:{id}", "name": name, "project": project, "path": f"example/{name}",
           "url": f"https://github.com/example/{name}", "disconnected": disconnected})
    return id


def _snapshot(connection, repo, version, content=None, *, status="completed", model="bge-m3"):
    identifier = uuid4()
    connection.execute(text("""
        INSERT INTO afa.analysis_jobs (
            id,repository_id,version,commit_sha,embedding_model,status,branch,repository_version,
            stage,progress,chunks_generated,embeddings_generated,finished_at,index_key
        )
        SELECT :id,r.id,:version,:sha,:model,:status,'main',r.updated_at,:status,100,1,1,clock_timestamp(),:key
        FROM afa.repositories r WHERE r.id=:repo
    """), {"id": identifier, "version": str(identifier), "sha": version * 40, "model": model,
           "status": status, "key": str(identifier), "repo": repo})
    if content is not None:
        vector_store.write_chunks(connection, identifier, [Chunk("rules.py", 10, 10 + content.count("\n"), content)], [[1] * 1024])
    return identifier


def test_hosted_chat_scopes_history_and_final_authorization(monkeypatch):
    engine = create_database_engine(Settings())
    try:
        with engine.connect() as connection, connection.begin() as rollback:
            pm, viewer, outsider, pending = [seed_auth_user(connection) for _ in range(4)]
            access._update_profile(connection, pm, Role.PM, Status.APPROVED)
            access._update_profile(connection, viewer, Role.VIEWER, Status.APPROVED)
            access._update_profile(connection, outsider, Role.ADMIN, Status.APPROVED)
            tokens = {actor: token_for(actor) for actor in (pm, viewer, outsider, pending)}
            actors = {token: actor for actor, token in tokens.items()}
            work = {}
            call_count = 0
            embedding_count = 0

            class Auth(FakeAuth):
                def get_user(self, token):
                    if token not in actors:
                        raise InvalidAccessToken("Invalid test session.")
                    return {"id": str(actors[token])}

            class Ollama:
                def __init__(self, _settings, _http):
                    pass

                def embed(self, _inputs, **_options):
                    nonlocal embedding_count
                    embedding_count += 1
                    if work.get("failure"):
                        raise OllamaError(work["failure"])
                    return [[1] * 1024]

                def generate_structured(self, prompt, _schema, **_options):
                    nonlocal call_count
                    if _schema is REVIEW_FORMAT:
                        return '{"supported":true}', 0.0
                    call_count += 1
                    if change := work.get("revoke"):
                        change()
                    blocks = [row for line in prompt.splitlines() if "evidence" in (row := json.loads(line))]
                    work["repos"] = {row["repository"] for row in blocks}
                    claims = [] if work.get("empty") else [
                        {"kind": "confirmed", "quote": row["source"], "source": row["evidence"],
                         "text": row["source"]} for row in blocks[:3]
                    ]
                    return json.dumps({"claims": claims}), 0.01, 128

            monkeypatch.setattr("app.routes.chat.OllamaClient", Ollama)
            monkeypatch.setattr("app.services.chat.inference_slot", lambda *_args: nullcontext(0.0))
            app.dependency_overrides.update({
                get_engine: lambda: TransactionEngine(connection), get_auth_client: lambda: Auth(None),
                get_shared_engine: lambda: None,
            })

            async def scenario():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as api:
                    async def call(method, route, status, actor=pm, body=None):
                        headers = {"Authorization": "Bearer " + tokens.get(actor, "invalid")} if actor is not None else {}
                        response = await api.request(method, "/api/v1" + route, headers=headers, json=body)
                        assert response.status_code == status, (route, response.status_code, response.text)
                        return response.json() if status != 204 else None

                    project = await call("POST", "/projects", 201, body={"name": "Chat rollback fixture"})
                    foreign = await call("POST", "/projects", 201, outsider, {"name": "Other chat rollback fixture"})
                    project_id = UUID(project["id"])
                    root = "/projects/" + project["id"]
                    await call("POST", root + "/members", 201, body={"user_id": str(viewer), "role": "VIEWER"})
                    repo1 = _repository(connection, project_id, "alpha")
                    repo2 = _repository(connection, project_id, "beta")
                    disconnected = _repository(connection, project_id, "offline", disconnected=True)
                    unrelated = _repository(connection, UUID(foreign["id"]), "elsewhere")
                    older = _snapshot(connection, repo1, "1", "The old limit is 18.")
                    active = _snapshot(connection, repo1, "2", "The eligibility limit is 21.")
                    _snapshot(connection, repo1, "3", status="completed")
                    _snapshot(connection, repo1, "4", "Quarantined result.", status="failed")
                    _snapshot(connection, repo1, "5", "Unsupported embedding model.", model="other-model")
                    second = _snapshot(connection, repo2, "6", "The discount eligibility is active.")
                    _snapshot(connection, disconnected, "7", "Disconnected data.")
                    _snapshot(connection, unrelated, "8", "Unrelated project.")
                    question = {"question": "What are the eligibility restrictions for people who use this application today?"}
                    await call("POST", root + "/chat", 401, None, question)
                    await call("POST", root + "/chat", 401, "invalid", question)
                    await call("POST", root + "/chat", 403, pending, question)
                    await call("POST", "/projects/" + foreign["id"] + "/chat", 404, pm, question)
                    await call("POST", root + "/chat", 422, pm, {**question, "repository_ids": [str(unrelated)]})
                    await call("POST", root + "/chat", 422, pm, {**question, "repository_ids": [str(disconnected)]})
                    repos = await call("GET", root + "/chat/repositories", 200, viewer)
                    assert {item["snapshot_id"] for item in repos} == {str(active), str(second)}
                    stored = await call("POST", root + "/conversations", 201, viewer, {"title": "Fixture conversation"})
                    path = "/conversations/" + stored["id"]
                    single = {**question, "conversation_id": stored["id"], "repository_ids": [str(repo1)],
                              "request_id": str(uuid4())}
                    answer = await call("POST", root + "/chat", 200, viewer, single)
                    assert answer["snapshot_ids"] == [str(active)] and work["repos"] == {"alpha"}
                    assert answer["timings"]["persistence_seconds"] >= 0
                    assert (await call("POST", root + "/chat", 200, viewer, single))["message_id"] == answer["message_id"]
                    assert call_count == 1
                    await call("GET", path + "/messages", 404, outsider)
                    denied = await call("GET", path + "/messages", 404, pm)
                    assert set(denied) == {"detail"}
                    await call("PATCH", path, 404, outsider, {"title": "Hidden"})
                    await call("DELETE", path, 404, pm)
                    await call("PATCH", path, 200, viewer, {"title": "Renamed fixture"})
                    assert (await call("GET", root + "/conversations", 200, viewer))[0]["title"] == "Renamed fixture"
                    stream = await api.post("/api/v1" + root + "/chat", headers={
                        "Authorization": "Bearer " + tokens[viewer], "Accept": "application/x-ndjson",
                    }, json={**question, "conversation_id": stored["id"], "repository_ids": None})
                    assert stream.status_code == 200
                    assert stream.headers["content-type"].startswith("application/x-ndjson")
                    records = [json.loads(line) for line in stream.iter_lines()]
                    assert [item["stage"] for item in records[:-1]] == [
                        "preparing", "retrieving", "waiting", "embedding", "retrieving", "generating", "verifying", "saving",
                    ]
                    assert records[-1]["type"] == "answer"
                    broad = records[-1]["answer"]
                    assert broad["timings"]["embedding_cache_hit"] == 1 and embedding_count == 1
                    assert set(broad["snapshot_ids"]) == {str(active), str(second)} and work["repos"] == {"alpha", "beta"}
                    assert str(older) not in broad["snapshot_ids"]
                    assert len(await call("GET", path + "/messages", 200, viewer)) == 4
                    for error, status in (("Ollama request timed out.", 504), ("Ollama returned HTTP 404.", 503)):
                        work["failure"] = error
                        await call("POST", root + "/chat", status, viewer, {
                            "question": f"What are the eligibility restrictions? Fixture case {status}.",
                            "conversation_id": stored["id"],
                        })
                    work.pop("failure")
                    assert len(await call("GET", path + "/messages", 200, viewer)) == 4
                    work["empty"] = True
                    other_actor = await call("POST", root + "/chat", 200, pm, question)
                    assert other_actor["status"] == "insufficient" and other_actor["timings"]["embedding_cache_hit"] == 0
                    work.pop("empty")
                    connection.execute(text("UPDATE afa.repositories SET disconnected_at=now() WHERE id=:id"), {"id": repo2})
                    rows = await call("GET", path + "/messages", 200, viewer)
                    assert rows[-1]["status"] == "unavailable" and rows[-1]["sources"] == []
                    assert rows[1]["status"] == "answered"
                    work["revoke"] = lambda: connection.execute(text("""
                        DELETE FROM afa.project_members WHERE project_id=:project AND user_id=:actor
                    """), {"project": project_id, "actor": viewer})
                    await call("POST", root + "/chat", 404, viewer, question)
                    await call("GET", path + "/messages", 404, viewer)
                    work.pop("revoke")
                    access._update_profile(connection, viewer, Role.VIEWER, Status.REJECTED)
                    await call("GET", path + "/messages", 403, viewer)
                    no_analysis = await call("POST", "/projects", 201, body={"name": "Empty chat fixture"})
                    outcome = await call("POST", "/projects/" + no_analysis["id"] + "/chat", 200, pm, question)
                    assert outcome["status"] == "no_analysis" and outcome["snapshot_ids"] == []
                    own_repo = _repository(connection, UUID(no_analysis["id"]), "own-defaults")
                    own_code = _snapshot(connection, own_repo, "a", "def list_orders(batch_size=25):\n    return fetch(batch_size)")
                    _snapshot(connection, unrelated, "b", "def list_orders(batch_size=99):\n    return fetch(batch_size)")
                    asking = {"question": "What is the default batch_size in list_orders?"}
                    before = call_count
                    answer = await call("POST", "/projects/" + no_analysis["id"] + "/chat", 200, pm, asking)
                    assert "`25`" in answer["answer"] and "99" not in answer["answer"] and call_count == before
                    assert answer["timings"]["deterministic_answer"] == 1 and answer["snapshot_ids"] == [str(own_code)]
                    saved = await call("GET", "/conversations/" + answer["conversation_id"] + "/messages", 200, pm)
                    assert saved[1]["sources"][0]["snapshot_id"] == str(own_code)

            try:
                asyncio.run(scenario())
            finally:
                app.dependency_overrides.clear()
            rollback.rollback()
    finally:
        engine.dispose()
