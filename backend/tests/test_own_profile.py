from os import environ
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from app.access_models import Role, Status
from app.config import Settings
from app.database import create_database_engine
from app.dependencies import current_user_id, get_engine
from app.main import app
from app.profile_models import ProfileUpdate
from app.services import access
from test_access_integration import TransactionEngine, seed_auth_user


@pytest.mark.parametrize("body", [
    {}, {"name": "   "}, {"name": None}, {"name": "Bad\nName"}, {"designation": "x" * 101},
    {"phone_number": "abc"}, {"phone_number": "+123"}, {"phone_number": "+1234567890123456"},
    {"department": "x" * 101}, {"status": "APPROVED"}, {"role": "ADMIN"},
    {"email_verified": True}, {"email": "replace@example.invalid"}, {"id": str(uuid4())},
])
def test_profile_rejects_invalid_updates(body):
    with pytest.raises(ValidationError):
        ProfileUpdate.model_validate(body)


def test_anonymous_profile_requests_are_denied():
    with TestClient(app) as client:
        assert client.get("/api/v1/profile/me").status_code == 401
        assert client.patch("/api/v1/profile/me", json={"name":"Anonymous"}).status_code == 401


@pytest.mark.skipif(environ.get("RUN_PROJECT_DB_INTEGRATION") != "1", reason="Hosted PostgreSQL required.")
def test_approved_profile_round_trip_and_privacy(monkeypatch):
    engine = create_database_engine(Settings())
    try:
        with engine.connect() as connection:
            actors = {}
            for role in Role:
                uid = seed_auth_user(connection)
                access._update_profile(connection, uid, role, Status.APPROVED)
                actors[role] = uid
            pending = seed_auth_user(connection)
            rejected = seed_auth_user(connection)
            access._update_profile(connection, rejected, Role.VIEWER, Status.REJECTED)
            identity = [pending]
            monkeypatch.setitem(app.dependency_overrides, current_user_id, lambda: identity[0])
            monkeypatch.setitem(app.dependency_overrides, get_engine, lambda: TransactionEngine(connection))
            root = "/api/v1/profile/me"
            with TestClient(app) as client:
                for uid in (pending,rejected):
                    identity[0] = uid
                    assert client.get(root).status_code == 403
                    assert client.patch(root,json={"name":"Unavailable"}).status_code == 403
                for role,uid in actors.items():
                    identity[0] = uid
                    assert client.get(root).json()["email_verified"] is True
                    saved = client.patch(root,json={"name":f"  Test profile {role}  ","phone_number":"+1 (202) 555-0102",
                                                     "designation":"QA engineer","department":"Verification"})
                    assert saved.status_code==200
                    data=saved.json()
                    assert data["name"] == f"Test profile {role}" and data["role"]==role
                    assert client.get(root).json()==data
                    context=client.get("/api/v1/users/me").json()
                    assert context["name"]==data["name"] and "phone_number" not in context
                    assert client.patch(root,json={"user_id":str(actors[Role.ADMIN]),"role":"ADMIN","name":"Other"}).status_code==422
                    assert client.patch(f"/api/v1/profile/{actors[Role.ADMIN]}",json={"name":"Other"}).status_code==404
                    clear=client.patch(root,json={"phone_number":None,"designation":"","department":None}).json()
                    assert all(clear[key] is None for key in ("phone_number","designation","department"))
                identity[0]=actors[Role.ADMIN]
                search=client.post("/api/v1/admin/users/search",json={"query":"Test profile VIEWER"})
                assert search.status_code==200 and search.json()[0]["id"]==str(actors[Role.VIEWER])
                assert "phone_number" not in search.json()[0] and "designation" not in search.json()[0]
            connection.rollback()
    finally:
        engine.dispose()
