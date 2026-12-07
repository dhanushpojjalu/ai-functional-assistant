from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.access_models import AdminProfile, BrowserAuthConfig, Permission, Profile, RoleUpdate, Status
from app.dependencies import AuthClient, CurrentProfile, Database, require_permission
from app.project_models import AdminUserSearch
from app.profile_models import OwnProfile, ProfileUpdate
from app.services import access, profile as personal_profile
from app.services.access_tokens import is_browser_key

router = APIRouter()
Admin = Annotated[Profile, Depends(require_permission(Permission.USER_ADMIN))]


@router.get("/auth/config", response_model=BrowserAuthConfig, tags=["authentication"])
def browser_auth_config(client: AuthClient):
    if not is_browser_key(client.api_key):
        raise HTTPException(503, "A browser-safe Supabase publishable key is required.")
    return BrowserAuthConfig(url=client.base_url.removesuffix("/auth/v1"), publishable_key=client.api_key)


@router.get("/users/me", response_model=Profile, tags=["users"])
def me(profile: CurrentProfile):
    return profile


@router.get("/profile/me", response_model=OwnProfile, tags=["users"])
def profile_details(profile: CurrentProfile, engine: Database):
    with engine.connect() as connection:
        return personal_profile.details(connection, profile)


@router.patch("/profile/me", response_model=OwnProfile, tags=["users"])
def update_profile(update: ProfileUpdate, profile: CurrentProfile, engine: Database):
    with engine.begin() as connection:
        return personal_profile.details(connection, profile, update)


@router.get("/admin/users", response_model=list[AdminProfile], tags=["administration"])
def users(_admin: Admin, engine: Database, offset: Annotated[int, Query(ge=0)] = 0,
          limit: Annotated[int, Query(ge=1, le=100)] = 50):
    with engine.connect() as connection:
        return access.list_users(connection, offset=offset, limit=limit)


@router.post("/admin/users/search", response_model=list[AdminProfile], tags=["administration"])
def search_users(search: AdminUserSearch, _admin: Admin, engine: Database):
    with engine.connect() as connection:
        return access.list_users(
            connection, query=search.query, status=search.status, offset=search.offset, limit=search.limit,
        )


@router.patch("/admin/users/{user_id}/approve", response_model=Profile, tags=["administration"])
def approve(user_id: UUID, admin: Admin, engine: Database):
    with engine.begin() as connection:
        return access.change_user(connection, admin.id, user_id, status=Status.APPROVED)


@router.patch("/admin/users/{user_id}/reject", response_model=Profile, tags=["administration"])
def reject(user_id: UUID, admin: Admin, engine: Database):
    with engine.begin() as connection:
        return access.change_user(connection, admin.id, user_id, status=Status.REJECTED)


@router.patch("/admin/users/{user_id}/role", response_model=Profile, tags=["administration"])
def set_role(user_id: UUID, update: RoleUpdate, admin: Admin, engine: Database):
    with engine.begin() as connection:
        return access.change_user(connection, admin.id, user_id, role=update.role)

