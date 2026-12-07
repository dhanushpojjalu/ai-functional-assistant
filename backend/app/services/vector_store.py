from dataclasses import dataclass
from json import dumps
import re
from uuid import UUID, uuid4

from sqlalchemy import text

from app.access_models import Permission
from app.services import access, repositories

VECTOR_DIMENSIONS = 1024


@dataclass(frozen=True)
class Scope:
    repository: str
    version: str
    embedding_model: str


@dataclass(frozen=True)
class Match:
    repository: str
    version: str
    commit_sha: str | None
    path: str
    start: int
    end: int
    content: str
    similarity: float


@dataclass(frozen=True)
class Snapshot:
    id: UUID
    repository_id: UUID
    repository: str
    provider: str
    url: str
    branch: str
    commit_sha: str


@dataclass(frozen=True)
class ProjectMatch:
    snapshot: Snapshot
    path: str
    start: int
    end: int
    content: str
    similarity: float | None
    score: float = 0.0
    anchor: bool = False
    overview: bool = False


_VALID_SNAPSHOT = """
    r.disconnected_at IS NULL AND r.connection_status = 'CONNECTED' AND r.visibility = 'PUBLIC'
    AND a.status = 'completed' AND a.reused_analysis_id IS NULL AND a.branch IS NOT NULL
    AND a.index_key IS NOT NULL AND a.commit_sha ~ '^(?:[0-9a-f]{40}|[0-9a-f]{64})$'
    AND a.chunks_generated > 0 AND a.embeddings_generated = a.chunks_generated
    AND a.chunks_generated = (SELECT count(*) FROM afa.code_chunks cc WHERE cc.analysis_id = a.id)
"""


def project_snapshots(connection, project_id, *, model=None, repository_ids=None, snapshot_ids=None):
    scope = " AND a.embedding_model = :model AND a.branch = r.branch" if model else ""
    if repository_ids is not None:
        scope += " AND r.id = ANY(CAST(:repositories AS uuid[]))"
    if snapshot_ids is not None:
        scope += " AND a.id = ANY(CAST(:snapshots AS uuid[]))"
    distinct = "DISTINCT ON (r.id)" if snapshot_ids is None else ""
    rows = connection.execute(text(f"""
        SELECT {distinct} a.id, r.id AS repository_id, r.name AS repository, r.provider, r.url, a.branch, a.commit_sha
        FROM afa.repositories r JOIN afa.analysis_jobs a ON a.repository_id = r.id
        WHERE r.project_id = :project AND {_VALID_SNAPSHOT} {scope}
        ORDER BY r.id, a.finished_at DESC NULLS LAST, a.id DESC
    """), {"project": project_id, "model": model, "repositories": repository_ids, "snapshots": snapshot_ids})
    return [Snapshot(*row) for row in rows]


_QUESTION_WORDS = set("""about application based begin business could code complete details does explain file find flow
from give happens have implementation in its look mentioned module only options please repository repositories scope
show source state system tell that their these this those using under want were what when where which who will with
without would your workflow between overview rules question project endpoint when how""".split())


def keywords(question):
    words = re.findall(r"[a-z][a-z0-9]*(?:[_-][a-z0-9]+)*", question.lower())
    terms = [word.replace("-", "_") for word in words if len(word) >= 3 and word not in _QUESTION_WORDS]
    return list(dict.fromkeys(terms))[:12]


def _vector(values):
    if (
        len(values) != VECTOR_DIMENSIONS
        or not all(type(value) in (int, float) and -3.4e38 < value < 3.4e38 for value in values)
        or not any(values)
    ):
        raise ValueError("A nonzero, finite 1024-dimensional embedding is required.")
    return dumps(values, separators=(",", ":"))


def _vector_schema(connection):
    schema = connection.execute(text("""
        SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
        WHERE e.extname = 'vector'
    """)).scalar_one()
    return connection.dialect.identifier_preparer.quote_identifier(schema)


def _params(scope):
    return {"repository": scope.repository, "version": scope.version, "model": scope.embedding_model}


_SCOPE = """
    r.identity = :repository AND a.version = :version
    AND a.embedding_model = :model AND a.status = 'completed'
"""


