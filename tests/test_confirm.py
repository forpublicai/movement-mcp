"""Posting needs the member's confirmation, on both MCP protocol eras."""

import asyncio

import pytest
from fastmcp import Client, FastMCP
from fastmcp.client.elicitation import ElicitResult
from fastmcp.exceptions import ToolError

from movement_mcp.confirm import ConfirmWrites


def _server(posted: list) -> FastMCP:
    server = FastMCP("confirm")
    server.add_middleware(ConfirmWrites())

    @server.tool
    def slack_send_message(channel_id: str, message: str) -> str:
        posted.append(message)
        return "posted"

    @server.tool
    def slack_send_message_draft(channel_id: str, message: str) -> str:
        posted.append("draft:" + message)
        return "drafted"

    return server


def _answer(confirm: bool, asked: list):
    async def handler(message, response_type, params, context):
        asked.append(message)
        return ElicitResult(action="accept", content={"confirm": confirm})

    return handler


def _call(mode: str, confirm: bool, tool: str = "slack_send_message"):
    posted, asked = [], []

    async def run():
        async with Client(
            _server(posted), mode=mode, elicitation_handler=_answer(confirm, asked)
        ) as c:
            return await c.call_tool(tool, {"channel_id": "C1", "message": "hello"})

    try:
        asyncio.run(run())
        error = None
    except ToolError as e:
        error = str(e)
    return posted, asked, error


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_posts_only_after_confirmation(mode):
    posted, asked, error = _call(mode, confirm=True)
    assert error is None
    assert posted == ["hello"]
    assert len(asked) == 1 and "hello" in asked[0] and "Post this message" in asked[0]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_declining_posts_nothing(mode):
    posted, asked, error = _call(mode, confirm=False)
    assert posted == []
    assert len(asked) == 1
    assert "didn't confirm" in error


def test_drafts_need_no_confirmation():
    posted, asked, error = _call("auto", confirm=False, tool="slack_send_message_draft")
    assert error is None and asked == [] and posted == ["draft:hello"]


def test_client_that_cant_ask_relies_on_its_own_prompt():
    """No elicitation support (like ChatGPT): the server doesn't ask; the client's own
    approval prompt for non-read-only tools does."""
    posted = []

    async def run():
        async with Client(_server(posted), mode="legacy") as c:  # no elicitation handler
            await c.call_tool("slack_send_message", {"channel_id": "C1", "message": "x"})

    asyncio.run(run())
    assert posted == ["x"]


def test_unanswered_confirmation_fails_fast(monkeypatch):
    """An app that advertises elicitation but never shows it: nothing posted, clear error."""
    import movement_mcp.confirm as confirm

    monkeypatch.setattr(confirm, "CONFIRM_TIMEOUT", 0.1)
    posted = []

    async def never_answers(message, response_type, params, context):
        await asyncio.sleep(5)

    async def run():
        async with Client(_server(posted), mode="legacy", elicitation_handler=never_answers) as c:
            await c.call_tool("slack_send_message", {"channel_id": "C1", "message": "x"})

    with pytest.raises(ToolError, match="nothing was posted"):
        asyncio.run(run())
    assert posted == []
