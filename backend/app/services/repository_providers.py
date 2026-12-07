import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock
from time import monotonic, time
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx

from app.project_models import Provider

HOSTS = {Provider.GITHUB: "github.com", Provider.GITLAB: "gitlab.com"}
MAX_RESPONSE_BYTES = 262_144
_PUBLIC_BACKOFF = {}
_BACKOFF_LOCK = Lock()
PUBLIC_ONLY = "Only public repositories are available in this MVP."


class InvalidRepository(ValueError):
    pass


class ProviderFailure(Exception):
    def __init__(self, message, *, inaccessible=False, rate_limited=False):
        super().__init__(message)
        self.inaccessible = inaccessible
        self.rate_limited = rate_limited


@dataclass(frozen=True)
class RepositorySource:
    provider: Provider
    path: str
    branch: str

    @property
    def url(self):
        return f"https://{HOSTS[self.provider]}/{self.path}"

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Validation:
    source: RepositorySource
    status: str
    default_branch: str | None = None
    visibility: str | None = None
    error: str | None = None
    rate_limited: bool = False


def parse_source(provider, url, branch):
    try:
        if not url.isascii() or any(char.isspace() or ord(char) < 32 for char in url):
            raise ValueError
        parts = urlsplit(url)
        if (
            parts.scheme != "https" or parts.netloc.lower() != HOSTS[provider]
            or "?" in url or "#" in url or len(parts.path) > 512
        ):
            raise ValueError
        path = parts.path[1:].removesuffix("/")
        if path.lower().endswith(".git"):
            path = path[:-4]
        segments = path.split("/")
        if (
            len(segments) < 2 or len(segments) > 12
            or any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", part)
                   or part.endswith(".") or ".." in part for part in segments)
            or (provider == Provider.GITHUB and (
                len(segments) != 2 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", segments[0])
            ))
        ):
            raise ValueError
    except (KeyError, ValueError):
        raise InvalidRepository("Use an HTTPS repository URL for the selected GitHub or GitLab provider.") from None
    if not valid_branch(branch):
        raise InvalidRepository("Enter a valid Git branch name, such as main or release/v1.")
    return RepositorySource(provider, path.lower() if provider == Provider.GITHUB else path, branch)


def valid_branch(branch):
    return (
        isinstance(branch, str) and 0 < len(branch.encode("utf-8", errors="replace")) <= 255
        and branch.isprintable() and branch not in {"@", "HEAD"} and not branch.startswith("-") and not branch.endswith(".")
        and not any(char.isspace() or ord(char) < 32 or ord(char) == 127
                    or char in "~^:?*[\\%" for char in branch)
        and ".." not in branch and "@{" not in branch
        and all(part and not part.startswith(".") and not part.endswith(".lock") for part in branch.split("/"))
    )


@dataclass(frozen=True)
class Credentials:
    tokens: dict = field(default_factory=dict, repr=False)

    @classmethod
    def load(cls, value):
        try:
            entries = json.loads(value)
            if not isinstance(entries, list):
                raise ValueError
            tokens = {}
            for entry in entries:
                if set(entry) != {"project_id", "provider", "url", "token"}:
                    raise ValueError
                project_id, provider = UUID(entry["project_id"]), Provider(entry["provider"])
                source = parse_source(provider, entry["url"], "main")
                token = entry["token"]
                if not re.fullmatch(r"[A-Za-z0-9._~+/-]{12,512}", token):
                    raise ValueError
                key = (project_id, provider, source.path)
                if key in tokens:
                    raise ValueError
                tokens[key] = token
            return cls(tokens)
        except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
            raise ProviderFailure("Server repository credential configuration is invalid.") from None

    def token_for(self, project_id, source):
        return self.tokens.get((project_id, source.provider, source.path))


