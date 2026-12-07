from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class Role(StrEnum):
    ADMIN = "ADMIN"
    PM = "PM"
    BA = "BA"
    VIEWER = "VIEWER"


class Status(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Permission(StrEnum):
    USER_ADMIN = "user_admin"
    PROJECT_READ = "project_read"
    PROJECT_MANAGE = "project_manage"
    MEMBERS_MANAGE = "members_manage"
    REPOSITORIES_MANAGE = "repositories_manage"
    AI_ASK = "ai_ask"
    IMPACT_RUN = "impact_run"
    DOCUMENT_EXPORT = "document_export"


ROLE_PERMISSIONS = {
    Role.ADMIN: frozenset(Permission),
    Role.PM: frozenset({
        Permission.PROJECT_READ, Permission.PROJECT_MANAGE,
        Permission.MEMBERS_MANAGE, Permission.REPOSITORIES_MANAGE,
        Permission.AI_ASK, Permission.IMPACT_RUN, Permission.DOCUMENT_EXPORT,
    }),
    Role.BA: frozenset({
        Permission.PROJECT_READ, Permission.AI_ASK, Permission.IMPACT_RUN, Permission.DOCUMENT_EXPORT,
    }),
    Role.VIEWER: frozenset({Permission.PROJECT_READ, Permission.AI_ASK}),
}


class Profile(BaseModel):
    id: UUID
    name: str
    email: str
    role: Role
    status: Status
    created_at: datetime
    updated_at: datetime


class AdminProfile(Profile):
    email_verified: bool


class Project(BaseModel):
    id: UUID
    name: str
    description: str
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role


class BrowserAuthConfig(BaseModel):
    url: str
    publishable_key: str