def indexed(connection, scope):
    return connection.execute(text("""
        SELECT count(c.id)
        FROM afa.repositories r
        JOIN afa.analysis_jobs a ON a.repository_id = r.id
        LEFT JOIN afa.code_chunks c ON c.analysis_id = a.id
        WHERE """ + _SCOPE + " GROUP BY a.id"
    ), _params(scope)).scalar_one_or_none()


def store_analysis(connection, scope, name, commit, chunks, vectors):
    if not chunks or len(chunks) != len(vectors):
        raise ValueError("Indexing requires an embedding for every chunk.")
    connection.execute(text("""
        INSERT INTO afa.repositories (id, identity, name) VALUES (:id, :repository, :name)
        ON CONFLICT (identity) DO NOTHING
    """), {"id": uuid4(), "repository": scope.repository, "name": name})
    analysis_id = connection.execute(text("""
        INSERT INTO afa.analysis_jobs (id, repository_id, version, commit_sha, embedding_model, status)
        SELECT :id, r.id, :version, :commit, :model, 'completed'
        FROM afa.repositories r WHERE r.identity = :repository
        ON CONFLICT (repository_id, version) DO NOTHING
        RETURNING id
    """), {**_params(scope), "id": uuid4(), "commit": commit}).scalar_one_or_none()
    if analysis_id is None:
        return False
    write_chunks(connection, analysis_id, chunks, vectors)
    return True


def write_chunks(connection, analysis_id, chunks, vectors):
    if not chunks or len(chunks) != len(vectors):
        raise ValueError("Indexing requires an embedding for every chunk.")
    schema = _vector_schema(connection)
    connection.execute(text(f"""
        INSERT INTO afa.code_chunks (id, analysis_id, file_path, start_line, end_line, content, embedding)
        VALUES (:id, :analysis, :path, :start, :end, :content, CAST(:embedding AS {schema}.vector(1024)))
    """), [
        {
            "id": uuid4(), "analysis": analysis_id, "path": chunk.path,
            "start": chunk.start, "end": chunk.end, "content": chunk.content,
            "embedding": _vector(vector),
        }
        for chunk, vector in zip(chunks, vectors, strict=True)
    ])


def retrieve(connection, scope, embedding, top_k):
    return _retrieve(connection, _SCOPE, _params(scope), embedding, top_k)


def retrieve_project(connection, profile, project_id, repository_id, embedding, top_k, analysis_id=None):
    repository = repositories.get_repository(connection, profile, repository_id, Permission.AI_ASK)
    if repository.project_id != project_id:
        raise access.ResourceNotFound("Repository not found.")
    params = {"project": project_id, "repository_id": repository_id, "analysis_id": analysis_id}
    return _retrieve(connection, """
        r.project_id = :project AND r.id = :repository_id AND r.disconnected_at IS NULL
        AND a.branch IS NOT NULL AND a.status = 'completed' AND a.reused_analysis_id IS NULL
        AND a.id = (
            SELECT COALESCE(x.reused_analysis_id, x.id) FROM afa.analysis_jobs x
            WHERE x.repository_id = r.id AND x.branch IS NOT NULL AND x.status = 'completed'
              AND (CAST(:analysis_id AS uuid) IS NULL OR x.id = :analysis_id)
            ORDER BY x.finished_at DESC, x.id DESC LIMIT 1
        )
    """, params, embedding, top_k)


def _retrieve(connection, scope_sql, params, embedding, top_k):
    schema = _vector_schema(connection)
    result = connection.execute(text(f"""
        SELECT r.name, a.version, a.commit_sha, c.file_path, c.start_line, c.end_line, c.content,
            1 - (c.embedding OPERATOR({schema}.<=>) CAST(:embedding AS {schema}.vector(1024))) AS similarity
        FROM afa.repositories r
        JOIN afa.analysis_jobs a ON a.repository_id = r.id
        JOIN afa.code_chunks c ON c.analysis_id = a.id
        WHERE """ + scope_sql + """
        ORDER BY similarity DESC, c.file_path, c.start_line, c.id LIMIT :top_k
    """), {**params, "embedding": _vector(embedding), "top_k": top_k})
    return [Match(*row) for row in result]
