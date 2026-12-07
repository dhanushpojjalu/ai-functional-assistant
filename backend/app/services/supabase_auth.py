from urllib.parse import urlsplit

import httpx

from app.config import Settings


class SupabaseAuthError(RuntimeError):
    pass


class InvalidAccessToken(SupabaseAuthError):
    pass


class SupabaseAuthClient:
    def __init__(self, settings: Settings, http: httpx.Client):
        base_url = settings.supabase_url.rstrip("/")
        key = settings.supabase_publishable_key.get_secret_value()
        try:
            parsed = urlsplit(base_url)
        except ValueError:
            raise ValueError("SUPABASE_URL must be a valid hosted HTTPS project URL.") from None
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
            or not key
        ):
            raise ValueError(
                "Set SUPABASE_URL to the hosted HTTPS project URL and provide its publishable key."
            )
        self.base_url = f"{base_url}/auth/v1"
        self.api_key = key
        self.http = http

    def _get(self, path: str, **headers) -> httpx.Response:
        try:
            return self.http.get(
                f"{self.base_url}{path}",
                headers={"apikey": self.api_key, **headers},
                timeout=10,
                follow_redirects=False,
            )
        except (httpx.RequestError, httpx.InvalidURL):
            raise SupabaseAuthError("Could not connect to Supabase Auth.") from None

    def check_connection(self) -> None:
        response = self._get("/health")
        if response.status_code != 200:
            raise SupabaseAuthError(f"Supabase Auth health returned HTTP {response.status_code}.")

    def get_user(self, access_token: str) -> dict:
        if not access_token.strip():
            raise InvalidAccessToken("A Supabase access token is required.")
        response = self._get("/user", Authorization=f"Bearer {access_token}")
        if response.status_code in {401, 403}:
            raise InvalidAccessToken("Supabase rejected the access token.")
        if response.status_code != 200:
            raise SupabaseAuthError(f"Supabase Auth returned HTTP {response.status_code}.")
        try:
            user = response.json()
        except ValueError:
            raise SupabaseAuthError("Supabase Auth returned invalid JSON.") from None
        if not isinstance(user, dict) or not isinstance(user.get("id"), str) or not user["id"]:
            raise SupabaseAuthError("Supabase Auth returned an invalid user.")
        return user
