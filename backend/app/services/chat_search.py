"""Scoped ranking and source windows for interactive chat."""

import re
from dataclasses import dataclass, replace
from json import dumps

from sqlalchemy import text

from app.services.vector_store import ProjectMatch, _vector, _vector_schema, keywords

_METHOD = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+[\x60\"']?(/[a-zA-Z0-9_./{}-]*)", re.I)
_OVERVIEW = re.compile(r"\b(?:each|both|all)\s+(?:of the\s+)?repositor(?:y|ies)\b|\bcompare\b[^.!?]*\brepositories\b", re.I)
_DECLARATION = r"(?:async[ \t]+)?(?:def|class|function|interface|type)[ \t]+"
_FILE = re.compile(r"\b(?:[\w.-]+/)*[\w-]+\.(?:py|jsx?|tsx?|java|sql|go|rb|cs|md|json|ya?ml)\b", re.I)
_PYTHON_FUNCTION = re.compile(r"(?:async )?def (\w+)\(")
_FORWARD = re.compile(r"\s*return (?:await )?(?:\w+\.)+(\w+)\([^\n]*\)\s*")
_UPPERCASE_EXCLUDED = {"HTTP", "API", "GET", "POST", "PUT", "PATCH", "DELETE", "JSON", "SQL", "URL"}


@dataclass(frozen=True)
class Intent:
    terms: list[str]
    patterns: list[str]
    overview: bool
    paths: list[str]


@dataclass(frozen=True)
class SearchResult:
    matches: list[ProjectMatch]
    method: str


