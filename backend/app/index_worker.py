"""Process one durable repository indexing job at a time."""

import hashlib
import json
import signal
import sys
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, time

import httpx
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.database import create_database_engine
from app.services import index_jobs
from app.services.git_sources import GitSources
from app.services.inference import InferenceBusy, InferenceCancelled, coordination_engine, inference_slot
from app.services.index_jobs import IndexingError
from app.services.ollama import OllamaClient, OllamaError
from app.services.source import chunk_sources
from app.services.vector_store import VECTOR_DIMENSIONS, write_chunks

HEARTBEAT = Path("/tmp/afa-index-worker") if sys.platform != "win32" else None
EXTRACTION_VERSION = 1


def _index_key(settings, commit, branch):
    definition = [
        EXTRACTION_VERSION, commit, branch, settings.ollama_embed_model,
        settings.ollama_embed_dimensions, settings.ollama_num_ctx,
        settings.index_source_bytes, settings.index_file_bytes, settings.index_max_files,
        settings.index_max_chunks, settings.index_chunk_lines, settings.index_chunk_overlap, settings.index_chunk_bytes,
    ]
    return hashlib.sha256(json.dumps(definition).encode()).hexdigest()


def _check(deadline, stopped):
    if stopped():
        raise IndexingError("The indexing worker stopped. Retry the job.")
    if monotonic() >= deadline:
        raise IndexingError("The analysis exceeded the configured processing time limit.")


def _embed(ollama, inputs, deadline, stopped):
    settings = ollama.settings
    for attempt in range(2):
        _check(deadline, stopped)
        timeout = min(settings.ollama_timeout_seconds, deadline - monotonic(), settings.index_lease_seconds / 2 - 5)
        try:
            return ollama.embed(inputs, timeout_seconds=max(0.1, timeout))
        except OllamaError as error:
            if attempt == 0 and str(error) in {"Ollama request timed out.", "Could not connect to Ollama."}:
                continue
            raise IndexingError("Ollama could not generate valid 1024-dimensional embeddings. Check the local model and retry.") from None


def process_job(engine, settings, ollama, job, stopped, heartbeat=lambda: None, inference_engine=None):
    job_id = job["id"]
    lease = settings.index_lease_seconds
    deadline = monotonic() + settings.index_job_timeout_seconds
    if job["embedding_model"] != settings.ollama_embed_model:
        raise IndexingError("The worker embedding model changed. Retry this job.")
    with engine.connect() as connection:
        repository = index_jobs.current_repository(connection, job)
    with TemporaryDirectory(prefix="afa-index-", dir=settings.index_work_dir) as directory:
        git = GitSources(directory, settings, stopped)
        start = monotonic()
        commit, size = git.clone(repository, min(deadline, start + settings.index_clone_timeout_seconds))
        clone_ms = round((monotonic() - start) * 1000)
        key = _index_key(settings, commit, repository.branch)
        _check(deadline, stopped)
        with engine.begin() as connection:
            index_jobs.renew(connection, job_id, lease, "extracting", 20,
                             commit_sha=commit, index_key=key, clone_bytes=size, clone_ms=clone_ms)
        with engine.begin() as connection:
            reused = index_jobs.compatible_snapshot(connection, job, key)
            if reused is not None:
                index_jobs.complete(connection, job, reused)
                return

        heartbeat()
        start = monotonic()
        extract_deadline = min(deadline, start + settings.index_extract_timeout_seconds)
        extracted = git.extract(commit, extract_deadline)
        stream = chunk_sources(
            extracted.files, lines_per_chunk=settings.index_chunk_lines, overlap=settings.index_chunk_overlap,
            byte_limit=min(settings.index_chunk_bytes, settings.ollama_num_ctx - 128), syntax=True,
        )
        chunks = []
        for chunk in islice(stream, settings.index_max_chunks + 1):
            _check(extract_deadline, stopped)
            chunks.append(chunk)
        if len(chunks) > settings.index_max_chunks:
            raise IndexingError("Repository exceeds the configured source chunk limit.")
        if not chunks:
            raise IndexingError("No eligible source chunks were found on this branch.")
        extraction_ms = round((monotonic() - start) * 1000)

    with engine.begin() as connection:
        index_jobs.renew(connection, job_id, lease, "embedding", 40, files_discovered=extracted.discovered,
                         files_processed=len(extracted.files), chunks_generated=len(chunks), extraction_ms=extraction_ms)
    del extracted
    batch_size = settings.rag_embedding_batch
    embedding_time = 0
    for offset in range(0, len(chunks), batch_size):
        heartbeat()
        batch = chunks[offset:offset + batch_size]
        started = monotonic()
        inputs = [chunk.content for chunk in batch]
        if inference_engine is None:
            vectors = _embed(ollama, inputs, deadline, stopped)
        else:
            while True:
                _check(deadline, stopped)
                try:
                    with inference_slot(inference_engine, min(settings.inference_wait_seconds,
                                                              deadline - monotonic()), stopped):
                        vectors = _embed(ollama, inputs, deadline, stopped)
                    break
                except InferenceCancelled:
                    _check(deadline, stopped)
                except InferenceBusy:
                    heartbeat()
                    with engine.begin() as connection:
                        index_jobs.renew(connection, job_id, lease, "embedding", 40 + 55 * offset // len(chunks))
        embedding_time += monotonic() - started
        _check(deadline, stopped)
        completed = offset + len(batch)
        with engine.begin() as connection:
            index_jobs.renew(connection, job_id, lease, "embedding", 40 + 55 * completed // len(chunks),
                             embeddings_generated=completed, embedding_ms=round(embedding_time * 1000))
            write_chunks(connection, job_id, batch, vectors)
    _check(deadline, stopped)
    with engine.begin() as connection:
        index_jobs.complete(connection, job)


def run_once(engine, settings, ollama, stopped, heartbeat, inference_engine=None):
    with engine.begin() as connection:
        job = index_jobs.claim(connection, settings.index_lease_seconds)
    heartbeat()
    if job is None:
        return False
    try:
        process_job(engine, settings, ollama, job, stopped, heartbeat, inference_engine)
    except Exception as error:
        message = str(error) if isinstance(error, IndexingError) else "Indexing could not complete. Check the worker and retry."
        print(f"Indexing job {job['id']} failed ({type(error).__name__}).", flush=True)
        with engine.begin() as connection:
            index_jobs.fail(connection, job["id"], message)
    return True


def main():
    settings = Settings()
    if "--healthcheck" in sys.argv:
        return int(not HEARTBEAT or not HEARTBEAT.is_file() or time() - HEARTBEAT.stat().st_mtime > settings.index_lease_seconds)
    if (settings.ollama_embed_dimensions != VECTOR_DIMENSIONS
            or settings.index_chunk_overlap >= settings.index_chunk_lines or settings.ollama_num_ctx < 256):
        print("Invalid indexing model dimensions, chunk overlap, or context size.", flush=True)
        return 1
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    engine = create_database_engine(settings)
    inference_engine = coordination_engine(settings)

    def heartbeat():
        if HEARTBEAT is not None:
            HEARTBEAT.touch()

    try:
        with httpx.Client(trust_env=False, follow_redirects=False) as http:
            ollama = OllamaClient(settings, http)
            while not stop.is_set():
                try:
                    if run_once(engine, settings, ollama, stop.is_set, heartbeat, inference_engine):
                        continue
                except SQLAlchemyError:
                    print("Indexing database unavailable. The worker will retry.", flush=True)
                stop.wait(settings.index_poll_seconds)
    finally:
        engine.dispose()
        inference_engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
