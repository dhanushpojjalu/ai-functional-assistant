import asyncio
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
from app.routes.projects import provider_client
from app.services import access
from app.services.repository_providers import Validation
from app.services.source import Chunk
from app.services.supabase_auth import InvalidAccessToken
from app.services.vector_store import write_chunks
from test_access_integration import TransactionEngine, seed_auth_user
from test_access_tokens import FakeAuth, token_for

pytestmark = pytest.mark.skipif(environ.get("RUN_PROJECT_DB_INTEGRATION") != "1", reason="Requires hosted PostgreSQL.")


@pytest.mark.parametrize("scenario", ["repository_retention", "workspace_and_member_search"])
def test_hosted_project_workflow(scenario):
    engine = create_database_engine(Settings())
    try:
        with engine.connect() as connection, connection.begin() as transaction:
            users = {role: seed_auth_user(connection) for role in Role}
            pending = seed_auth_user(connection)
            for role, identity in users.items():
                access._update_profile(connection, identity, role, Status.APPROVED)
            tokens = {token_for(identity): identity for identity in (*users.values(), pending)}
            auth_headers = {identity: {"Authorization": f"Bearer {token}"} for token, identity in tokens.items()}
            calls = []

            class AuthFixture(FakeAuth):
                def get_user(self, token):
                    if token not in tokens:
                        raise InvalidAccessToken("Invalid fixture token.")
                    return {"id": str(tokens[token])}

            class Providers:
                def validate(self, project, source):
                    calls.append((project, source))
                    return Validation(source, "CONNECTED", "main", "PUBLIC")

            app.dependency_overrides.update({
                get_auth_client: lambda: AuthFixture(None),
                get_engine: lambda: TransactionEngine(connection),
                provider_client: Providers,
            })

            async def verify():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    async def call(method, path, actor, code, body=None):
                        identity = users[actor] if actor in users else actor
                        response = await client.request(method, "/api/v1" + path, headers=auth_headers[identity], json=body)
                        assert response.status_code == code, (method, path, response.status_code, response.text)
                        return response.json() if code != 204 else None

                    await call("POST", "/projects", Role.BA, 403, {"name": "Denied"})
                    await call("POST", "/projects", Role.VIEWER, 403, {"name": "Denied"})
                    await call("POST", "/projects", pending, 403, {"name": "Denied"})
                    await call("POST", "/projects", Role.ADMIN, 422, {"name": "  "})
                    primary = await call("POST", "/projects", Role.ADMIN, 201, {"name": "Phase 4 Fixture"})
                    other = await call("POST", "/projects", Role.PM, 201, {"name": "PM Fixture", "description": "Assigned atomically"})
                    assert other["membership_role"] == "PM" and other["created_by"] == str(users[Role.PM])
                    a, b = "/projects/" + primary["id"], "/projects/" + other["id"]
                    await call("DELETE", b + "/members/" + str(users[Role.PM]), Role.PM, 409)
                    await call("PATCH", b, Role.PM, 200, {"description": "Updated"})
                    await call("PATCH", a, Role.PM, 404, {"name": "Unrelated"})
                    member = a + "/members"
                    viewer_id = str(users[Role.VIEWER])
                    await call("POST", member, Role.ADMIN, 404, {"user_id": str(pending), "role": "VIEWER"})
                    await call("POST", member, Role.ADMIN, 201, {"user_id": viewer_id, "role": "VIEWER"})
                    await call("POST", member, Role.ADMIN, 409, {"user_id": viewer_id, "role": "VIEWER"})
                    await call("POST", b + "/members", Role.PM, 422, {"user_id": viewer_id, "role": "ADMIN"})
                    await call("GET", member, Role.VIEWER, 403)
                    members = await call("GET", member, Role.ADMIN, 200)
                    assert "email" not in members[0]
                    await call("PATCH", member + "/" + viewer_id, Role.ADMIN, 200, {"role": "PM"})
                    await call("PATCH", a, Role.VIEWER, 403, {"name": "Escalation"})
                    await call("GET", a, Role.VIEWER, 200)
                    await call("GET", b, Role.VIEWER, 404)
                    visible = await call("GET", "/projects", Role.VIEWER, 200)
                    assert [row["id"] for row in visible] == [primary["id"]]

                    github = {"provider": "GITHUB", "url": "https://github.com/Owner/Repo.git", "branch": "main"}
                    gitlab = {"provider": "GITLAB", "url": "https://gitlab.com/gr/sub/repo", "branch": "release/v1"}
                    repos = a + "/repositories"
                    await call("POST", repos, Role.VIEWER, 403, github)
                    assert not calls
                    gh = await call("POST", repos, Role.ADMIN, 201, github)
                    gl = await call("POST", repos, Role.ADMIN, 201, gitlab)
                    assert gh["url"] == "https://github.com/owner/repo"
                    await call("POST", repos, Role.ADMIN, 409, github)
                    assert {row["id"] for row in await call("GET", repos, Role.VIEWER, 200)} == {gh["id"], gl["id"]}
                    assert (await call("GET", a, Role.ADMIN, 200))["connected_repositories"] == 2
                    gh_path, gl_path = "/repositories/" + gh["id"], "/repositories/" + gl["id"]
                    await call("GET", gh_path, Role.PM, 404)
                    await call("POST", gh_path + "/validate", Role.PM, 404)
                    await call("POST", gh_path + "/validate", Role.VIEWER, 403)
                    assert (await call("PATCH", gl_path, Role.ADMIN, 200, {"branch": "main"}))["connection_status"] == "NOT_VALIDATED"
                    assert (await call("POST", gl_path + "/validate", Role.ADMIN, 200))["connection_status"] == "CONNECTED"

                    analysis_id = uuid4()
                    connection.execute(text("""
                        INSERT INTO afa.analysis_jobs(id, repository_id, version, embedding_model, status)
                        VALUES (:id, :repository, 'synthetic-phase4', 'bge-m3', 'completed')
                    """), {"id": analysis_id, "repository": UUID(gh["id"])})
                    await call("PATCH", gh_path, Role.ADMIN, 409, {"branch": "develop"})
                    await call("DELETE", gh_path, Role.ADMIN, 204)
                    await call("GET", gh_path, Role.ADMIN, 404)
                    remaining = connection.execute(text("SELECT id FROM afa.analysis_jobs WHERE id = :id"), {"id": analysis_id}).scalar_one()
                    assert remaining == analysis_id
                    assert (await call("POST", repos, Role.ADMIN, 201, github))["id"] == gh["id"]
                    legacy = uuid4()
                    connection.execute(text("""
                        INSERT INTO afa.repositories (id, identity, name) VALUES (:id, :identity, 'Legacy fixture')
                    """), {"id": legacy, "identity": str(legacy)})
                    await call("GET", f"/repositories/{legacy}", Role.ADMIN, 404)

                    access._update_profile(connection, users[Role.VIEWER], Role.VIEWER, Status.REJECTED)
                    await call("GET", gl_path, Role.VIEWER, 403)
                    access._update_profile(connection, users[Role.VIEWER], Role.VIEWER, Status.APPROVED)
                    await call("DELETE", member + "/" + viewer_id, Role.ADMIN, 204)
                    await call("GET", a, Role.VIEWER, 404)
                    assert await call("GET", "/projects", Role.VIEWER, 200) == []

            async def verify_workspace():
                candidates = [seed_auth_user(connection) for _ in range(4)]
                candidates.append(seed_auth_user(connection, confirmed=False))
                marker = 'Selector ' + uuid4().hex
                for index, (identity, status) in enumerate(zip(candidates, (
                    Status.APPROVED, Status.APPROVED, Status.PENDING, Status.REJECTED, Status.APPROVED,
                ))):
                    access._update_profile(connection, identity, Role.VIEWER, status)
                    connection.execute(text("UPDATE afa.profiles SET name = :name WHERE id = :id"), {
                        "name": f"{marker} {index}", "id": identity,
                    })

                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    async def call(method, path, actor, code, body=None):
                        response = await client.request(method, "/api/v1" + path,
                                                        headers=auth_headers.get(actor), json=body)
                        assert response.status_code == code, (method, path, response.status_code)
                        return response.json()

                    pm, admin, viewer, outsider = (users[role] for role in (Role.PM, Role.ADMIN, Role.VIEWER, Role.BA))
                    project = await call("POST", "/projects", pm, 201, {"name": marker})
                    path = "/projects/" + project["id"]
                    search = path + "/eligible-users/search"
                    query = {"query": f" {marker[9:24].upper()} "}
                    await call("POST", search, None, 401, query)
                    await call("POST", search, outsider, 404, query)
                    await call("POST", search, pending, 403, query)
                    await call("POST", search, pm, 422, {"query": "a"})
                    await call("POST", path + "/members", pm, 201, {"user_id": str(viewer), "role": "VIEWER"})
                    await call("POST", search, viewer, 403, query)

                    first = await call("POST", search, pm, 200, {**query, "limit": 1})
                    assert first["next_offset"] == 1
                    assert first["items"] == [{"id": str(candidates[0]), "name": marker + " 0", "role": "VIEWER"}]
                    second = await call("POST", search, pm, 200, {**query, "limit": 1, "offset": first["next_offset"]})
                    assert [user["id"] for user in second["items"]] == [str(candidates[1])]
                    assert "next_offset" not in second
                    email = f"phase3-{candidates[0]}@example.invalid"
                    assert (await call("POST", search, pm, 200, {"query": email}))["items"] == []
                    assert (await call("POST", search, admin, 200, {"query": email}))["items"][0]["email"] == email
                    await call("POST", path + "/members", pm, 422,
                               {"user_id": first["items"][0]["id"], "role": "ADMIN"})
                    await call("POST", path + "/members", pm, 201,
                               {"user_id": first["items"][0]["id"], "role": "PM"})
                    assert [user["id"] for user in (await call("POST", search, pm, 200, query))["items"]] == [str(candidates[1])]
                    candidate_token = token_for(candidates[0])
                    tokens[candidate_token] = candidates[0]
                    auth_headers[candidates[0]] = {"Authorization": f"Bearer {candidate_token}"}
                    await call("POST", search, candidates[0], 403, query)

                    admin_search = "/admin/users/search"
                    await call("POST", admin_search, pm, 403, query)
                    filtered = await call("POST", admin_search, admin, 200, {**query, "status": "PENDING"})
                    assert [user["id"] for user in filtered] == [str(candidates[2])]

                    repo_data = {"provider": "GITHUB", "url": "https://github.com/example/visible", "branch": "main"}
                    repo = await call("POST", path + "/repositories", pm, 201, repo_data)
                    snapshot = uuid4()
                    connection.execute(text("""
                        INSERT INTO afa.analysis_jobs(id, repository_id, version, embedding_model, status)
                        VALUES (:id, :repository, 'synthetic-phase41', 'bge-m3', 'completed')
                    """), {"id": snapshot, "repository": UUID(repo["id"])})
                    write_chunks(connection, snapshot, [Chunk("fixture.py", 1, 1, "compute_total()")], [[1.0] * 1024])
                    workspace = await call("GET", "/workspace", viewer, 200)
                    assert [row["id"] for row in workspace["projects"]] == [project["id"]]
                    assert [row["id"] for row in workspace["repositories"]] == [repo["id"]]
                    assert workspace["projects"][0]["repository_count"] == 1
                    assert workspace["connected_repositories"] == workspace["analysis_jobs"] == workspace["analyzed_repositories"] == 1
                    hidden = await call("GET", "/workspace", outsider, 200)
                    assert hidden["repositories"] == hidden["projects"] == []
                    assert hidden["connected_repositories"] == hidden["analysis_jobs"] == hidden["analyzed_repositories"] == 0

            try:
                asyncio.run(verify() if scenario == "repository_retention" else verify_workspace())
            finally:
                app.dependency_overrides.clear()
            transaction.rollback()
    finally:
        engine.dispose()
