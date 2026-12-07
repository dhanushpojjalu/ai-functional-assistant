from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from app.chat_models import ChatQuestion, ChatRepository, Citation, ConversationCreate, Scope, Title
from app.project_models import Input

Kind = Literal["impact", "conversation", "overview", "rules", "workflow"]
Format = Literal["docx", "pdf"]
NAMES = {"impact": "Enhancement Impact Report", "conversation": "AI Conversation Report",
         "overview": "Application Overview", "rules": "Business Rules", "workflow": "Functional Workflow"}


class DocumentCreate(Input):
    kind: Kind
    format: Format = "docx"
    title: Title
    impact_id: UUID | None = None
    conversation_id: UUID | None = None
    message_ids: Annotated[list[UUID], Field(min_length=1, max_length=60)] | None = None
    repository_ids: Scope | None = None
    focus: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None

    @field_validator("title", "focus")
    @classmethod
    def safe_text(cls, value):
        return ChatQuestion.safe_question(value) if value is not None else value

    @field_validator("repository_ids", "message_ids")
    @classmethod
    def unique(cls, value):
        return ConversationCreate.unique_repositories(value)

    @model_validator(mode="after")
    def valid_source(self):
        if ((self.kind == "impact") != bool(self.impact_id) or (self.kind == "conversation") != bool(self.conversation_id)
                or (self.message_ids and not self.conversation_id)
                or (self.kind in ("impact", "conversation") and (self.repository_ids or self.focus))):
            raise ValueError("Choose the appropriate document source.")
        return self


class Section(BaseModel):
    heading: str
    paragraphs: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    sources: list[Citation] = Field(default_factory=list)


class Content(BaseModel):
    version: Literal[1] = 1
    project: str
    prepared_by: str
    scope: str
    snapshots: list[ChatRepository]
    sections: list[Section]
    limitations: list[str]


class DocumentSummary(BaseModel):
    id: UUID
    project_id: UUID
    title: str
    kind: Kind
    format: Format
    created_at: datetime
    updated_at: datetime
    status: Literal["ready"]


class DocumentDetail(DocumentSummary):
    impact_id: UUID | None
    conversation_id: UUID | None
    repository_ids: list[UUID]
    snapshot_ids: list[UUID]
    content: Content
