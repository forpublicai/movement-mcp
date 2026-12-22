"""Sign-in with Slack, through FastMCP's OAuthProxy.

Our server is the OAuth server AI clients see. Behind it, each member signs in
to pubai with Slack's user-only flow (oauth/v2_user/authorize ->
oauth.v2.user.access), and we keep their Slack user token, encrypted.
"""

from __future__ import annotations

import os

import httpx
from cryptography.fernet import Fernet
from fastmcp.server.auth import OAuthProxy, TokenVerificationError, TokenVerifier
from fastmcp.server.auth.auth import AccessToken
from fastmcp.utilities.token_cache import TokenCache
from key_value.aio.protocols import AsyncKeyValue
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper

SLACK_AUTHORIZE_URL = "https://slack.com/oauth/v2_user/authorize"
SLACK_TOKEN_URL = "https://slack.com/api/oauth.v2.user.access"
SLACK_AUTH_TEST_URL = "https://slack.com/api/auth.test"

# The scopes every sign-in asks for. With PRIVATE_SCOPES they must match
# oauth_config.scopes.user in slack/manifest.yaml (a test checks).
USER_SCOPES = [
    "search:read.public",
    "search:read.users",
    "channels:read",
    "channels:history",
    "users:read",
    "users.profile:read",
    "chat:write",
    "reactions:read",
    "reactions:write",
    # Added 2026-12-19 (owner): read files, canvases, lists, to-dos, emoji; upload.
    "files:read",
    "files:write",
    "search:read.files",
    "canvases:read",
    "lists:read",
    "todos:read",
    "emoji:read",
    # Added 2026-12-22 (owner): start DMs and group DMs (#36); write canvases, lists and
    # to-dos, and create public channels (#37). Every write asks the member first.
    "im:write",
    "mpim:write",
    "channels:write",
    "canvases:write",
    "lists:write",
    "todos:write",
]

# Private channels and DMs (#24): oauth_config.scopes.user_optional in the manifest.
# Every sign-in asks for them and Slack shows each as a tick-box the member can untick
# (owner, 2026-12-22: one address, explained). They start ticked, so the page at / says so.
PRIVATE_SCOPES = [
    "search:read.private",
    "search:read.im",
    "search:read.mpim",
    "groups:history",
    "groups:read",
    "im:history",
    "im:read",
    "mpim:history",
    "mpim:read",
    "groups:write",
]

# The app's own bot token, for the mirror of public channels (#16). Unused until then.
BOT_SCOPES = ["channels:history", "channels:read", "users:read"]


class SlackTokenVerifier(TokenVerifier):
    """Checks a Slack user token with auth.test.

    Returning None tells OAuthProxy the token is dead, so it tries a refresh.
    Raising TokenVerificationError means Slack couldn't answer; the token is
    left alone. Successful checks are cached briefly: OAuthProxy verifies on
    every request, and a revoked token still stops working within a minute.
    """

    def __init__(self, cache_ttl_seconds: int = 60):
        super().__init__()
        self._cache_ttl = cache_ttl_seconds
        self._cache = TokenCache(ttl_seconds=cache_ttl_seconds)

    async def verify_token(self, token: str) -> AccessToken | None:
        cached, result = self._cache.get(token)
        if cached:
            return result
        result = await self._verify_with_slack(token)
        if result is not None:
            self._cache.set(token, result)
        return result

    def forget(self, token: str) -> None:
        """Drop a token from the cache, e.g. after it is revoked."""
        self._cache = TokenCache(ttl_seconds=self._cache_ttl)

    async def _verify_with_slack(self, token: str) -> AccessToken | None:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(
                    SLACK_AUTH_TEST_URL,
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.HTTPError as e:
            raise TokenVerificationError(f"Slack auth.test unreachable: {e}") from e

        if response.status_code == 429 or response.status_code >= 500:
            raise TokenVerificationError(
                f"Slack auth.test unavailable: HTTP {response.status_code}"
            )
        data = response.json()
        if not data.get("ok"):
            if data.get("error") in ("ratelimited", "fatal_error", "internal_error"):
                raise TokenVerificationError(f"Slack auth.test: {data.get('error')}")
            return None

        return AccessToken(
            token=token,
            client_id=data.get("user_id", ""),
            scopes=[],
            subject=data.get("user_id"),
            claims={
                "user_id": data.get("user_id"),
                "user": data.get("user"),
                "team_id": data.get("team_id"),
                "team": data.get("team"),
                "url": data.get("url"),
            },
        )


def _storage_from_env() -> AsyncKeyValue | None:
    """Encrypted Postgres storage for sign-ins, or None for FastMCP's local file store.

    With DATABASE_URL set, TOKEN_ENCRYPTION_KEY (a Fernet key) is required: Slack
    tokens and client registrations are encrypted before they reach the database.
    """
    url = os.environ.get("DATABASE_URL")
    if not url:
        return None
    from key_value.aio.stores.postgresql import PostgreSQLStore

    return FernetEncryptionWrapper(
        key_value=PostgreSQLStore(url=url, table_name="oauth_store"),
        fernet=Fernet(os.environ["TOKEN_ENCRYPTION_KEY"]),
        raise_on_decryption_error=False,
    )


def slack_auth_from_env() -> OAuthProxy:
    allowed = os.environ.get("ALLOWED_REDIRECTS")
    return OAuthProxy(
        upstream_authorization_endpoint=SLACK_AUTHORIZE_URL,
        upstream_token_endpoint=SLACK_TOKEN_URL,
        upstream_client_id=os.environ["SLACK_CLIENT_ID"],
        upstream_client_secret=os.environ["SLACK_CLIENT_SECRET"],
        token_verifier=SlackTokenVerifier(),
        base_url=os.environ["BASE_URL"],
        redirect_path="/auth/callback",
        allowed_client_redirect_uris=allowed.split(",") if allowed else None,
        jwt_signing_key=os.environ.get("JWT_SIGNING_KEY"),
        client_storage=_storage_from_env(),
        # The app is a confidential client with PKCE off (spec A4), and Slack
        # isn't an RFC 8707 resource server.
        forward_pkce=False,
        forward_resource=False,
        # OAuthProxy would send scopes space-separated; Slack documents commas.
        # Plain `scope` works for v2_user (checked in the M0 spike).
        extra_authorize_params={"scope": ",".join(USER_SCOPES + PRIVATE_SCOPES)},
    )
