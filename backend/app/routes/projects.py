from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Response

from app.dependencies import AppSettings, CurrentProfile, Database
from app.project_models import (
    EligibleUserPage, EligibleUserSearch, Member, MemberCreate, MemberUpdate, ProjectCreate, ProjectUpdate, ProjectView,
    Repository, RepositoryCreate, RepositoryUpdate, WorkspaceView,
)
from app.services import projects, repositories, workspace
from app.services.repository_providers import ProviderClient

router = APIRouter()


def provider_client(settings: AppSettings):
    with httpx.Client(trust_env=False, follow_redirects=False) as http:
        yield ProviderClient(http, settings.repository_credentials_json.get_secret_value(), public_only=True)


Providers = Annotated[ProviderClient, Depends(provider_client)]


@router.get("/workspace", response_model=WorkspaceView, tags=["projects"])
def workspace_view(profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return workspace.get_workspace(connection, profile)


@router.get("/projects", response_model=list[ProjectView], tags=["projects"])
def list_projects(profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return projects.list_projects(connection, profile)


@router.post("/projects", response_model=ProjectView, status_code=201, tags=["projects"])
def create_project(data: ProjectCreate, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        return projects.create_project(connection, profile, data)


@router.get("/projects/{project_id}", response_model=ProjectView, tags=["projects"])
def get_project(project_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return projects.get_project(connection, profile, project_id)


@router.patch("/projects/{project_id}", response_model=ProjectView, tags=["projects"])
def update_project(project_id: UUID, data: ProjectUpdate, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        return projects.update_project(connection, profile, project_id, data)


@router.post(
    "/projects/{project_id}/eligible-users/search", response_model=EligibleUserPage, tags=["members"],
    response_model_exclude_none=True,
)
def eligible_users(project_id: UUID, search: EligibleUserSearch, profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return projects.search_eligible_users(connection, profile, project_id, search)


@router.get("/projects/{project_id}/members", response_model=list[Member], tags=["members"])
def members(project_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return projects.list_members(connection, profile, project_id)


@router.post("/projects/{project_id}/members", response_model=Member, status_code=201, tags=["members"])
def add_member(project_id: UUID, data: MemberCreate, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        return projects.add_member(connection, profile, project_id, data)


@router.patch("/projects/{project_id}/members/{user_id}", response_model=Member, tags=["members"])
def update_member(project_id: UUID, user_id: UUID, data: MemberUpdate, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        return projects.update_member(connection, profile, project_id, user_id, data.role)


@router.delete("/projects/{project_id}/members/{user_id}", status_code=204, tags=["members"])
def delete_member(project_id: UUID, user_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        projects.remove_member(connection, profile, project_id, user_id)
    return Response(status_code=204)


@router.get("/projects/{project_id}/repositories", response_model=list[Repository], tags=["repositories"])
def list_repositories(project_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return repositories.list_repositories(connection, profile, project_id)


@router.post("/projects/{project_id}/repositories", response_model=Repository, status_code=201, tags=["repositories"])
def register(project_id: UUID, data: RepositoryCreate, profile: CurrentProfile, engine: Database, provider: Providers):
    return repositories.register(engine, profile, project_id, data, provider)


@router.get("/repositories/{repository_id}", response_model=Repository, tags=["repositories"])
def get_repository(repository_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return repositories.get_repository(connection, profile, repository_id)


@router.patch("/repositories/{repository_id}", response_model=Repository, tags=["repositories"])
def update_repository(repository_id: UUID, data: RepositoryUpdate, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        return repositories.update(connection, profile, repository_id, data)


@router.post("/repositories/{repository_id}/validate", response_model=Repository, tags=["repositories"])
def validate_repository(repository_id: UUID, profile: CurrentProfile, engine: Database, provider: Providers):
    return repositories.revalidate(engine, profile, repository_id, provider)


@router.delete("/repositories/{repository_id}", status_code=204, tags=["repositories"])
def disconnect(repository_id: UUID, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        repositories.disconnect(connection, profile, repository_id)
    return Response(status_code=204)
