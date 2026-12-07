import ast
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".xml", ".properties", ".md", ".txt",
    ".html", ".htm", ".css", ".scss", ".sql", ".rst", ".go", ".rb", ".php", ".cs", ".kt",
}
IGNORED_DIRECTORIES = {
    "node_modules", "venv", "virtualenv", "__pycache__", "site-packages",
    "build", "dist", "out", "target", "coverage", "vendor", "generated", "bower_components",
}
IGNORED_FILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "poetry.lock",
    "uv.lock", "composer.lock", "gemfile.lock", "cargo.lock", "pipfile.lock", "id_rsa", "id_ed25519",
}
SECRET_NAME = re.compile(r"(?:^|[._-])(?:secrets?|credentials?|keystore|passwords?)(?:[._-]|$)", re.I)
GENERATED_NAME = re.compile(r"(?:\.min\.|\.generated\.|_generated\.|\.bundle\.|\.d\.ts$|_pb2\.py$)", re.I)
SECRET_CONTENT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:ghp_|github_pat_|glpat-|sb_secret_)[\w-]{12,}"
    r"|(?:gh[osu]_|glrt-|xox[baprs]-|npm_|pypi-|sk_live_|rk_live_|AIza)[\w-]{16,}"
    r"|(?:AKIA|ASIA)[A-Z0-9]{16}\b|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
    r"|(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?)://[^\s:/]+:[^\s@]+@"
    r"|[\"']?(?:api[_-]?key|access[_-]?token|client[_-]?secret|password|secret[_-]?key)"
    r"[\"']?\s*[:=]\s*(?:[\"'][^\"'\r\n]{6,}[\"']|[A-Z0-9_+/=-]{12,}\s*$)",
    re.I | re.M,
)
GENERATED_HEADER = re.compile(r"(?im)^\s*(?:[#/*;]+\s*)?(?:@generated\b|code generated\b|auto[- ]generated\b)")


@dataclass(frozen=True)
class SourceFile:
    path: str
    content: str


@dataclass(frozen=True)
class Chunk:
    path: str
    start: int
    end: int
    content: str


def is_source_path(path):
    if len(path.encode("utf-8")) > 1024 or "\\" in path or any(ord(char) < 32 or ord(char) == 127 for char in path):
        return False
    parts = path.lower().split("/")
    if any(not part or part.startswith(".") or SECRET_NAME.search(part) for part in parts):
        return False
    name = parts[-1]
    return (
        not IGNORED_DIRECTORIES.intersection(parts[:-1]) and name not in IGNORED_FILES
        and not GENERATED_NAME.search(name) and Path(name).suffix in EXTENSIONS
    )


def source_from_bytes(path, data):
    if any(byte < 32 and byte not in (9, 10, 13) for byte in data):
        return None
    try:
        content = data.decode("utf-8-sig")
    except UnicodeError:
        return None
    if content.strip() and not SECRET_CONTENT.search(content) and not GENERATED_HEADER.search(content[:512]):
        return SourceFile(path, content)
    return None


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _read(path, root, limit):
    info = path.lstat()
    if _is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink > 1 or info.st_size > limit:
        return None
    if path.resolve() != path or not path.is_relative_to(root):
        return None
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            return None
        if path.resolve() != path or not path.is_relative_to(root):
            return None
        data = stream.read(limit + 1)
    return data if len(data) <= limit else None


def _standalone_git_head(root):
    git = root / ".git"
    try:
        if _is_link(git.lstat()) or not git.is_dir():
            return None
        head = _read(git / "HEAD", git, 1024)
        if not head:
            return None
        head = head.decode("ascii").strip()
        if head.startswith("ref: "):
            name = head[5:]
            if not re.fullmatch(r"refs/[A-Za-z0-9_./-]+", name) or ".." in name:
                return None
            ref_path = git / name
            if ref_path.is_file():
                head = (_read(ref_path, git, 1024) or b"").decode("ascii").strip()
            else:
                packed_path = git / "packed-refs"
                packed = _read(packed_path, git, 1_048_576) if packed_path.is_file() else None
                head = next(
                    (line.split()[0] for line in (packed or b"").decode("ascii").splitlines()
                     if line.endswith(f" {name}")), "",
                )
        return head.lower() if re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", head) else None
    except (OSError, UnicodeError):
        return None


