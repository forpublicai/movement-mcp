"""Forward an allowlist of Slack's own MCP tools, using the calling member's Slack token.

FastMCP's ProxyProvider opens a backend connection through `client_factory` on every
call, so each call carries the token of whoever is calling. We use a plain Client, not
ProxyClient: ProxyClient forwards the incoming request's headers, which would send our
own access token to Slack.
"""

from __future__ import annotations

from typing import Any

from fastmcp import Client
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.providers.proxy import ProxyProvider

SLACK_MCP_URL = "https://mcp.slack.com/mcp"

# Read tools, plus writes that confirm.py makes the member confirm (drafts excepted).
ALLOWED_TOOLS = frozenset(
    {
        "slack_search_public",
        # Private channels and DMs (#24). Slack lists it only for tokens holding the
        # private scopes, so members who didn't opt in never see it. The name is from
        # a third-party catalogue; confirm against tools/list after the scope change.
        "slack_search_public_and_private",
        "slack_search_channels",
        "slack_search_users",
        "slack_read_channel",
        "slack_read_thread",
        "slack_get_reactions",
        "slack_send_message",
        "slack_send_message_draft",
        "slack_add_reaction",
    }
)


class SlackClient(Client):
    """A connection to Slack's MCP server that only exposes ALLOWED_TOOLS."""

    async def list_tools(self, *args: Any, **kwargs: Any):
        tools = await super().list_tools(*args, **kwargs)
        return [t for t in tools if t.name in ALLOWED_TOOLS]

    async def call_tool_mcp(self, name: str, *args: Any, **kwargs: Any):
        if name not in ALLOWED_TOOLS:
            raise ValueError(f"Tool {name!r} is not available through this server")
        return await super().call_tool_mcp(name, *args, **kwargs)


def _slack_client() -> SlackClient:
    token = get_access_token()
    if token is None:
        raise RuntimeError("Not signed in")
    return SlackClient(SLACK_MCP_URL, auth=token.token)


def slack_tools() -> ProxyProvider:
    return ProxyProvider(_slack_client)
