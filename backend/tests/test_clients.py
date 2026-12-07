import json

import httpx
import pytest
from sqlalchemy import URL

from app.config import Settings
from app.database import create_database_engine
from app.services.ollama import OllamaClient, OllamaError
from app.services.supabase_auth import InvalidAccessToken, SupabaseAuthClient


def test_database_engine_accepts_supabase_url_without_opening_a_connection():
    url = URL.create("postgresql", username="postgres.example", host="db.example.invalid", database="postgres", password="a%?@")
    settings = Settings(_env_file=None, database_url=url.render_as_string(hide_password=False))
    engine = create_database_engine(settings)
    try:
        assert engine.url.drivername == "postgresql+psycopg"
        assert engine.url.password == url.password
        assert engine.url.query["sslmode"] == "require"
        assert url.password not in repr(engine.url)
    finally:
        engine.dispose()


def test_ollama_generation_and_embeddings_use_config():
    settings = Settings(
        _env_file=None,
        ollama_base_url="http://ollama.example.invalid",
        ollama_num_ctx=2048,
        ollama_keep_alive="30m",
        ollama_llm_model="test-llm",
        ollama_embed_model="test-embed",
        ollama_embed_dimensions=1024,
    )

    def respond(request):
        body = json.loads(request.content)
        assert body["options"] == {"num_ctx": 2048}
        assert body["keep_alive"] == "30m"
        if request.url.path == "/api/generate":
            assert body["model"] == "test-llm"
            assert body["stream"] is False
            return httpx.Response(200, json={"response": "OK", "done": True})
        assert request.url.path == "/api/embed"
        assert body["model"] == "test-embed"
        assert body["input"] == ["test"]
        return httpx.Response(200, json={"embeddings": [[0.1] * 1024]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = OllamaClient(settings, http)
        assert client.generate("test") == "OK"
        assert len(client.embed(["test"])[0]) == 1024


def test_ollama_timeout_hides_upstream_details():
    def respond(request):
        raise httpx.ReadTimeout("private upstream details", request=request)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        with pytest.raises(OllamaError, match=r"^Ollama request timed out\.$"):
            OllamaClient(Settings(_env_file=None), http).list_models()


@pytest.mark.parametrize("status", [200, 401])
def test_supabase_verifies_bearer_token_with_auth_service(status):
    settings = Settings(
        _env_file=None,
        supabase_url="https://project.example.invalid",
        supabase_publishable_key="test-public-key",
    )

    def respond(request):
        assert str(request.url) == "https://project.example.invalid/auth/v1/user"
        assert request.headers["apikey"] == "test-public-key"
        assert request.headers["Authorization"] == "Bearer example-access-token"
        return httpx.Response(status, json={"id": "example-user"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        auth = SupabaseAuthClient(settings, http)
        if status == 200:
            assert auth.get_user("example-access-token")["id"] == "example-user"
        else:
            with pytest.raises(InvalidAccessToken):
                auth.get_user("example-access-token")
