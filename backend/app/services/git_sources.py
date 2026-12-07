import os
import re
import shutil
import signal
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic, sleep

from app.services.index_jobs import IndexingError
from app.services.repository_providers import parse_source
from app.services.source import is_source_path, source_from_bytes

GIT_OPTIONS = (
    "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
    "-c", "http.followRedirects=false", "-c", "http.sslVerify=true", "-c", "http.proxy=",
    "-c", "http.maxRequests=1", "-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=30",
    "-c", "credential.helper=", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false",
    "-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "fetch.fsckObjects=true",
    "-c", "pack.threads=1", "-c", "core.deltaBaseCacheLimit=16m",
)
OBJECT_ID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})")


@dataclass(frozen=True)
class Extracted:
    files: list
    discovered: int


def _size(directory):
    total = 0
    for root, _, names in os.walk(directory):
        for name in names:
            try:
                info = (Path(root) / name).lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def _stop(process):
    if process.poll() is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
    process.wait(timeout=5)


class GitSources:
    """Read public Git objects in a disposable directory, without a checkout."""

    def __init__(self, workspace, settings, stopped):
        self.workspace = Path(workspace)
        self.repository = self.workspace / "repo"
        self.settings = settings
        self.stopped = stopped
        self.git = shutil.which("git")
        if not self.git:
            raise IndexingError("Git is unavailable in the indexing worker.")
        self.env = {
            "PATH": os.defpath, "HOME": str(self.workspace), "XDG_CONFIG_HOME": str(self.workspace),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "GIT_ALLOW_PROTOCOL": "https",
            "LC_ALL": "C",
        }
        if os.name == "nt":
            self.env["SystemRoot"] = os.environ["SystemRoot"]
            self.env["PATH"] = str(Path(self.git).parent) + os.pathsep + os.defpath

    def _check(self, deadline):
        if self.stopped():
            raise IndexingError("The indexing worker stopped. Retry the job.")
        if monotonic() >= deadline:
            raise IndexingError("Git processing exceeded the configured time limit.")

    def _run(self, args, deadline, *, limit=4096, clone=False):
        self._check(deadline)
        with TemporaryFile(dir=self.workspace) as output:
            process = subprocess.Popen(
                [self.git, *GIT_OPTIONS, *args], cwd=self.workspace, env=self.env,
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                start_new_session=os.name == "posix",
            )
            try:
                while True:
                    self._check(deadline)
                    if os.fstat(output.fileno()).st_size > limit:
                        raise IndexingError("Git output exceeds the configured limit.")
                    if clone and _size(self.repository) > self.settings.index_clone_bytes:
                        raise IndexingError("Repository exceeds the configured clone size limit.")
                    code = process.poll()
                    if code is not None:
                        if code:
                            raise IndexingError("Git could not read the requested public branch within the worker limits.")
                        output.seek(0)
                        data = output.read(limit + 1)
                        if len(data) > limit:
                            raise IndexingError("Git output exceeds the configured limit.")
                        return data
                    sleep(0.1 if clone else 0.01)
            finally:
                _stop(process)

    def clone(self, repository, deadline):
        source = parse_source(repository.provider, repository.url, repository.branch)
        self._run([
            "clone", "--depth=1", "--single-branch", "--no-checkout", "--no-tags",
            "--no-recurse-submodules", "--template=", "--branch", source.branch,
            "--", source.url + ".git", str(self.repository),
        ], deadline, clone=True)
        size = _size(self.repository)
        if size > self.settings.index_clone_bytes:
            raise IndexingError("Repository exceeds the configured clone size limit.")
        commit = self._run(["-C", str(self.repository), "rev-parse", "--verify", "HEAD^{commit}"], deadline).strip()
        if not OBJECT_ID.fullmatch(commit):
            raise IndexingError("Git did not return a valid commit ID.")
        return commit.decode("ascii"), size

    def extract(self, commit, deadline):
        if not OBJECT_ID.fullmatch(commit.encode("ascii")):
            raise IndexingError("Git did not return a valid commit ID.")
        base = ["-C", str(self.repository)]
        entries = self._run([*base, "ls-tree", "-rlz", commit], deadline, limit=4 * 1024 * 1024)
        files = []
        discovered = total = 0
        for entry in entries.split(b"\0"):
            self._check(deadline)
            metadata, _, raw_path = entry.partition(b"\t")
            fields = metadata.split()
            if len(fields) != 4:
                continue
            mode, kind, object_id, size = fields
            if mode not in (b"100644", b"100755") or kind != b"blob" or not OBJECT_ID.fullmatch(object_id) or not size.isdigit():
                continue
            try:
                path = raw_path.decode("utf-8")
            except UnicodeError:
                continue
            if not is_source_path(path):
                continue
            discovered += 1
            if discovered > self.settings.index_max_files:
                raise IndexingError("Repository exceeds the configured source file count.")
            if int(size) > self.settings.index_file_bytes:
                continue
            total += int(size)
            if total > self.settings.index_source_bytes:
                raise IndexingError("Repository exceeds the configured source size limit.")
            data = self._run([*base, "cat-file", "blob", object_id.decode("ascii")], deadline,
                             limit=self.settings.index_file_bytes)
            source = source_from_bytes(path, data)
            if source is not None:
                files.append(source)
        return Extracted(files, discovered)
