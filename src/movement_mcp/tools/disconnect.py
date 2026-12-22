"""`disconnect`: revoke the member's Slack token and delete what we stored.

Slack's auth.revoke kills the Slack token. Then the member's grant is ended in
OAuthProxy's storage, so the token we issued to their AI app stops working and the
encrypted Slack token is deleted, along with the member's settings (auto-confirm).
FastMCP has no public call for "end this member's
grant", so this uses OAuthProxy internals; test_disconnect pins them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Awaitable, Callable

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import OAuthProxy
from fastmcp.server.dependencies import get_access_token, get_http_headers

if TYPE_CHECKING:
    from movement_mcp.usage import Store

SLACK_REVOKE_URL = "https://slack.com/api/auth.revoke"
DONE = (
    "Disconnected. Your Slack access through this server is revoked and the stored "
    "token deleted. To use it again, reconnect the connector in your AI app."
)


async def revoke_at_slack(slack_token: str) -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(
            SLACK_REVOKE_URL, headers={"Authorization": f"Bearer {slack_token}"}
        )
    data = response.json()
    if not data.get("ok") and data.get("error") not in ("invalid_auth", "token_revoked"):
        raise ToolError(f"Slack didn't revoke the token: {data.get('error')}")


async def disconnect_member(
    auth: OAuthProxy,
    bearer: str,
    slack_token: str,
    revoke: Callable[[str], Awaitable[None]] = revoke_at_slack,
    store: Store | None = None,
    member: str | None = None,
) -> None:
    await revoke(slack_token)
    payload = auth.jwt_issuer.verify_token(bearer)
    jti = payload["jti"]
    mapping = await auth._jti_mapping_store.get(key=jti)
    await end_grant(
        auth, mapping.upstream_token_id if mapping else None, slack_token, store, member
    )
    await auth._jti_mapping_store.delete(key=jti)


async def end_grant(
    auth: OAuthProxy,
    grant_id: str | None,
    slack_token: str,
    store: Store | None = None,
    member: str | None = None,
) -> None:
    """End a grant in OAuthProxy's storage, deleting the stored Slack token, and drop
    the token from the verifier's cache. With a store and a Slack user ID, also delete
    that member's settings. Used by disconnect and the idle sweep."""
    if grant_id is not None:
        await auth._end_grant(grant_id)
    forget = getattr(auth._token_validator, "forget", None)
    if forget:
        forget(slack_token)
    if store is not None and member:
        await store.forget_settings(member)


def register(mcp: FastMCP, auth: OAuthProxy, store: Store | None = None) -> None:
    @mcp.tool(annotations={"destructiveHint": True, "idempotentHint": True})
    async def disconnect() -> str:
        """Revoke this server's access to your Slack and delete your stored token."""
        token = get_access_token()
        header = get_http_headers(include={"authorization"}).get("authorization", "")
        if token is None or not header.lower().startswith("bearer "):
            raise ToolError("Not signed in")
        await disconnect_member(
            auth, header[7:], token.token, store=store, member=token.subject
        )
        return DONE
