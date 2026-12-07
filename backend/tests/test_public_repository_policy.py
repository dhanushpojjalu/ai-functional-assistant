import json
from uuid import uuid4

import httpx
import pytest

from app.project_models import Provider
from app.services import repository_providers as providers


def test_public_mvp_never_uses_private_credentials():
    project = uuid4()
    source = providers.parse_source(Provider.GITHUB,"https://github.com/example/private","main")
    config = json.dumps([{"project_id":str(project),"provider":"GITHUB","url":source.url,"token":"fixture_token_123456"}])
    requests = []
    def respond(request):
        requests.append(request)
        return httpx.Response(404)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        validation=providers.ProviderClient(http,config,public_only=True).validate(project,source)
    assert validation.status=="VALIDATION_FAILED" and "Only public" in validation.error
    assert len(requests)==1 and "authorization" not in requests[0].headers


@pytest.mark.parametrize("headers", [
    {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1800000120"},
    {"retry-after": "120"},
])
def test_provider_retry_honors_public_cooldown_across_instances(monkeypatch, headers):
    monkeypatch.setattr(providers,"_PUBLIC_BACKOFF",{})
    monkeypatch.setattr(providers,"time",lambda: 1_800_000_000)
    source=providers.parse_source(Provider.GITHUB,"https://github.com/example/rate-limited","main")
    requests=[]
    def respond(request):
        requests.append(request)
        return httpx.Response(403, headers=headers)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        first=providers.ProviderClient(http,public_only=True).validate(uuid4(),source)
        second=providers.ProviderClient(http,public_only=True).validate(uuid4(),source)
    assert len(requests)==1 and first.rate_limited and second.rate_limited
    assert "Retry after" in first.error and "UTC" in first.error