def extract_sources(path, *, file_limit, repository_limit, timeout_seconds=15):
    if _is_link(path.lstat()) or not path.is_dir() or path.absolute() != path.resolve():
        raise ValueError("Select a regular repository directory without symlinks or traversal.")
    root = path.resolve()
    files = []
    total = 0
    entries = 0
    deadline = monotonic() + timeout_seconds

    def walk(directory):
        nonlocal total, entries
        if not directory.resolve().is_relative_to(root):
            return
        for item in os.scandir(directory):
            if monotonic() > deadline:
                raise ValueError("Repository extraction exceeded its time limit.")
            entries += 1
            if entries > 20_000:
                raise ValueError("Repository has too many directory entries for this local run.")
            name = item.name.lower()
            if name.startswith(".") or SECRET_NAME.search(name):
                continue
            info = item.stat(follow_symlinks=False)
            if _is_link(info):
                continue
            candidate = Path(item.path)
            if stat.S_ISDIR(info.st_mode):
                if name not in IGNORED_DIRECTORIES:
                    walk(candidate)
                continue
            relative = candidate.relative_to(root).as_posix()
            if not is_source_path(relative):
                continue
            data = _read(candidate, root, file_limit)
            if data is None:
                continue
            total += len(data)
            if total > repository_limit:
                raise ValueError("Repository exceeds the configured source size limit.")
            source = source_from_bytes(relative, data)
            if source is not None:
                files.append(source)

    walk(root)
    return sorted(files, key=lambda source: source.path), _standalone_git_head(root)


def _python_boundaries(source):
    if not source.path.lower().endswith(".py"):
        return set()
    try:
        return {
            min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)]) - 1
            for node in ast.walk(ast.parse(source.content))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }
    except (SyntaxError, ValueError, RecursionError):
        return set()


def chunk_sources(files, *, lines_per_chunk, overlap, byte_limit, syntax=False):
    if not 0 <= overlap < lines_per_chunk or byte_limit < 4:
        raise ValueError("Chunk overlap must be smaller than the chunk size.")
    seen = set()
    for source in files:
        boundaries = _python_boundaries(source) if syntax else set()
        lines = source.content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if lines[-1] == "":
            lines.pop()
        start = 0
        while start < len(lines):
            end = start
            size = 0
            breaks = []
            syntax_breaks = []
            while end < min(len(lines), start + lines_per_chunk):
                line_bytes = len(lines[end].encode("utf-8"))
                if size + line_bytes + (end > start) > byte_limit:
                    break
                if end - start >= max(3, overlap + 1):
                    if end in boundaries:
                        syntax_breaks.append(end)
                    elif not lines[end].strip():
                        breaks.append(end)
                size += line_bytes + (end > start)
                end += 1
            if end == start:
                # Split a long line without losing its source line number.
                fragment = ""
                fragment_bytes = 0
                for character in lines[start]:
                    char_bytes = len(character.encode("utf-8"))
                    if fragment_bytes + char_bytes > byte_limit:
                        if fragment.strip() and (source.path, fragment) not in seen:
                            seen.add((source.path, fragment))
                            yield Chunk(source.path, start + 1, start + 1, fragment)
                        fragment, fragment_bytes = "", 0
                    fragment += character
                    fragment_bytes += char_bytes
                end = start + 1
                content = fragment
            else:
                preferred = syntax_breaks or breaks
                if end < len(lines) and preferred:
                    end = preferred[-1]
                content = "\n".join(lines[start:end])
            key = (source.path, content)
            if content.strip() and key not in seen:
                seen.add(key)
                yield Chunk(source.path, start + 1, end, content)
            if end == len(lines):
                break
            start = max(start + 1, end - overlap)