class ProviderClient:
    def __init__(self, http, credential_json="[]", *, public_only=False):
        self.http = http
        self.credential_json = credential_json
        self.public_only = public_only

    def _rate_limit(self, host, headers):
        now = int(time())
        retry = headers.get("retry-after", "")
        reset = headers.get("x-ratelimit-reset", "") if headers.get("x-ratelimit-remaining") == "0" else ""
        boundaries = []
        if re.fullmatch(r"[0-9]{1,8}", retry):
            boundaries.append(now + min(int(retry), 86400))
        if re.fullmatch(r"[0-9]{1,10}", reset) and now < int(reset) <= now + 86400:
            boundaries.append(int(reset))
        until = max(boundaries, default=now + 60)
        provider = "GitHub" if host == "api.github.com" else "GitLab"
        message = f"{provider} rate limited public validation. "
        if boundaries:
            message += "Retry after " + datetime.fromtimestamp(until, UTC).strftime("%H:%M:%S UTC on %d %b") + "."
        else:
            message += "Wait at least one minute before trying again."
        failure = ProviderFailure(message, rate_limited=True)
        if self.public_only:
            with _BACKOFF_LOCK:
                _PUBLIC_BACKOFF[host] = (max(until, now + 1), message)
        return failure

    def _get(self, destination, token, deadline):
        host = urlsplit(destination).hostname
        if self.public_only:
            with _BACKOFF_LOCK:
                until, message = _PUBLIC_BACKOFF.get(host, (0, ""))
            if time() < until:
                raise ProviderFailure(message, rate_limited=True)
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ProviderFailure("The repository provider request timed out.")
        try:
            with self.http.stream("GET", destination, headers=headers, follow_redirects=False,
                                  timeout=httpx.Timeout(min(remaining, 6), connect=min(remaining, 3))) as response:
                status = response.status_code
                if status == 429 or (status == 403 and (
                    response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers
                )):
                    raise self._rate_limit(host, response.headers)
                if status in {401, 403, 404}:
                    raise ProviderFailure("The requested resource is unavailable.", inaccessible=True)
                if 300 <= status < 400:
                    raise ProviderFailure("The provider redirected the request. Use the current repository URL.")
                if status != 200:
                    raise ProviderFailure("The repository provider could not complete the request.")
                if response.headers.get("content-encoding", "identity") != "identity":
                    raise ProviderFailure("The repository provider returned an unexpected response.")
                chunks = []
                size = 0
                # Mock transports can supply an already-buffered response.
                body = (response.content,) if response.is_stream_consumed else response.iter_raw()
                for chunk in body:
                    if monotonic() > deadline:
                        raise ProviderFailure("The repository provider request timed out.")
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise ProviderFailure("The repository provider response exceeded the size limit.")
                    chunks.append(chunk)
            data = json.loads(b"".join(chunks))
        except httpx.TimeoutException:
            raise ProviderFailure("The repository provider request timed out.") from None
        except httpx.RequestError:
            raise ProviderFailure("The repository provider could not be reached.") from None
        except (ValueError, RecursionError):
            raise ProviderFailure("The repository provider returned an invalid response.") from None
        if not isinstance(data, dict):
            raise ProviderFailure("The repository provider returned an invalid response.")
        return data

    def validate(self, project_id, source):
        deadline = monotonic() + 12
        visibility = default_branch = None
        if source.provider == Provider.GITHUB:
            base = "https://api.github.com/repos/" + quote(source.path, safe="/")
            branch_path = "/branches/"
            path_field = "full_name"
        else:
            base = "https://gitlab.com/api/v4/projects/" + quote(source.path, safe="")
            branch_path = "/repository/branches/"
            path_field = "path_with_namespace"

        try:
            token = None
            try:
                metadata = self._get(base, token, deadline)
            except ProviderFailure as error:
                if not error.inaccessible:
                    raise
                if self.public_only:
                    raise ProviderFailure("Public repository not found or inaccessible. " + PUBLIC_ONLY) from None
                token = Credentials.load(self.credential_json).token_for(project_id, source)
                if not token:
                    raise ProviderFailure(
                        "Repository not found or private. Check the URL and the server credential for this project."
                    ) from None
                try:
                    metadata = self._get(base, token, deadline)
                except ProviderFailure as retry:
                    if retry.inaccessible:
                        raise ProviderFailure("The configured credential cannot access this repository.") from None
                    raise

            path = metadata.get(path_field)
            default = metadata.get("default_branch")
            reported = metadata.get("visibility")
            if (not isinstance(path, str) or (path.lower() if source.provider == Provider.GITHUB else path) != source.path
                    or not isinstance(reported, str) or reported not in {"public", "private", "internal"}):
                raise ProviderFailure("The repository provider returned unexpected repository metadata.")
            default_branch = default if valid_branch(default) else None
            visibility = reported.upper()
            if self.public_only and visibility != "PUBLIC":
                raise ProviderFailure(PUBLIC_ONLY)
            if visibility != "PUBLIC" and not token:
                raise ProviderFailure("A scoped server credential is required for this repository.")
            try:
                branch = self._get(base + branch_path + quote(source.branch, safe=""), token, deadline)
            except ProviderFailure as error:
                if error.inaccessible:
                    raise ProviderFailure("The selected branch was not found or is inaccessible.") from None
                raise
            if branch.get("name") != source.branch:
                raise ProviderFailure("The repository provider returned unexpected branch metadata.")
            canonical = parse_source(source.provider, f"https://{HOSTS[source.provider]}/{path}", source.branch)
            return Validation(canonical, "CONNECTED", default_branch, visibility)
        except InvalidRepository:
            return Validation(source, "VALIDATION_FAILED", default_branch, visibility, "The provider returned an unsupported repository path.")
        except ProviderFailure as error:
            return Validation(source, "VALIDATION_FAILED", default_branch, visibility, str(error), error.rate_limited)
