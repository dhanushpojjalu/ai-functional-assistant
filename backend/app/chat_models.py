from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.project_models import Input
from app.services.source import SECRET_CONTENT

Scope = Annotated[list[UUID], Field(min_length=1, max_length=20)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=700)]


class ConversationCreate(Input):
    title: Title = "New conversation"
    repository_ids: Scope | None = None

    @field_validator("repository_ids")
    @classmethod
    def unique_repositories(cls, value):
        if value and len(set(value)) != len(value):
            raise ValueError("Choose each repository once.")
        return value

    @field_validator("title")
    @classmethod
    def safe_title(cls, value):
        if "\x00" in value or SECRET_CONTENT.search(value):
            raise ValueError("Enter a title without credentials.")
        return value


class ConversationRename(Input):
    title: Title

    @field_validator("title")
    @classmethod
    def safe_title(cls, value):
        return ConversationCreate.safe_title(value)


class ChatQuestion(Input):
    question: Question
    conversation_id: UUID | None = None
    repository_ids: Scope | None = None
    request_id: UUID = Field(default_factory=uuid4)

    @field_validator("question")
    @classmethod
    def safe_question(cls, value):
        if any(ord(char) < 32 and char not in "\n\r\t" for char in value) or SECRET_CONTENT.search(value):
            raise ValueError("Enter a functional question without credentials.")
        return value

    @field_validator("repository_ids")
    @classmethod
    def unique_repositories(cls, value):
        return ConversationCreate.unique_repositories(value)


class Conversation(BaseModel):
    id: UUID
    project_id: UUID
    title: str
    repository_ids: list[UUID] | None
    created_at: datetime
    updated_at: datetime


class ChatRepository(BaseModel):
    repository_id: UUID
    repository: str
    provider: Literal["GITHUB", "GITLAB"]
    branch: str
    commit_sha: str
    snapshot_id: UUID


class Citation(ChatRepository):
    repository_url: str
    file: str
    start_line: int
    end_line: int
    evidence_id: int
    url: str
    excerpt: str


class Message(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    status: Literal["question", "answered", "insufficient", "no_analysis", "unavailable"]
    sources: list[Citation]
    snapshot_ids: list[UUID]
    timings: dict[str, float | int | None]
    created_at: datetime


class ChatAnswer(BaseModel):
    conversation_id: UUID
    message_id: UUID
    answer: str
    status: Literal["answered", "insufficient", "no_analysis", "unavailable"]
    sources: list[Citation]
    snapshot_ids: list[UUID]
    timings: dict[str, float | int | None]