def intent_for(question, repository_count):
    terms = keywords(question)
    paths = list(dict.fromkeys(path.casefold() for path in _FILE.findall(question)))[:4]
    route = _METHOD.search(question)
    if route:
        method, path = route.groups()
        escaped_path = re.escape(path)
        # Match a method-specific decorator or route method, avoiding plural paths or other verbs.
        patterns = [rf"\.{method.lower()}\([ \t]*['\"]{escaped_path}['\"]"]
        return Intent(terms + [path], patterns, False, paths)
    overview = repository_count > 1 and bool(_OVERVIEW.search(question))
    if overview:
        return Intent(terms, [], True, paths)
    explicit = [
        word.casefold() for word in re.findall(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b", question)
    ]
    # Prefer explicitly named symbols over other operations mentioned as context.
    declarations = list(dict.fromkeys(explicit)) or terms
    patterns = [
        rf"(^|\n)[ \t]*(?:(?:export[ \t]+)?{_DECLARATION}|(?:export[ \t]+)?(?:const|let|var)[ \t]+)"
        rf"{re.escape(term)}[ \t]*[(=:{{\[]"
        for term in declarations
    ]
    patterns.extend(
        rf"(^|\n)[ \t]*{re.escape(word)}[ \t]*(?::[^=\n]+)?="
        for word in dict.fromkeys(re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", question))
        if word not in _UPPERCASE_EXCLUDED
    )
    return Intent(terms, patterns[:18], False, paths)


def _candidates(connection, project_id, snapshots, intent, top_k, minimum, embedding):
    if not snapshots:
        return []
    similarity = "NULL::double precision"
    if embedding is not None:
        schema = _vector_schema(connection)
        similarity = f"1 - (c.embedding OPERATOR({schema}.<=>) CAST(:embedding AS {schema}.vector(1024)))"
    rows = connection.execute(text(rf"""
        WITH candidates AS (
            SELECT c.id, a.id AS snapshot_id, r.id AS repository_id,
                c.file_path, c.start_line, c.end_line, c.content, {similarity} AS similarity,
                EXISTS (SELECT 1 FROM unnest(CAST(:patterns AS text[])) AS match(pattern)
                        WHERE c.content ~* pattern) AS anchor,
                (:overview AND c.file_path ~* '(^|/)readme(\.[^/]+)?$' AND c.start_line <= 12) AS overview,
                EXISTS (SELECT 1 FROM unnest(CAST(:paths AS text[])) AS requested(path)
                        WHERE lower(c.file_path) = path
                           OR right(lower(c.file_path), length(path) + 1) = '/' || path) AS file_match,
                coalesce((SELECT least(0.30, sum(CASE
                    WHEN strpos(replace(lower(c.file_path), '-', '_'), word) > 0 THEN 0.075
                    WHEN strpos(replace(lower(c.content), '-', '_'), word) > 0 THEN 0.051
                    WHEN length(word) >= 5 AND right(word, 1) = 's'
                         AND strpos(lower(c.content), left(word, -1)) > 0 THEN 0.031 ELSE 0 END))
                    FROM unnest(CAST(:words AS text[])) AS words(word)),0) AS lexical
            FROM afa.repositories r
            JOIN afa.analysis_jobs a ON a.repository_id = r.id
            JOIN afa.code_chunks c ON c.analysis_id = a.id
            WHERE r.project_id = :project AND r.connection_status = 'CONNECTED' AND r.disconnected_at IS NULL
              AND a.status = 'completed' AND a.reused_analysis_id IS NULL
              AND a.id = ANY(CAST(:snapshots AS uuid[]))
        ), scored AS (
            SELECT *, coalesce(similarity, 0) + lexical + CASE WHEN anchor THEN 0.55 ELSE 0 END
              + CASE WHEN file_match THEN 0.38 ELSE 0 END
              + CASE WHEN overview THEN greatest(0.15, 0.42 - 0.018 * (start_line - 1)) ELSE 0 END
              + CASE WHEN file_path ~* '\.(py|js|jsx|ts|tsx|java|sql|go|rb|cs)$' THEN 0.06 ELSE 0 END AS weight
            FROM candidates
            WHERE anchor OR overview OR file_match OR (similarity IS NULL AND lexical >= 0.05)
               OR similarity >= :minimum OR (similarity >= :minimum - 0.08 AND lexical >= 0.15)
        ), diversified AS (
            SELECT *,
              row_number() OVER (PARTITION BY repository_id ORDER BY weight DESC, id) AS repo_rank,
              row_number() OVER (PARTITION BY snapshot_id, file_path ORDER BY weight DESC, id) AS file_rank
            FROM scored
        )
        SELECT snapshot_id,file_path,start_line,end_line,content,similarity,anchor,overview,
            weight - least(0.13, :repo_penalty * (repo_rank - 1)) - least(0.12, 0.034 * (file_rank - 1)) AS score
        FROM diversified ORDER BY score DESC, id LIMIT :limit
    """), {
        "project": project_id, "snapshots": [item.id for item in snapshots],
        "patterns": intent.patterns, "words": intent.terms, "overview": intent.overview, "paths": intent.paths,
        "minimum": minimum, "repo_penalty": 0.028 if len(snapshots) > 1 else 0,
        "limit": top_k * 4, **({"embedding": _vector(embedding)} if embedding is not None else {}),
    })
    by_id = {item.id: item for item in snapshots}
    return [ProjectMatch(by_id[row.snapshot_id], row.file_path, row.start_line, row.end_line, row.content,
                         row.similarity, row.score, row.anchor, row.overview) for row in rows]


def _unique(matches, top_k):
    kept = []
    for item in matches:
        if any(old.snapshot.id == item.snapshot.id and (
            old.content == item.content or (old.path == item.path and
                2 * (min(item.end, old.end) - max(item.start, old.start) + 1)
                >= min(item.end - item.start + 1, old.end - old.start + 1))
        ) for old in kept):
            continue
        kept.append(item)
        if len(kept) == top_k:
            break
    return kept


def _anchor_window(seed, rows, patterns):
    """Assemble the first anchored declaration and its contiguous indexed body."""
    lines, conflicts = {}, set()
    for start, end, content in [(seed.start, seed.end, seed.content), *rows]:
        chunk = content.split("\n")
        if len(chunk) != end - start + 1:
            conflicts.update(range(start, end + 1))
            continue
        for number, line in enumerate(chunk, start):
            if lines.setdefault(number, line) != line:
                conflicts.add(number)
    for number in conflicts:
        lines.pop(number, None)
    positions = [
        number for number in range(seed.start, seed.end + 1)
        if number in lines and any(re.search(pattern, lines[number], re.I) for pattern in patterns)
    ]
    if not positions:
        return replace(seed, anchor=False)
    start = positions[0]
    first = lines[start]
    indentation = len(first) - len(first.lstrip(" \t"))
    decorator = first.lstrip().startswith("@")
    declaration = bool(re.match(_DECLARATION, first.lstrip()))
    end = start
    if declaration or decorator:
        for number in range(start + 1, start + 59):
            line = lines.get(number)
            if line is None:
                break
            indent = len(line) - len(line.lstrip(" \t"))
            if line.strip() and indent <= indentation and (re.match(_DECLARATION, line.lstrip()) or line.lstrip().startswith("@")):
                if not decorator:
                    break
                decorator = False
            end = number
    else:
        while end + 1 in lines and end < start + 9 and (
            lines[end].rstrip().endswith(("(", "[", "{", ",", "\\")) or lines[end + 1].startswith((" ", "\t"))
        ):
            end += 1
    while end > start and not lines[end].strip():
        end -= 1
    if declaration:
        while start - 1 in lines and re.match(r"[ \t]*@", lines[start - 1]):
            start -= 1
    return replace(seed, start=start, end=end, content="\n".join(lines[n] for n in range(start, end + 1)))


def _expand(connection, project_id, seeds, patterns):
    if not seeds:
        return []
    packed = [
        {"index": i, "snapshot_id": str(seed.snapshot.id), "path": seed.path,
         "first_line": max(1, seed.start - 34), "last_line": seed.end + 52}
        for i, seed in enumerate(seeds)
    ]
    rows = connection.execute(text("""
        SELECT seed.index,c.start_line,c.end_line,c.content
        FROM jsonb_to_recordset(CAST(:seeds AS jsonb))
             AS seed(index integer,snapshot_id uuid,path text,first_line integer,last_line integer)
        JOIN afa.analysis_jobs a ON a.id=seed.snapshot_id AND a.status='completed' AND a.reused_analysis_id IS NULL
        JOIN afa.repositories r ON r.id=a.repository_id AND r.project_id=:project
             AND r.disconnected_at IS NULL AND r.connection_status='CONNECTED'
        JOIN afa.code_chunks c ON c.analysis_id=a.id AND c.file_path=seed.path
             AND c.start_line<=seed.last_line AND c.end_line>=seed.first_line
        ORDER BY seed.index,c.start_line,c.end_line,c.id
    """), {"seeds": dumps(packed), "project": project_id})
    groups = [[] for _ in seeds]
    for index, start, end, content in rows:
        groups[index].append((start, end, content))
    return [_anchor_window(seed, nearby, patterns) for seed, nearby in zip(seeds, groups, strict=True)]


def _implementations(matches):
    implementations, delegates = set(), {}
    for index, match in enumerate(matches):
        lines = match.content.split("\n")
        first, _, body = "\n".join(line for line in lines if not line.lstrip().startswith("@")).partition("\n")
        function = _PYTHON_FUNCTION.match(first.strip())
        if not function or not body:
            continue
        name = function[1]
        key = (match.snapshot.id, name)
        target = _FORWARD.fullmatch(body)
        if target and target[1] == name:
            delegates[index] = key
        else:
            implementations.add(key)
    return [match for index, match in enumerate(matches) if delegates.get(index) not in implementations]


def search(connection, project_id, snapshots, intent, top_k, minimum, embedding=None):
    candidates = _candidates(connection, project_id, snapshots, intent, top_k, minimum, embedding)
    if intent.overview:
        by_repository = {}
        for item in candidates:
            if item.overview:
                by_repository.setdefault(item.snapshot.repository_id, item)
        if len(by_repository) == len(snapshots) and by_repository:
            return SearchResult(list(by_repository.values())[:top_k], "repository_overview")
    anchors = _unique([item for item in candidates if item.anchor], 3)
    if anchors:
        primary = _unique(_expand(connection, project_id, anchors, intent.patterns), 3)
        return SearchResult(primary if intent.paths else _implementations(primary), "exact_source")
    if embedding is None:
        return SearchResult(_unique(candidates, top_k), "needs_embedding")
    return SearchResult(_unique(candidates, top_k), "hybrid")
