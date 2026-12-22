"""Posting needs the member's confirmation, on both MCP protocol eras."""

import asyncio
import time

import pytest
from fastmcp import Client, FastMCP
from fastmcp.client.elicitation import ElicitResult
from fastmcp.exceptions import ToolError

from mcp_types import Implementation

import movement_mcp.confirm as confirm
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


def test_every_allowed_write_except_drafts_asks_first():
    from movement_mcp.confirm import CONFIRM_TOOLS
    from movement_mcp.slack_proxy import WRITE_TOOLS

    assert WRITE_TOOLS - {"slack_send_message_draft"} <= CONFIRM_TOOLS

def _run(mode, handler, client_info=None, tool="slack_send_message"):
    """Call a confirmed tool; return (posted, error, seconds until the call ended)."""
    posted = []

    async def run():
        async with Client(
            _server(posted), mode=mode, elicitation_handler=handler, client_info=client_info
        ) as c:
            await c.call_tool(tool, {"channel_id": "C1", "message": "x"})

    start = time.monotonic()
    try:
        asyncio.run(run())
        error = None
    except ToolError as e:
        error = str(e)
    return posted, error, time.monotonic() - start


def test_unanswered_confirmation_fails_fast(monkeypatch):
    """Older protocol, an app that never shows the question: clear error, quickly."""
    monkeypatch.setattr(confirm, "CONFIRM_TIMEOUT", 0.2)

    async def never_answers(message, response_type, params, context):
        await asyncio.sleep(5)

    posted, error, seconds = _run("legacy", never_answers)
    assert posted == []
    assert "nothing was posted" in error
    assert seconds < 2


def test_late_confirmation_posts_nothing(monkeypatch):
    """A yes that arrives after the timeout doesn't post."""
    monkeypatch.setattr(confirm, "CONFIRM_TIMEOUT", 0.1)

    async def late_yes(message, response_type, params, context):
        await asyncio.sleep(0.3)
        return ElicitResult(action="accept", content={"confirm": True})

    posted, error, _ = _run("legacy", late_yes)
    assert "nothing was posted" in error
    assert posted == []


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_cowork_is_refused_at_once(mode):
    """Cowork drops the question (anthropics/claude-ai-mcp#1046): fail before asking."""
    asked = []
    cowork = Implementation(name="claude-code", version="2.1.273 (remote_cowork)")
    posted, error, _ = _run(mode, _answer(True, asked), client_info=cowork)
    assert posted == [] and asked == []
    assert "Cowork" in error and "nothing was posted" in error


def test_cowork_header_is_refused(monkeypatch):
    monkeypatch.setattr(confirm, "get_http_headers", lambda: {"x-anthropic-client": "Cowork"})
    asked = []
    posted, error, _ = _run("auto", _answer(True, asked))
    assert posted == [] and asked == [] and "Cowork" in error


def test_cowork_drafts_still_work():
    cowork = Implementation(name="claude-code", version="2.1.273 (remote_cowork)")
    posted, error, _ = _run("auto", _answer(True, []), client_info=cowork, tool="slack_send_message_draft")
    assert error is None and posted == ["draft:x"]


def test_cancel_says_question_may_not_have_been_shown():
    async def cancel(message, response_type, params, context):
        return ElicitResult(action="cancel")

    posted, error, _ = _run("auto", cancel)
    assert posted == []
    assert "may not show" in error
