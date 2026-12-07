import asyncio
from contextlib import contextmanager
from os import environ
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from sqlalchemy import text

from app.access_models import Role, Status
from app.config import Settings
from app.database import create_database_engine
from app.dependencies import get_auth_client, get_engine
from app.index_worker import run_once
from app.main import app
from app.routes.projects import provider_client
from app.services import access, index_jobs
from app.services.git_sources import Extracted
from app.services.repository_providers import Validation
from app.services.source import Chunk, SourceFile
from app.services.supabase_auth import InvalidAccessToken
from app.services.vector_store import retrieve_project, write_chunks
from test_access_integration import TransactionEngine, seed_auth_user
from test_access_tokens import FakeAuth, token_for

pytestmark = pytest.mark.skipif(environ.get("RUN_PROJECT_DB_INTEGRATION") != "1",
                                reason="Requires migrated hosted PostgreSQL.")


@contextmanager
def _database(settings):
    engine = create_database_engine(settings)
    try:
        with engine.connect() as connection, connection.begin() as rollback:
            yield engine, connection
            rollback.rollback()
    finally:
        engine.dispose()


def test_indexing_authorization_claiming_recovery_and_snapshots(monkeypatch, tmp_path):
    settings = Settings(index_work_dir=tmp_path)
    with _database(settings) as (engine, connection):
        # Reserve the real claim lock for the rollback-only scenario.
        connection.execute(text("SET LOCAL lock_timeout = '8s'"))
        connection.execute(text("SELECT pg_advisory_xact_lock(574203, 5)"))
        if connection.execute(text("""
            SELECT EXISTS(SELECT 1 FROM afa.analysis_jobs WHERE branch IS NOT NULL AND status IN ('queued', 'running'))
        """)).scalar_one():
            pytest.skip("Run the hosted indexing test when the live indexing queue is idle.")
        actors = {}
        for role in Role:
            identity = seed_auth_user(connection)
            actors[role] = identity
            access._update_profile(connection, identity, role, Status.APPROVED)
        role_tokens = {role: token_for(identity) for role, identity in actors.items()}
        tokens = {role_tokens[role]: identity for role, identity in actors.items()}
        tx_engine = TransactionEngine(connection)

        class AuthFixture(FakeAuth):
            def get_user(self, token):
                if token not in tokens:
                    raise InvalidAccessToken("Invalid fixture token.")
                return {"id": str(tokens[token])}

        class Providers:
            def validate(self, _project, source):
                return Validation(source, "CONNECTED", source.branch, "PUBLIC")

        commit = "1" * 40
        directories = []

        class GitFixture:
            def __init__(self, directory, _settings, _stopped):
                path = Path(directory)
                (path / "fixture").write_text("isolated workspace", encoding="utf-8")
                directories.append(path)

            def clone(self, _repository, _deadline):
                return commit, 17

            def extract(self, _commit, _deadline):
                return Extracted([SourceFile("orders.py", "def calculate():\n    return 42\n")], 2)

        class Embeddings:
            def __init__(self):
                self.settings = settings
                self.calls = 0
                self.invalid = False

            def embed(self, inputs, **_options):
                self.calls += 1
                progress = connection.execute(text("""
                    SELECT progress FROM afa.analysis_jobs WHERE branch IS NOT NULL AND status = 'running'
                """)).scalar_one()
                assert progress == 40
                return [[1.0] * (10 if self.invalid else 1024) for _ in inputs]

        ollama = Embeddings()
        monkeypatch.setattr("app.index_worker.GitSources", GitFixture)
        app.dependency_overrides.update({
            get_engine: lambda: tx_engine,
            get_auth_client: lambda: AuthFixture(None),
            provider_client: Providers,
        })

        async def scenario():
            nonlocal commit
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                async def call(method, path, actor, status, body=None):
                    headers = {"Authorization": "Bearer " + role_tokens[actor]} if actor else {}
                    response = await client.request(method, "/api/v1" + path, headers=headers, json=body)
                    assert response.status_code == status, (method, path, response.status_code, response.text)
                    return response.json() if status != 204 else None

                def work():
                    return run_once(tx_engine, settings, ollama, lambda: False, lambda: None)

                project = await call("POST", "/projects", Role.PM, 201, {"name": "Rollback Index Fixture"})
                p = "/projects/" + project["id"]
                project_id = UUID(project["id"])
                await call("POST", p + "/members", Role.PM, 201, {"user_id": str(actors[Role.VIEWER]), "role": "VIEWER"})
                repository = await call("POST", p + "/repositories", Role.PM, 201, {
                    "provider": "GITHUB", "url": "https://github.com/example/index-fixture", "branch": "main",
                })
                repo_id = UUID(repository["id"])
                r = "/repositories/" + repository["id"]
                await call("POST", r + "/analyze", None, 401)
                await call("POST", r + "/analyze", Role.VIEWER, 403)
                await call("POST", r + "/analyze", Role.BA, 404)
                queued = await call("POST", r + "/analyze", Role.PM, 202)
                assert queued["status"] == "queued" and queued["progress"] == 0
                assert (await call("GET", p + "/analyses", Role.VIEWER, 200))["active"]["id"] == queued["id"]
                await call("POST", r + "/analyze", Role.ADMIN, 409)
                job_path = "/jobs/" + queued["id"]
                await call("GET", job_path, Role.BA, 404)
                await call("POST", job_path + "/retry", Role.VIEWER, 403)
                await call("POST", job_path + "/retry", Role.PM, 409)

                claimed = index_jobs.claim(connection, settings.index_lease_seconds)
                assert str(claimed["id"]) == queued["id"]
                assert (await call("GET", job_path, Role.VIEWER, 200))["stage"] == "cloning"
                with engine.begin() as other:
                    assert index_jobs.claim(other, settings.index_lease_seconds) is None
                vector = [1.0] * 1024
                viewer = access.verified_profile(connection, actors[Role.VIEWER])
                write_chunks(connection, claimed["id"], [Chunk("partial.py", 1, 1, "cannot_publish()")], [vector])
                assert retrieve_project(connection, viewer, project_id, repo_id, vector, 4) == []
                connection.execute(text("""
                    UPDATE afa.analysis_jobs SET lease_until = clock_timestamp() - interval '1 second' WHERE id = :id
                """), {"id": claimed["id"]})
                assert index_jobs.claim(connection, settings.index_lease_seconds) is None
                abandoned = await call("GET", job_path, Role.VIEWER, 200)
                assert abandoned["status"] == "failed" and "interrupted" in abandoned["error_message"]
                retried = await call("POST", job_path + "/retry", Role.ADMIN, 202)
                assert retried["retry_of"] == queued["id"]
                assert work()
                history = await call("GET", r + "/analyses", Role.VIEWER, 200)
                snapshot = history["latest_completed"]
                assert snapshot["id"] == retried["id"] and snapshot["commit_sha"] == commit
                assert snapshot["progress"] == 100 and snapshot["files_discovered"] == 2
                assert snapshot["files_processed"] == snapshot["chunks_generated"] == snapshot["embeddings_generated"] == 1
                match, = retrieve_project(connection, viewer, project_id, repo_id, vector, 4)
                assert (match.path, match.start, match.end) == ("orders.py", 1, 2)

                same = await call("POST", r + "/analyze", Role.PM, 202)
                assert work() and ollama.calls == 1
                reused = await call("GET", "/jobs/" + same["id"], Role.VIEWER, 200)
                assert reused["reused_analysis_id"] == snapshot["id"] and reused["embeddings_generated"] == 0

                commit = "2" * 40
                ollama.invalid = True
                changed = await call("POST", r + "/analyze", Role.PM, 202)
                assert work()
                failed = await call("GET", "/jobs/" + changed["id"], Role.VIEWER, 200)
                assert failed["status"] == "failed"
                assert failed["error_message"] == "Indexing could not complete. Check the worker and retry."
                assert retrieve_project(connection, viewer, project_id, repo_id, vector, 4)[0].commit_sha == "1" * 40
                assert retrieve_project(connection, viewer, project_id, repo_id, vector, 4, UUID(failed["id"])) == []
                workspace = await call("GET", "/workspace", Role.VIEWER, 200)
                assert (workspace["analyzed_repositories"], workspace["active_analysis_jobs"], workspace["failed_analysis_jobs"]) == (1, 0, 2)
                outsider = await call("GET", "/workspace", Role.BA, 200)
                assert (outsider["analyzed_repositories"], outsider["active_analysis_jobs"], outsider["failed_analysis_jobs"]) == (0, 0, 0)

                ollama.invalid = False
                new_attempt = await call("POST", "/jobs/" + failed["id"] + "/retry", Role.PM, 202)
                assert work()
                page = await call("GET", r + "/analyses?limit=1", Role.VIEWER, 200)
                assert page["latest_completed"]["id"] == new_attempt["id"] and page["next_offset"] == 1
                assert retrieve_project(connection, viewer, project_id, repo_id, vector, 4)[0].commit_sha == "2" * 40
                assert retrieve_project(connection, viewer, project_id, repo_id, vector, 4, UUID(snapshot["id"]))[0].commit_sha == "1" * 40

                await call("POST", r + "/analyze", Role.PM, 202)
                await call("DELETE", r, Role.PM, 204)
                assert work()
                await call("GET", r + "/analyses", Role.VIEWER, 404)
                assert all(not directory.exists() for directory in directories)

        try:
            asyncio.run(scenario())
        finally:
            app.dependency_overrides.clear()
