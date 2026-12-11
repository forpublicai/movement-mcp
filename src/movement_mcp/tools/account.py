"""Tools about the signed-in member's own account."""

from __future__ import annotations

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_access_token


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
