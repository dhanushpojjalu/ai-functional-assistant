from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.dependencies import AppSettings, CurrentProfile, Database
from app.index_models import AnalysisHistory, AnalysisJob
from app.services import index_jobs

router = APIRouter(tags=["analysis"])
PageSize = Annotated[int, Query(ge=1, le=50)]
Offset = Annotated[int, Query(ge=0)]


@router.post("/repositories/{repository_id}/analyze", response_model=AnalysisJob, status_code=202)
def analyze(repository_id: UUID, profile: CurrentProfile, engine: Database, settings: AppSettings):
    with engine.begin() as connection:
        return index_jobs.enqueue(connection, profile, repository_id, settings.ollama_embed_model)


@router.get("/repositories/{repository_id}/analyses", response_model=AnalysisHistory)
def repository_analyses(repository_id: UUID, profile: CurrentProfile, engine: Database, limit: PageSize = 20, offset: Offset = 0):
    with engine.connect() as connection:
        return index_jobs.history(connection, profile, repository_id=repository_id, limit=limit, offset=offset)


@router.get("/projects/{project_id}/analyses", response_model=AnalysisHistory)
def project_analyses(project_id: UUID, profile: CurrentProfile, engine: Database, limit: PageSize = 20, offset: Offset = 0):
    with engine.connect() as connection:
        return index_jobs.history(connection, profile, project_id=project_id, limit=limit, offset=offset)


@router.get("/jobs/{job_id}", response_model=AnalysisJob)
def job(job_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return index_jobs.get_job(connection, profile, job_id)


@router.post("/jobs/{job_id}/retry", response_model=AnalysisJob, status_code=202)
def retry(job_id: UUID, profile: CurrentProfile, engine: Database, settings: AppSettings):
    with engine.begin() as connection:
        return index_jobs.retry(connection, profile, job_id, settings.ollama_embed_model)
