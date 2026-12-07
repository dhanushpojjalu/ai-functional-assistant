from os import environ
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.access_models import Role, Status
from app.config import Settings
from app.database import create_database_engine
from app.dependencies import current_user_id, get_engine
from app.impact_models import ImpactRequest
from app.main import app
from app.services import access, chat_history, impact, impact_reports
from test_access_integration import TransactionEngine, seed_auth_user
from test_chat_integration import _repository, _snapshot


@pytest.mark.skipif(environ.get("RUN_PROJECT_DB_INTEGRATION") != "1", reason="Hosted PostgreSQL required.")
def test_impact_ownership_scope_and_final_authorization(monkeypatch):
    settings = Settings()
    engine = create_database_engine(settings)
    try:
        with engine.connect() as c:
            tx = TransactionEngine(c)
            def actor(role, status=Status.APPROVED):
                uid = seed_auth_user(c)
                access._update_profile(c, uid, role, status)
                return access.verified_profile(c, uid)
            admin, pm, ba = [actor(role) for role in (Role.ADMIN, Role.PM, Role.BA)]
            viewer, pending, rejected = actor(Role.VIEWER), actor(Role.PM, Status.PENDING), actor(Role.BA, Status.REJECTED)
            project, other = uuid4(), uuid4()
            for p in [project, other]:
                c.execute(text("INSERT INTO afa.projects (id,name,created_by) VALUES (:p,'Impact fixture',:a)"), {"p": p,"a": admin.id})
            for a in (pm, ba, viewer, pending, rejected):
                c.execute(text("INSERT INTO afa.project_members(project_id,user_id,role) VALUES (:p,:a,:r)"),
                          {"p":project,"a":a.id,"r":a.role.value})
            first, second, foreign = [_repository(c, p, str(uuid4())) for p in (project, project, other)]
            source = "def billing():\n    return 17"
            ids = {_snapshot(c, first, "a", source), _snapshot(c, second, "b", source)}
            _snapshot(c, first, "d", status="failed")
            _snapshot(c, foreign, "c", source)
            def analyze(_engine, _shared, _settings, _ollama, _p, snapshots, requirement):
                assert {s.id for s in snapshots} <= ids
                return impact.assemble(requirement, []), {"analysis_seconds": 0.01}
            monkeypatch.setattr(impact, "analyze", analyze)
            def generate(who, data):
                return impact_reports.generate(tx, None, settings, None, who, project, data)
            data = ImpactRequest(requirement="Review billing calculations")
            empty = uuid4()
            c.execute(text("INSERT INTO afa.projects (id,name,created_by) VALUES (:id,'Empty impact scope',:a)"),
                      {"id": empty, "a": admin.id})
            with pytest.raises(access.AccessConflict):
                impact_reports.generate(tx, None, settings, None, admin, empty, data)
            selected = ImpactRequest(requirement="Review billing calculations", repository_ids=[second, first])
            assert set(generate(ba, selected).snapshot_ids) == ids
            with pytest.raises(access.AccessConflict):
                generate(ba, selected.model_copy(update={"requirement": "Review a different feature"}))
            impact_reports.change(c, ba, generate(ba, selected).id)
            for who in (viewer, pending, rejected):
                with pytest.raises(access.AccessDenied):
                    generate(who, data)
            with pytest.raises(chat_history.ChatInputError):
                generate(pm, data.model_copy(update={"repository_ids":[foreign]}))
            for who in (pm, ba, admin):
                report = generate(who, data)
                assert set(report.snapshot_ids) == ids and generate(who, data).id == report.id
                assert [r.id for r in impact_reports.history(c, who, project, 10, 0)] == [report.id]
                assert impact_reports.change(c, who, report.id, "Updated title").title == "Updated title"
                other_actor = admin if who != admin else ba
                for op in (lambda: impact_reports._load(c, other_actor, report.id),
                           lambda: impact_reports.change(c, other_actor, report.id)):
                    with pytest.raises(access.ResourceNotFound):
                        op()
                impact_reports.change(c, who, report.id)
                assert not impact_reports.history(c, who, project, 10, 0)
            one = ImpactRequest(requirement="Review one billing module", repository_ids=[first])
            saved = generate(pm, one)
            assert len(saved.snapshot_ids) == 1
            caller = [ba.id]
            monkeypatch.setitem(app.dependency_overrides, current_user_id, lambda: caller[0])
            monkeypatch.setitem(app.dependency_overrides, get_engine, lambda: tx)
            path = f"/api/v1/impact-reports/{saved.id}"
            with TestClient(app) as client:
                denied = [
                    client.get(path),
                    client.patch(path, json={"title": "Not the owner"}),
                    client.delete(path),
                ]
                assert all(response.status_code == 404 for response in denied)
                assert all(set(response.json()) == {"detail"} for response in denied)
                caller[0] = pm.id
                assert client.get(path).status_code == 200
            c.execute(text("UPDATE afa.project_members SET role='VIEWER' WHERE project_id=:p AND user_id=:a"), {"p":project,"a":pm.id})
            with pytest.raises(access.AccessDenied):
                impact_reports._load(c, pm, saved.id)
            c.execute(text("DELETE FROM afa.project_members WHERE project_id=:p AND user_id=:a"), {"p":project,"a":pm.id})
            with pytest.raises(access.ResourceNotFound):
                impact_reports._load(c, pm, saved.id)
            with TestClient(app) as client:
                assert client.get(path).status_code == 404
            saved = generate(ba, one)
            def disconnect(*args):
                c.execute(text("UPDATE afa.repositories SET disconnected_at=now() WHERE id=:id"), {"id": first})
                return analyze(*args)
            monkeypatch.setattr(impact, "analyze", disconnect)
            with pytest.raises(access.AccessConflict):
                generate(ba, data)
            assert not impact_reports.history(c, ba, project, 10, 0)
            with pytest.raises(access.ResourceNotFound):
                impact_reports._load(c, ba, saved.id)
            c.rollback()
    finally:
        engine.dispose()
