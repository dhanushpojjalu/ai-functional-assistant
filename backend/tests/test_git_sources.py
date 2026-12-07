from types import SimpleNamespace

import pytest

from app.config import Settings
from app.project_models import Provider
from app.services.git_sources import GIT_OPTIONS, GitSources
from app.services.index_jobs import IndexingError
from app.services.repository_providers import InvalidRepository
from app.services.source import SourceFile, chunk_sources


COMMIT = "a" * 40


def test_clone_uses_only_public_https_and_never_checks_out(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.git_sources.shutil.which", lambda _: "git")
    monkeypatch.setenv("DATABASE_URL", "fixture-secret")
    git = GitSources(tmp_path, Settings(), lambda: False)
    calls = []

    def run(args, _deadline, **options):
        calls.append((args, options))
        return COMMIT.encode()

    monkeypatch.setattr(git, "_run", run)
    repository = SimpleNamespace(provider=Provider.GITHUB, url="https://github.com/example/fixture", branch="main")
    assert git.clone(repository, 60)[0] == COMMIT
    args, options = calls[0]
    assert args[-2] == "https://github.com/example/fixture.git"
    assert {"--depth=1", "--single-branch", "--no-checkout", "--no-recurse-submodules", "--template="} <= set(args)
    assert args[args.index("--branch") + 1] == "main" and options == {"clone": True}
    assert {"protocol.allow=never", "protocol.https.allow=always", "http.followRedirects=false",
            "http.sslVerify=true", "credential.helper="} <= set(GIT_OPTIONS)
    assert "DATABASE_URL" not in git.env and git.env["GIT_TERMINAL_PROMPT"] == "0"
    for url in ("file:///fixture", "https://github.com.example/fixture", "https://secret@github.com/example/fixture"):
        repository.url = url
        with pytest.raises(InvalidRepository):
            git.clone(repository, 60)
    assert len(calls) == 2


def test_blob_extraction_filters_paths_secrets_symlinks_and_large_files(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.git_sources.shutil.which", lambda _: "git")
    settings = Settings(index_file_bytes=120)
    git = GitSources(tmp_path, settings, lambda: False)
    blobs = {}
    tree = []

    def entry(path, content, *, mode="100644", kind="blob"):
        object_id = format(len(tree) + 1, "040x")
        blobs[object_id] = content
        tree.append(f"{mode} {kind} {object_id} {len(content)}\t{path}".encode())

    entry("src/rules.py", b"def price():\n    return 10\n")
    entry("src/types.tsx", b"export const price = 10;\n")
    entry("src/theme.css", b".card { padding: 12px; }\n")
    entry("db/rules.sql", b"select 1;\n")
    entry("src/private.py", b'api_key = "synthetic-fixture-key"\n')
    entry("src/binary.py", b"\x00binary")
    entry("src/huge.py", b"x" * 121)
    entry("src/link.py", b"../../outside.py", mode="120000")
    entry("src/submodule.py", b"", mode="160000", kind="commit")
    entry("../outside.py", b"untrusted")
    entry("src\\outside.py", b"untrusted")
    entry("src/node_modules/vendor.py", b"untrusted")
    entry(".git/blocked.py", b"untrusted")
    entry("src/credentials.yaml", b"untrusted")
    entry(".env.local", b"untrusted")
    entry("src/app.min.js", b"untrusted")
    entry("src/package-lock.json", b"untrusted")

    def run(args, *_args, **_options):
        return b"\0".join(tree) if "ls-tree" in args else blobs[args[-1]]

    monkeypatch.setattr(git, "_run", run)
    result = git.extract(COMMIT, float("inf"))
    assert result.discovered == 7
    assert [item.path for item in result.files] == ["src/rules.py", "src/types.tsx", "src/theme.css", "db/rules.sql"]
    git.settings = Settings(index_max_files=1)
    with pytest.raises(IndexingError, match="file count"):
        git.extract(COMMIT, float("inf"))


def test_python_boundaries_and_fallback_keep_exact_line_ranges():
    source = SourceFile("rules.py", "one = 1\ntwo = 2\nthree = 3\n@memoize\ndef price():\n    return 10\nfour = 4\n")
    chunks = list(chunk_sources([source], lines_per_chunk=5, overlap=1, byte_limit=100, syntax=True))
    assert (chunks[0].start, chunks[0].end) == (1, 3)
    assert any(chunk.start <= 4 and chunk.end >= 6 and "return 10" in chunk.content for chunk in chunks)
    invalid = SourceFile("invalid.py", "def malformed(\n    price = 10\n")
    fallback = list(chunk_sources([invalid], lines_per_chunk=5, overlap=1, byte_limit=100, syntax=True))
    assert [(item.start, item.end) for item in fallback] == [(1, 2)]
