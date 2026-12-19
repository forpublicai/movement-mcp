"""Each call reaches Slack with the calling member's token, and no one else's.

A real local stand-in for Slack's MCP server records the Authorization header of
every call; calls go through our actual proxy (slack_proxy) as member A, then B,
then A again, including from the shared tool-list cache.
"""

import asyncio
import socket
import threading
import time
from types import SimpleNamespace

import pytest
import uvicorn
from fastmcp import Client, FastMCP
from fastmcp.server.dependencies import get_http_headers

import movement_mcp.slack_proxy as slack_proxy


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_slack():
    seen: list[str] = []
    fake = FastMCP("fake slack mcp")

    # Marked read-only, as Slack's own search tool is.
    @fake.tool(annotations={"readOnlyHint": True})
    def slack_search_public(query: str) -> str:
        auth = get_http_headers(include={"authorization"}).get("authorization", "")
        seen.append(auth)
        return f"results for {auth}"

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(fake.http_app(path="/mcp"), port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp", seen
    server.should_exit = True
    thread.join(timeout=5)


def test_each_call_carries_only_the_callers_token(fake_slack, monkeypatch):
    url, seen = fake_slack
    monkeypatch.setattr(slack_proxy, "SLACK_MCP_URL", url)
    current = {"token": None}
    monkeypatch.setattr(slack_proxy, "get_access_token", lambda: SimpleNamespace(token=current["token"]))

    ours = FastMCP("proxy under test")
    ours.add_provider(slack_proxy.slack_tools())

    async def as_member(token: str) -> str:
        current["token"] = token
        async with Client(ours) as c:
            await c.list_tools()
            result = await c.call_tool("slack_search_public", {"query": "x"})
        return result.content[0].text

    async def run():
        return [await as_member(t) for t in ("xoxp-member-A", "xoxp-member-B", "xoxp-member-A")]

    answers = asyncio.run(run())
    assert answers == [
        "results for Bearer xoxp-member-A",
        "results for Bearer xoxp-member-B",
        "results for Bearer xoxp-member-A",
    ]
    # Slack only ever saw the member's own token on their call, never ours or another's.
    assert seen == ["Bearer xoxp-member-A", "Bearer xoxp-member-B", "Bearer xoxp-member-A"]
