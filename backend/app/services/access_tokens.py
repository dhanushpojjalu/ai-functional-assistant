import base64
import binascii
import json
import re
from time import time
from uuid import UUID

from app.services.supabase_auth import InvalidAccessToken, SupabaseAuthClient


def _jwt_payload(token: str):
    if len(token) > 16384 or not re.fullmatch(r"[\w-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token, re.ASCII):
        raise ValueError("Invalid JWT format.")
    _, payload, _ = token.split(".")
    claims = json.loads(base64.b64decode(payload + "=" * (-len(payload) % 4), altchars=b"-_", validate=True))
    if not isinstance(claims, dict):
        raise ValueError("Invalid JWT claims.")
    return claims


def is_browser_key(key: str):
    if re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", key):
        return True
    try:
        # Legacy anon keys are JWTs. Never return a key with the service_role claim.
        return _jwt_payload(key).get("role") == "anon"
    except (ValueError, binascii.Error):
        return False


def verify_access_token(client: SupabaseAuthClient, token: str) -> UUID:
    # These checks are syntactic and restrictive only. The Auth server must also
    # validate this exact token before any claim is used as authenticated identity.
    try:
        claims = _jwt_payload(token)
        subject = UUID(claims["sub"])
        audience = claims.get("aud")
        expires = claims.get("exp")
        if (
            claims.get("iss") != client.base_url
            or not (audience == "authenticated" or isinstance(audience, list) and "authenticated" in audience)
            or type(expires) is not int or expires <= time()
            or claims.get("is_anonymous") is True
        ):
            raise ValueError("Invalid access token claims.")
    except (ValueError, TypeError, KeyError, AttributeError, binascii.Error, RecursionError):
        raise InvalidAccessToken("Invalid or expired access token.") from None

    user = client.get_user(token)
    try:
        auth_subject = UUID(user["id"])
    except (ValueError, TypeError, KeyError, AttributeError):
        raise InvalidAccessToken("Invalid authenticated identity.") from None
    if auth_subject != subject or user.get("is_anonymous") is True or expires <= time():
        raise InvalidAccessToken("Invalid authenticated identity.")
    return subject
