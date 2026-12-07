from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.access_models import Permission, Project, Role, Status

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*$")]
MemberRole = Literal[Role.PM, Role.BA, Role.VIEWER]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ProjectCreate(Input):
    name: Name
    description: Description = ""


class ProjectUpdate(Input):
    name: Name | None = None
    description: Description | None = None

    @model_validator(mode="after")
    def check_fields(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Provide a name or description.")
        return self


class ProjectView(Project):
    membership_role: Role | None = None
    permissions: list[Permission]
    connected_repositories: int
    repository_count: int


class MemberUpdate(Input):
    role: MemberRole


class MemberCreate(MemberUpdate):
    user_id: UUID


class Member(BaseModel):
    user_id: UUID
    name: str
    role: Role
    active: bool
    created_at: datetime


class Provider(StrEnum):
    GITHUB = "GITHUB"
    GITLAB = "GITLAB"


class RepositoryCreate(Input):
    provider: Provider
    url: str = Field(min_length=1, max_length=600)
    branch: str = Field(min_length=1, max_length=255)


class RepositoryUpdate(Input):
    provider: Provider | None = None
    url: str | None = Field(default=None, min_length=1, max_length=600)
    branch: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def check_fields(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Provide a provider, URL, or branch.")
        return self


class Repository(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    provider: Provider
    url: str
    branch: str
    default_branch: str | None
    visibility: Literal["PUBLIC", "PRIVATE", "INTERNAL"] | None
    connection_status: Literal["NOT_VALIDATED", "CONNECTED", "VALIDATION_FAILED"]
    validation_error: str | None
    last_validated_at: datetime | None
    created_at: datetime
    updated_at: datetime


class EligibleUserSearch(Input):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]
    limit: int = Field(default=12, ge=1, le=30)
    offset: int = Field(default=0, ge=0)


class EligibleUser(BaseModel):
    id: UUID
    name: str
    role: Role
    email: str | None = None


class EligibleUserPage(BaseModel):
    items: list[EligibleUser]
    next_offset: int | None = None


class AdminUserSearch(Input):
    query: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    status: Status | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=51, ge=1, le=100)


class WorkspaceRepository(Repository):
    project_name: str


class WorkspaceView(BaseModel):
    projects: list[ProjectView]
    repositories: list[WorkspaceRepository]
    connected_repositories: int
    analysis_jobs: int
    active_analysis_jobs: int
    failed_analysis_jobs: int
    analyzed_repositories: int
