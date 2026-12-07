import json
from uuid import uuid4

import httpx
import pytest

from app.project_models import Provider
from app.services.repository_providers import Credentials, InvalidRepository, ProviderClient, parse_source

GITHUB = Provider.GITHUB
GITLAB = Provider.GITLAB


@pytest.mark.parametrize("url", [
    "http://github.com/owner/repo", "file:///etc/passwd", "ssh://github.com/owner/repo",
    "https://127.0.0.1/owner/repo", "https://[::1]/owner/repo", "https://localhost/owner/repo",
    "https://github.com:443/owner/repo", "https://github.com.evil.invalid/owner/repo",
    "https://user:password@github.com/owner/repo", "https://github.com./owner/repo",
    "https://github.com/owner/repo?token=example", "https://github.com/owner/repo#fragment",
    "https://github.com/owner/%2e%2e/repo", "https://github.com/owner/../repo",
    "https://github.com/owner/repo/other", "https://github.com/owner\\repo", "https://gitlab.com/owner/repo",
])
def test_unsafe_repo_urls_rejected(url):
    with pytest.raises(InvalidRepository):
        parse_source(GITHUB, url, "main")


@pytest.mark.parametrize("branch", ["", "HEAD", "-main", "bad name", "a/../b", "a//b", "main.lock", "a@{b", "main%2fnew"])
def test_invalid_branch_names(branch):
    with pytest.raises(InvalidRepository):
        parse_source(GITHUB, "https://github.com/owner/repo", branch)


def test_repository_normalization_preserves_full_gitlab_path():
    github = parse_source(GITHUB, "https://GitHub.com/Owner/Repo.git/", "release/v1")
    assert github.url == "https://github.com/owner/repo"
    a = parse_source(GITLAB, "https://gitlab.com/Group/Subgroup/repo.git", "main")
    b = parse_source(GITLAB, "https://gitlab.com/Other/Subgroup/repo", "main")
    assert a.path == "Group/Subgroup/repo"
    assert a.path != b.path


@pytest.mark.parametrize("provider, url, destination, branch_path, path_field, path", [
    (GITHUB, "https://github.com/owner/repo", "https://api.github.com/repos/owner/repo",
     "/branches/", "full_name", "Owner/Repo"),
    (GITLAB, "https://gitlab.com/group/sub/repo", "https://gitlab.com/api/v4/projects/group%2Fsub%2Frepo",
     "/repository/branches/", "path_with_namespace", "group/sub/repo"),
])
def test_public_validation_uses_fixed_api_and_encoded_branch(provider, url, destination, branch_path, path_field, path):
    requests = []

    def respond(request):
        requests.append(str(request.url))
        assert "authorization" not in request.headers
        if str(request.url) == destination:
            return httpx.Response(200, json={path_field: path, "visibility": "public", "default_branch": "main"})
        return httpx.Response(200, json={"name": "release/v1"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        result = ProviderClient(http).validate(uuid4(), parse_source(provider, url, "release/v1"))
    assert result.status == "CONNECTED"
    assert requests == [destination, destination + branch_path + "release%2Fv1"]
    assert result.visibility == "PUBLIC" and result.default_branch == "main"


def test_private_credential_is_exactly_scoped_and_never_follows_redirect():
    owner, other = uuid4(), uuid4()
    secret = "test_token_only_here"
    url = "https://gitlab.com/Group/nested/repo"
    source = parse_source(GITLAB, url, "main")
    raw = json.dumps([{"project_id": str(owner), "provider": "GITLAB", "url": url, "token": secret}])
    requests = []

    def respond(request):
        requests.append(request)
        assert request.url.host == "gitlab.com"
        if request.headers.get("authorization"):
            assert request.headers["authorization"] == f"Bearer {secret}"
            return httpx.Response(302, headers={"location": "https://example.invalid/"})
        return httpx.Response(404)

    mapping = Credentials.load(raw)
    assert mapping.token_for(owner, source) == secret
    assert not mapping.token_for(other, source)
    assert not mapping.token_for(owner, parse_source(GITLAB, url.lower(), "main"))
    assert secret not in repr(mapping)
    with httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=True) as http:
        client = ProviderClient(http, raw)
        outside = client.validate(other, source)
        scoped = client.validate(owner, source)
    assert len(requests) == 3
    assert "redirected" in scoped.error
    assert "credential" in outside.error
    assert secret not in repr(scoped) + repr(outside)


def test_private_validation_checks_branch_with_scoped_credential():
    project = uuid4()
    source = parse_source(GITHUB, "https://github.com/owner/private", "main")
    config = json.dumps([{"project_id": str(project), "provider": "GITHUB", "url": source.url, "token": "sample_scoped_token"}])

    def respond(request):
        if not request.headers.get("authorization"):
            return httpx.Response(404)
        if request.url.path.endswith("/branches/main"):
            return httpx.Response(200, json={"name": "main"})
        return httpx.Response(200, json={"full_name": "owner/private", "visibility": "private", "default_branch": "main"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        result = ProviderClient(http, config).validate(project, source)
    assert result.status == "CONNECTED" and result.visibility == "PRIVATE"


@pytest.mark.parametrize("mode, snippet", [
    ("timeout", "timed out"), ("invalid", "invalid response"), ("oversize", "size limit"),
    ("rate_limit", "rate limited"), ("missing_branch", "selected branch"),
    ("wrong_branch", "unexpected branch metadata"),
])
def test_provider_failures_are_sanitized(mode, snippet):
    def respond(request):
        if mode == "timeout":
            raise httpx.ReadTimeout("upstream confidential detail", request=request)
        if mode == "invalid":
            return httpx.Response(200, text="not JSON confidential detail")
        if mode == "oversize":
            return httpx.Response(200, content=b"x" * 262_145)
        if mode == "rate_limit":
            return httpx.Response(429)
        if "/branches/" in request.url.path:
            return httpx.Response(404) if mode == "missing_branch" else httpx.Response(200, json={"name": "other"})
        return httpx.Response(200, json={"full_name": "owner/repo", "visibility": "public", "default_branch": "main"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        result = ProviderClient(http).validate(uuid4(), parse_source(GITHUB, "https://github.com/owner/repo", "main"))
    assert result.status == "VALIDATION_FAILED"
    assert snippet in result.error
    assert "confidential" not in result.error
