"""Sign-in with Slack, through FastMCP's OAuthProxy.

Our server is the OAuth server AI clients see. Behind it, each member signs in
to pubai with Slack's user-only flow (oauth/v2_user/authorize ->
oauth.v2.user.access), and we keep their Slack user token, encrypted.
"""

from __future__ import annotations

import os

import httpx
from fastmcp.server.auth import OAuthProxy, TokenVerificationError, TokenVerifier
from fastmcp.server.auth.auth import AccessToken

SLACK_AUTHORIZE_URL = "https://slack.com/oauth/v2_user/authorize"
SLACK_TOKEN_URL = "https://slack.com/api/oauth.v2.user.access"
SLACK_AUTH_TEST_URL = "https://slack.com/api/auth.test"

# Must match oauth_config.scopes.user in slack/manifest.yaml (a test checks).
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
]


class SlackTokenVerifier(TokenVerifier):
    """Checks a Slack user token with auth.test.

    Returning None tells OAuthProxy the token is dead, so it tries a refresh.
    Raising TokenVerificationError means Slack couldn't answer; the token is
    left alone.
    """

    async def verify_token(self, token: str) -> AccessToken | None:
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


def slack_auth_from_env() -> OAuthProxy:
    allowed = os.environ.get("ALLOWED_REDIRECTS")
    # Spike: a short lifetime for our own tokens forces clients to refresh.
    access_ttl = os.environ.get("ACCESS_TOKEN_TTL_SECONDS")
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
        fastmcp_access_token_expiry_seconds=int(access_ttl) if access_ttl else None,
        # The app is a confidential client with PKCE off (spec A4), and Slack
        # isn't an RFC 8707 resource server.
        forward_pkce=False,
        forward_resource=False,
        # OAuthProxy would send scopes space-separated; Slack documents commas.
        # Open question for the spike: whether v2_user also wants user_scope.
        extra_authorize_params={"scope": ",".join(USER_SCOPES)},
    )
