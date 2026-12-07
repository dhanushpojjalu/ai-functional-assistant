from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from app.chat_models import ChatQuestion, Citation, ConversationCreate

SECTIONS = ("Requirement summary", "Existing functionality", "Potentially impacted modules",
            "Potentially impacted files", "API impact", "Database and data models", "Business rules",
            "Dependencies and integrations", "Implementation considerations", "Regression risks",
            "Recommended tests", "Assumptions and limitations")


class ImpactRequest(ConversationCreate):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    requirement: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=1600)]
    request_id: UUID = Field(default_factory=uuid4)

    @field_validator("title", mode="wrap")
    @classmethod
    def optional_title(cls, value, handler):
        return None if value is None else handler(value)

    @field_validator("requirement")
    @classmethod
    def safe_requirement(cls, value):
        return ChatQuestion.safe_question(value)


class Finding(BaseModel):
    kind: Literal["confirmed", "potential", "proposed", "unknown"]
    text: str
    refs: list[int] = Field(default_factory=list)
    priority: Literal["HIGH", "MEDIUM", "LOW"] | None = None
    reason: str | None = None


class ImpactResult(BaseModel):
    version: Literal[1] = 1
    sections: dict[str, list[Finding]]
    sources: list[Citation]
    human_review_required: Literal[True] = True

    @model_validator(mode="after")
    def check_evidence(self):
        ids = {s.evidence_id for s in self.sources}
        if set(self.sections) != set(SECTIONS) or len(ids) != len(self.sources):
            raise ValueError("Invalid report structure.")
        for findings in self.sections.values():
            if not findings:
                raise ValueError("Missing report section.")
            for item in findings:
                if (set(item.refs) - ids or (item.kind in {"confirmed", "potential"} and not item.refs)
                        or bool(item.priority) != bool(item.reason)):
                    raise ValueError("Unverified finding.")
        return self


class ReportSummary(BaseModel):
    id: UUID
    project_id: UUID
    title: str
    status: Literal["review_required", "insufficient"]
    created_at: datetime
    updated_at: datetime


class ImpactReport(ReportSummary):
    requirement: str
    repository_ids: list[UUID] | None
    snapshot_ids: list[UUID]
    result: ImpactResult
    timings: dict[str, float]
