from contextlib import nullcontext
from os import environ
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from app.access_models import Role, Status
from app.config import Settings
from app.database import create_database_engine
from app.dependencies import current_user_id, get_engine
from app.main import app
from app.routes.chat import get_shared_engine
from app.services import access, impact
from test_access_integration import TransactionEngine, seed_auth_user
from test_chat_integration import _repository, _snapshot


@pytest.mark.skipif(environ.get("RUN_PROJECT_DB_INTEGRATION") != "1", reason="Hosted PostgreSQL required.")
def test_impact_api_persists_verified_findings(monkeypatch):
    import asyncio

    class LocalModel:
        def __init__(self, *_args):
            pass

        def embed(self, texts, **_options):
            return [[1] * 1024 for _ in texts]

        def generate_structured(self, *_args, **_options):
            return '{"ids":[1,999],"claim":"imaginary.py"}', 0.01

    engine = create_database_engine(Settings())
    try:
        with engine.connect() as c:
            ba, admin = seed_auth_user(c), seed_auth_user(c)
            for uid, role in ((ba, Role.BA), (admin, Role.ADMIN)):
                access._update_profile(c, uid, role, Status.APPROVED)
            project = uuid4()
            c.execute(text("INSERT INTO afa.projects(id,name,created_by) VALUES (:p,'impact API fixture',:u)"),
                      {"p":project,"u":admin})
            c.execute(text("INSERT INTO afa.project_members(project_id,user_id,role) VALUES (:p,:u,'BA')"),
                      {"p":project,"u":ba})
            repo = _repository(c, project, "billing-fixture")
            snap = _snapshot(c, repo, "a", "def billing():\n    return 17")
            user = [ba]
            monkeypatch.setitem(app.dependency_overrides, current_user_id, lambda: user[0])
            monkeypatch.setitem(app.dependency_overrides, get_engine, lambda: TransactionEngine(c))
            monkeypatch.setitem(app.dependency_overrides, get_shared_engine, lambda: None)
            monkeypatch.setattr(impact, "inference_slot", lambda *_: nullcontext(0.0))
            monkeypatch.setattr("app.routes.impact.OllamaClient", LocalModel)

            async def exercise():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    base = f"/api/v1/projects/{project}"
                    reply = await client.post(base + "/impact", json={"requirement": "Improve billing accuracy", "title": None})
                    assert reply.status_code == 200
                    report = reply.json()
                    assert report["snapshot_ids"] == [str(snap)] and report["status"] == "review_required"
                    assert report["result"]["sources"][0]["file"] == "rules.py"
                    assert "imaginary.py" not in reply.text and reply.headers["cache-control"] == "no-store"
                    path = "/api/v1/impact-reports/" + report["id"]
                    assert (await client.get(path)).json() == report
                    rows = (await client.get(base + "/impact-reports")).json()
                    assert len(rows) == 1 and "result" not in rows[0]
                    user[0] = admin
                    assert (await client.get(path)).status_code == 404
                    assert (await client.delete(path)).status_code == 404
                    user[0] = ba
                    assert (await client.patch(path, json={"title":"Billing review"})).json()["title"] == "Billing review"
                    assert (await client.delete(path)).status_code == 204
                    assert (await client.get(path)).status_code == 404
            asyncio.run(exercise())
            c.rollback()
    finally:
        engine.dispose()
