"""Tools about the signed-in member's own account."""

from __future__ import annotations

from fastmcp import Client, FastMCP
from fastmcp.server.dependencies import get_access_token

SLACK_MCP_URL = "https://mcp.slack.com/mcp"


def _slack_token() -> str:
    token = get_access_token()
    if token is None:
        raise RuntimeError("Not signed in")
    return token.token


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations={"readOnlyHint": True})
    def whoami() -> dict:
        """Who you are signed in as in Public AI's Slack."""
        token = get_access_token()
        if token is None:
            raise RuntimeError("Not signed in")
        claims = token.claims
        return {
            "user": claims.get("user"),
            "user_id": claims.get("user_id"),
            "team": claims.get("team"),
            "workspace_url": claims.get("url"),
        }

    # M0 spike only: answers "does Slack's MCP accept our tokens?" and "do
    # tool labels survive?". Remove once the answers are recorded.
    @mcp.tool(annotations={"readOnlyHint": True})
    async def spike_slack_mcp_tools() -> list[dict]:
        """List the tools Slack's MCP server offers with your token, and their labels."""
        async with Client(SLACK_MCP_URL, auth=_slack_token()) as slack:
            tools = await slack.list_tools()
        return [
            {
                "name": t.name,
                "annotations": t.annotations.model_dump(exclude_none=True)
                if t.annotations
                else None,
            }
            for t in tools
        ]
