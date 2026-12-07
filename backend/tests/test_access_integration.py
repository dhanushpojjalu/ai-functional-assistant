import asyncio
import json
from contextlib import contextmanager
from os import environ
from uuid import uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import text

from app.access_models import Permission, Role, Status
from app.config import Settings
from app.database import create_database_engine
from app.dependencies import get_auth_client, get_engine, require_project_permission
from app.main import app
from app.services import access
from app.services.supabase_auth import InvalidAccessToken
from test_access_tokens import FakeAuth, token_for

pytestmark = pytest.mark.skipif(environ.get("RUN_AUTH_DB_INTEGRATION") != "1", reason="Requires migrated Supabase PostgreSQL.")


class TransactionEngine:
    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def connect(self):
        yield self.connection

    @contextmanager
    def begin(self):
        with self.connection.begin_nested():
            yield self.connection


def seed_auth_user(connection, *, confirmed=True):
    identity = uuid4()
    # The database fixture exercises the Auth trigger in a rolled-back transaction.
    connection.execute(text("""
        INSERT INTO auth.users (id, email, email_confirmed_at, raw_user_meta_data)
        VALUES (:id, :email, CASE WHEN :confirmed THEN now() END, CAST(:metadata AS jsonb))
    """), {
        "id": identity, "email": f"phase3-{identity}@example.invalid", "confirmed": confirmed,
        "metadata": json.dumps({"name": "Phase 3 Fixture", "role": "ADMIN", "status": "APPROVED"}),
    })
    return identity


