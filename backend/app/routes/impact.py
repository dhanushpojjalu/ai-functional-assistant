from uuid import UUID

import httpx
from fastapi import APIRouter, Response

from app.chat_models import ConversationRename
from app.dependencies import AppSettings, CurrentProfile, Database
from app.impact_models import ImpactReport, ImpactRequest, ReportSummary
from app.routes.chat import Limit, Offset, SharedEngine, _chat_error
from app.services import impact_reports
from app.services.chat import ChatTimeout
from app.services.inference import InferenceBusy
from app.services.ollama import OllamaClient, OllamaError

router = APIRouter(tags=["impact"])


@router.post("/projects/{project_id}/impact", response_model=ImpactReport)
def generate(project_id: UUID, data: ImpactRequest, profile: CurrentProfile, engine: Database,
             shared: SharedEngine, settings: AppSettings):
    try:
        with httpx.Client(trust_env=False) as http:
            return impact_reports.generate(engine, shared, settings, OllamaClient(settings, http), profile, project_id, data)
    except (InferenceBusy, ChatTimeout, OllamaError) as error:
        raise _chat_error(error) from None


@router.get("/projects/{project_id}/impact-reports", response_model=list[ReportSummary])
def history(project_id: UUID, profile: CurrentProfile, engine: Database, limit: Limit = 30, offset: Offset = 0):
    with engine.connect() as c:
        return impact_reports.history(c, profile, project_id, limit, offset)


@router.get("/impact-reports/{report_id}", response_model=ImpactReport)
def read(report_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.connect() as c:
        return impact_reports._load(c, profile, report_id)


@router.patch("/impact-reports/{report_id}", response_model=ImpactReport)
def rename(report_id: UUID, data: ConversationRename, profile: CurrentProfile, engine: Database):
    with engine.begin() as c:
        return impact_reports.change(c, profile, report_id, data.title)


@router.delete("/impact-reports/{report_id}", status_code=204)
def delete(report_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.begin() as c:
        impact_reports.change(c, profile, report_id)
    return Response(status_code=204)
