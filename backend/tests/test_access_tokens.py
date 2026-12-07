import asyncio
import base64
import json
from time import time
from uuid import uuid4

import httpx
import pytest

from app.dependencies import get_auth_client
from app.main import app
from app.services.access_tokens import is_browser_key, verify_access_token
from app.services.supabase_auth import InvalidAccessToken, SupabaseAuthError


def token_for(user_id, **overrides):
    payload = {
        "aud": "authenticated", "iss": "https://example.invalid/auth/v1",
        "sub": str(user_id), "exp": int(time()) + 600, **overrides,
    }
    segment = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return "test." + segment + ".test"


class FakeAuth:
    base_url = "https://example.invalid/auth/v1"

    def __init__(self, user_id, *, denied=False):
        self.user_id = user_id
        self.denied = denied
        self.received = []

    def get_user(self, token):
        self.received.append(token)
        if self.denied:
            raise InvalidAccessToken("Test authentication failure.")
        return {"id": str(self.user_id)}


@pytest.mark.parametrize("override", [
    {"aud": "anon"}, {"iss": "https://different.invalid/auth/v1"}, {"exp": 0},
    {"exp": True}, {"sub": None}, {"is_anonymous": True},
])
def test_claims_must_match_expected_auth_project_and_session(override):
    user_id = uuid4()
    auth = FakeAuth(user_id)
    with pytest.raises(InvalidAccessToken):
        verify_access_token(auth, token_for(user_id, **override))
    assert not auth.received


def test_verified_user_must_match_token_subject():
    subject = uuid4()
    token = token_for(subject, role="ADMIN", aud=["authenticated"])
    valid = FakeAuth(subject)
    assert verify_access_token(valid, token) == subject
    assert valid.received == [token]
    with pytest.raises(InvalidAccessToken):
        verify_access_token(FakeAuth(uuid4()), token)
    with pytest.raises(InvalidAccessToken):
        verify_access_token(FakeAuth(subject, denied=True), token)


def api_get(path, headers=None):
    async def perform():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(path, headers=headers)

    return asyncio.run(perform())


def test_missing_bearer_returns_401_without_database_credentials():
    response = api_get("/api/v1/users/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("variant", ["expired", "rejected by Auth", "unavailable"])
def test_invalid_or_expired_bearer_never_opens_application_database(variant):
    identity = uuid4()
    auth = FakeAuth(identity, denied=variant == "rejected by Auth")
    token = token_for(identity, exp=0) if variant == "expired" else token_for(identity)
    if variant == "unavailable":
        def unavailable(_token):
            raise SupabaseAuthError("Internal provider detail")
        auth.get_user = unavailable
    app.dependency_overrides[get_auth_client] = lambda: auth
    try:
        response = api_get("/api/v1/users/me", {"Authorization": "Bearer " + token})
        assert response.status_code == (503 if variant == "unavailable" else 401)
        assert "Internal provider detail" not in response.text
        assert token not in response.text
    finally:
        app.dependency_overrides.pop(get_auth_client, None)


def test_public_configuration_is_allowlisted():
    class Config:
        base_url = FakeAuth.base_url
        api_key = token_for(uuid4(), role="anon")
        database_url = "synthetic-private-setting"

    app.dependency_overrides[get_auth_client] = Config
    try:
        response = api_get("/api/v1/auth/config")
        assert response.status_code == 200
        assert response.json() == {"url": "https://example.invalid", "publishable_key": Config.api_key}
        assert response.headers["cache-control"] == "no-store"
        Config.api_key = token_for(uuid4(), role="service_role")
        response = api_get("/api/v1/auth/config")
        assert response.status_code == 503
        assert Config.api_key not in response.text
    finally:
        app.dependency_overrides.pop(get_auth_client, None)
    assert is_browser_key("sb_publishable_synthetic_key")
    assert not is_browser_key("sb_secret_synthetic_key")


def test_cors_allows_configured_origin_only():
    good = api_get("/api/v1/users/me", {"Origin": "http://127.0.0.1:5173"})
    bad = api_get("/api/v1/users/me", {"Origin": "https://untrusted.invalid"})
    assert good.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    assert "access-control-allow-origin" not in bad.headers
