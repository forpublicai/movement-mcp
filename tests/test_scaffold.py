import asyncio
from pathlib import Path

import pytest
import yaml
from fastmcp import FastMCP

from movement_mcp.auth.slack import BOT_SCOPES, PRIVATE_SCOPES, USER_SCOPES
from movement_mcp.slack_proxy import WRITE_TOOLS, SlackClient

ROOT = Path(__file__).parent.parent


def test_manifest_user_scopes_match_code():
    manifest = yaml.safe_load((ROOT / "slack" / "manifest.yaml").read_text())
    scopes = manifest["oauth_config"]["scopes"]
    assert scopes["user"] == USER_SCOPES + PRIVATE_SCOPES
    assert scopes["user_optional"] == PRIVATE_SCOPES
    assert scopes["bot"] == BOT_SCOPES
    assert "users:read.email" not in scopes["user"]
    # The two irreversible switches stay off.
    assert manifest["settings"]["token_rotation_enabled"] is False
    assert manifest["oauth_config"]["pkce_enabled"] is False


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
    """A stand-in for Slack's MCP server: a read tool, an allowed write, an unknown write."""
    fake = FastMCP("fake slack")

    @fake.tool(annotations={"readOnlyHint": True})
    def slack_read_canvas(canvas_id: str) -> str:
        return f"canvas {canvas_id}"

    @fake.tool
    def slack_schedule_message(channel_id: str, message: str, post_at: int) -> str:
        return "scheduled"

    @fake.tool
    def slack_invite_to_channel(title: str) -> str:
        return "created"

    return fake


def test_read_only_tools_and_listed_writes_pass_other_writes_dont():
    async def run():
        async with SlackClient(_fake_slack()) as client:
            listed = {t.name for t in await client.list_tools()}
            found = await client.call_tool_mcp("slack_read_canvas", {"canvas_id": "F1"})
            with pytest.raises(ValueError, match="not available"):
                await client.call_tool_mcp("slack_invite_to_channel", {"title": "x"})
        return listed, found

    listed, found = asyncio.run(run())
    # Read-only by Slack's own label; schedule is on the write list (behind confirmation).
    assert listed == {"slack_read_canvas", "slack_schedule_message"}
    assert "canvas F1" in str(found.content)
    assert "slack_invite_to_channel" not in WRITE_TOOLS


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


def test_hidden_slack_tools_are_logged_by_name_once(caplog):
    from movement_mcp import slack_proxy

    slack_proxy._hidden_logged.clear()

    async def run():
        async with SlackClient(_fake_slack()) as client:
            await client.list_tools()
            await client.list_tools()

    with caplog.at_level("WARNING", logger="movement_mcp.slack_proxy"):
        asyncio.run(run())
    lines = [r.getMessage() for r in caplog.records if "tools hidden" in r.getMessage()]
    assert lines == ["Slack tools hidden: slack_invite_to_channel"]
