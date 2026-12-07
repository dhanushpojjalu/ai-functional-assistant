from os import environ
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.config import Settings
from app.database import create_database_engine
from app.services.source import Chunk
from app.services.vector_store import Scope, indexed, retrieve, store_analysis


@pytest.mark.skipif(environ.get("RUN_VECTOR_INTEGRATION") != "1", reason="Requires migrated PostgreSQL.")
def test_pgvector_storage_retrieval_scope_and_repeated_indexing():
    engine = create_database_engine(Settings())
    try:
        with engine.connect() as connection:
            with connection.begin() as transaction:
                # All test rows are isolated by a fresh repository identity and rolled back.
                repository_a, repository_b = str(uuid4()), str(uuid4())
                original = Scope(repository_a, "v1", "bge-m3")
                next_version = Scope(repository_a, "v2", "bge-m3")
                other_repo = Scope(repository_b, "v1", "bge-m3")
                in_progress = Scope(repository_a, "v3", "bge-m3")
                query = [1.0, 0.0] + [0.0] * 1022
                orthogonal = [0.0, 1.0] + [0.0] * 1022
                primary = Chunk("orders.js", 2, 2, "Customer required")
                secondary = Chunk("orders.js", 3, 3, "Payment required")
                assert store_analysis(connection, original, "orders", "a" * 40, [primary, secondary], [query, orthogonal])
                assert not store_analysis(connection, original, "orders", "a" * 40, [primary], [query])
                assert indexed(connection, original) == 2
                for scope in (next_version, other_repo, in_progress):
                    assert store_analysis(connection, scope, "other", None, [primary], [query])
                connection.execute(text("""
                    UPDATE afa.analysis_jobs SET status = 'running'
                    WHERE repository_id = (SELECT id FROM afa.repositories WHERE identity = :repo)
                    AND version = :version
                """), {"repo": repository_a, "version": in_progress.version})
                matches = retrieve(connection, original, query, 10)
                assert len(matches) == 2
                assert matches[0].repository == "orders"
                assert matches[0].commit_sha == "a" * 40
                assert matches[0].similarity == pytest.approx(1)
                assert matches[1].similarity == pytest.approx(0)
                assert (matches[0].path, matches[0].start, matches[0].end) == ("orders.js", 2, 2)
                assert len(retrieve(connection, next_version, query, 10)) == 1
                assert len(retrieve(connection, other_repo, query, 10)) == 1
                assert not retrieve(connection, in_progress, query, 10)
                assert not retrieve(connection, Scope(repository_a, "v1", "different-model"), query, 10)
                transaction.rollback()
    finally:
        engine.dispose()
