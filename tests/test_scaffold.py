import asyncio
from pathlib import Path

import pytest
import yaml
from fastmcp import FastMCP

from movement_mcp.auth.slack import USER_SCOPES
from movement_mcp.slack_proxy import ALLOWED_TOOLS, SlackClient

ROOT = Path(__file__).parent.parent


def test_manifest_user_scopes_match_code():
    manifest = yaml.safe_load((ROOT / "slack" / "manifest.yaml").read_text())
    assert manifest["oauth_config"]["scopes"]["user"] == USER_SCOPES


def test_server_builds_with_tools(monkeypatch):
    monkeypatch.setenv("SLACK_CLIENT_ID", "123.456")
    monkeypatch.setenv("SLACK_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("BASE_URL", "https://example.test")
    monkeypatch.setenv("JWT_SIGNING_KEY", "test-signing-key-long-enough")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    from movement_mcp.server import build

    # Not signed in, so Slack's tools can't be listed; our own still are.
    names = {t.name for t in asyncio.run(build().list_tools())}
    assert "whoami" in names
    assert "spike_slack_mcp_tools" not in names


def _fake_slack() -> FastMCP:
    """A stand-in for Slack's MCP server: one allowed tool, one that isn't."""
    fake = FastMCP("fake slack")

    @fake.tool
    def slack_search_public(query: str) -> str:
        return f"results for {query}"

    @fake.tool
    def slack_schedule_message(channel_id: str, message: str, post_at: int) -> str:
        return "scheduled"

    return fake


def test_allowlist_hides_and_blocks_other_tools():
    async def run():
        async with SlackClient(_fake_slack()) as client:
            listed = {t.name for t in await client.list_tools()}
            found = await client.call_tool_mcp("slack_search_public", {"query": "x"})
            with pytest.raises(ValueError, match="not available"):
                await client.call_tool_mcp(
                    "slack_schedule_message",
                    {"channel_id": "C1", "message": "hi", "post_at": 1},
                )
        return listed, found

    listed, found = asyncio.run(run())
    assert listed == {"slack_search_public"}
    assert "results for x" in str(found.content)
    assert "slack_schedule_message" not in ALLOWED_TOOLS


def test_search_cap_and_slow_down_message():
    from fastmcp import Client
    from fastmcp.exceptions import ToolError

    from movement_mcp.limits import SearchLimit

    server = FastMCP("limits")
    server.add_middleware(SearchLimit(per_minute=2))

    @server.tool
    def slack_search_public(query: str) -> str:
        return "ok"

    @server.tool
    def slack_read_channel(channel_id: str) -> str:
        raise ValueError("Slack said: ratelimited")

    async def run():
        async with Client(server) as c:
            await c.call_tool("slack_search_public", {"query": "a"})
            await c.call_tool("slack_search_public", {"query": "b"})
            with pytest.raises(ToolError, match="2 searches in the last minute"):
                await c.call_tool("slack_search_public", {"query": "c"})
            with pytest.raises(ToolError, match="search limit for Public AI"):
                await c.call_tool("slack_read_channel", {"channel_id": "C1"})

    asyncio.run(run())
