from functools import cache
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.engine import Engine

from app.access_models import Permission, Profile
from app.config import Settings
from app.database import create_database_engine
from app.services import access
from app.services.access_tokens import verify_access_token
from app.services.supabase_auth import InvalidAccessToken, SupabaseAuthClient, SupabaseAuthError

bearer = HTTPBearer(auto_error=False)


@cache
def get_settings():
    return Settings()


@cache
def get_engine():
    try:
        return create_database_engine(get_settings())
    except ValueError:
        raise HTTPException(503, "Database configuration is unavailable.") from None


Database = Annotated[Engine, Depends(get_engine)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def get_auth_client(settings: AppSettings):
    with httpx.Client(trust_env=False) as http:
        try:
            client = SupabaseAuthClient(settings, http)
        except ValueError:
            raise HTTPException(503, "Authentication configuration is unavailable.") from None
        yield client


AuthClient = Annotated[SupabaseAuthClient, Depends(get_auth_client)]


def get_bearer_token(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> str:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    return credentials.credentials


def current_user_id(token: Annotated[str, Depends(get_bearer_token)], client: AuthClient) -> UUID:
    try:
        return verify_access_token(client, token)
    except InvalidAccessToken:
        raise HTTPException(401, "Session is invalid or expired.", headers={"WWW-Authenticate": "Bearer"}) from None
    except SupabaseAuthError:
        raise HTTPException(503, "Authentication is temporarily unavailable.") from None


def current_profile(user_id: Annotated[UUID, Depends(current_user_id)], engine: Database) -> Profile:
    with engine.begin() as connection:
        return access.verified_profile(connection, user_id)


CurrentProfile = Annotated[Profile, Depends(current_profile)]


def require_permission(permission: Permission):
    def authorized(profile: CurrentProfile) -> Profile:
        access.require_permission(profile, permission)
        return profile

    return authorized


def require_project_permission(permission: Permission):
    def authorized(project_id: UUID, profile: CurrentProfile, engine: Database):
        with engine.connect() as connection:
            return access.require_project_access(connection, profile, project_id, permission)

    return authorized