def test_hosted_access_policies_and_requests(monkeypatch):
    engine = create_database_engine(Settings())
    try:
        with engine.connect() as connection, connection.begin() as transaction:
            current_admin_count = access._admin_count(connection)
            admin, regular = seed_auth_user(connection), seed_auth_user(connection)
            unconfirmed = seed_auth_user(connection, confirmed=False)
            assert access.verified_profile(connection, regular).role == Role.VIEWER
            assert access.verified_profile(connection, regular).status == Status.PENDING
            assert access.verified_profile(connection, regular).name == "Phase 3 Fixture"
            with pytest.raises(access.AccessDenied):
                access.bootstrap_admin(connection, unconfirmed)

            if current_admin_count:
                # Existing real administrators are untouched. Exercise the guarded mutation
                # with a synthetic admin and a unit-level last-admin count below.
                access._update_profile(connection, admin, Role.ADMIN, Status.APPROVED)
                monkeypatch.setattr(access, "_admin_count", lambda _connection: 1)
            else:
                assert access.bootstrap_admin(connection, admin).role == Role.ADMIN
                assert access.bootstrap_admin(connection, admin).id == admin
                with pytest.raises(access.AccessConflict):
                    access.bootstrap_admin(connection, regular)

            project_a, project_b = uuid4(), uuid4()
            for project in (project_a, project_b):
                connection.execute(text("""
                    INSERT INTO afa.projects (id, name, created_by) VALUES (:project, :name, :creator)
                """), {"project": project, "name": f"Fixture {project}", "creator": admin})
            connection.execute(text("""
                INSERT INTO afa.project_members (project_id, user_id, role) VALUES (:project, :user, 'VIEWER')
            """), {"project": project_a, "user": regular})

            identities = {token_for(identity, role="ADMIN"): identity for identity in (admin, regular, unconfirmed)}

            class AuthFixture(FakeAuth):
                def get_user(self, token):
                    if token not in identities:
                        raise InvalidAccessToken("Test authentication failure.")
                    return {"id": str(identities[token])}

            route_fixture = FastAPI()
            route_fixture.exception_handlers = app.exception_handlers.copy()

            @route_fixture.get("/probe/{project_id}")
            def project_probe(project=Depends(require_project_permission(Permission.PROJECT_MANAGE))):
                return project

            route_fixture.dependency_overrides = {
                get_auth_client: lambda: AuthFixture(None),
                get_engine: lambda: TransactionEngine(connection),
            }
            app.dependency_overrides.update(route_fixture.dependency_overrides)

            def headers(identity):
                return {"Authorization": "Bearer " + next(token for token, subject in identities.items() if subject == identity)}

            async def verify():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api, \
                        httpx.AsyncClient(transport=httpx.ASGITransport(app=route_fixture), base_url="http://test") as probe:
                    unsigned = headers(regular)  # Auth fixture verifies this synthetic session; its role claim is ignored.
                    administrator = headers(admin)
                    me = await api.get("/api/v1/users/me", headers=unsigned)
                    assert (me.json()["role"], me.json()["status"]) == ("VIEWER", "PENDING")
                    assert (await api.get("/api/v1/projects", headers=unsigned)).status_code == 403
                    assert (await api.get("/api/v1/admin/users", headers=unsigned)).status_code == 403
                    assert (await api.get("/api/v1/users/me", headers=headers(unconfirmed))).status_code == 403
                    assert (await api.patch(f"/api/v1/admin/users/{unconfirmed}/approve", headers=administrator)).status_code == 409
                    assert (await api.patch(f"/api/v1/admin/users/{admin}/role", headers=administrator, json={"role": "BA"})).status_code == 409
                    assert (await api.patch(f"/api/v1/admin/users/{admin}/reject", headers=administrator)).status_code == 409
                    assert (await api.patch(f"/api/v1/admin/users/{regular}/role", headers=unsigned, json={"role": "ADMIN"})).status_code == 403
                    assert (await api.patch(f"/api/v1/admin/users/{regular}/role", headers=administrator, json={"role": "PM", "status": "APPROVED"})).status_code == 422
                    users = (await api.get("/api/v1/admin/users", headers=administrator)).json()
                    assert any(row["id"] == str(unconfirmed) and not row["email_verified"] for row in users)
                    assert (await api.patch(f"/api/v1/admin/users/{regular}/approve", headers=administrator)).status_code == 200
                    allowed_response = await api.get("/api/v1/projects", headers=unsigned)
                    assert allowed_response.status_code == 200, (
                        allowed_response.status_code, allowed_response.json().get("detail"),
                    )
                    allowed = allowed_response.json()
                    assert [row["id"] for row in allowed] == [str(project_a)]
                    admin_projects = (await api.get("/api/v1/projects", headers=administrator)).json()
                    assert {str(project_a), str(project_b)}.issubset(row["id"] for row in admin_projects)
                    assert (await probe.get(f"/probe/{project_b}", headers=unsigned)).status_code == 404
                    assert (await probe.get(f"/probe/{uuid4()}", headers=unsigned)).status_code == 404
                    assert (await api.patch(f"/api/v1/admin/users/{regular}/role", headers=administrator, json={"role": "PM"})).status_code == 200
                    assert (await api.get("/api/v1/users/me", headers=unsigned)).json()["role"] == "PM"
                    assert (await probe.get(f"/probe/{project_a}", headers=unsigned)).status_code == 403
                    assert (await probe.get(f"/probe/{project_b}", headers=administrator)).status_code == 200
                    assert (await api.patch(f"/api/v1/admin/users/{regular}/reject", headers=administrator)).status_code == 200
                    assert (await api.get("/api/v1/users/me", headers=unsigned)).json()["status"] == "REJECTED"
                    assert (await api.get("/api/v1/projects", headers=unsigned)).status_code == 403

            try:
                asyncio.run(verify())
            finally:
                app.dependency_overrides.clear()
            assert connection.execute(text("""
                SELECT count(*) FROM pg_roles r
                WHERE r.rolname IN ('anon', 'authenticated', 'service_role')
                AND (has_schema_privilege(r.rolname, 'afa', 'USAGE')
                  OR has_table_privilege(r.rolname, 'afa.profiles', 'SELECT')
                  OR has_table_privilege(r.rolname, 'afa.projects', 'SELECT')
                  OR has_table_privilege(r.rolname, 'afa.project_members', 'SELECT'))
            """)).scalar_one() == 0
            transaction.rollback()
    finally:
        engine.dispose()
