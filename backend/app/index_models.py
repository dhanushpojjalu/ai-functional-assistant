from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class AnalysisJob(BaseModel):
    id: UUID
    repository_id: UUID
    repository_name: str
    branch: str
    commit_sha: str | None
    status: Literal["queued", "running", "completed", "failed"]
    stage: str
    progress: int
    files_discovered: int
    files_processed: int
    chunks_generated: int
    embeddings_generated: int
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    retry_of: UUID | None
    reused_analysis_id: UUID | None
    clone_bytes: int | None
    clone_ms: int | None
    extraction_ms: int | None
    embedding_ms: int | None


class AnalysisHistory(BaseModel):
    active: AnalysisJob | None
    latest_completed: AnalysisJob | None
    items: list[AnalysisJob]
    next_offset: int | None
