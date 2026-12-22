"""Opening DMs and group DMs (posts nothing, no question) and creating channels (asks)."""

import asyncio
from urllib.parse import parse_qs

import httpx
import pytest
from fastmcp import Client, FastMCP
from fastmcp.client.elicitation import ElicitResult
from fastmcp.exceptions import ToolError

from movement_mcp.confirm import ConfirmWrites
from movement_mcp.tools import conversations, messages


def _run(tool, args, confirm=True, error=None):
    calls, asked = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert request.headers["authorization"] == "Bearer xoxp-member"
        calls.append((method, data))
        if error:
            return httpx.Response(200, json={"ok": False, "error": error})
        if method == "conversations.open":
            return httpx.Response(200, json={"ok": True, "channel": {"id": "G123"}})
        return httpx.Response(200, json={"ok": True, "channel": {"id": "C9", "name": data["name"]}})

    server = FastMCP("conversations")
    server.add_middleware(ConfirmWrites())
    conversations.register(server)

    async def elicit(message, response_type, params, context):
        asked.append(message)
        return ElicitResult(action="accept", content={"confirm": confirm})

    async def run():
        async with Client(server, elicitation_handler=elicit) as c:
            return await c.call_tool(tool, args)

    messages.transport = httpx.MockTransport(handler)
    original = messages._token
    messages._token = lambda: "xoxp-member"
    try:
        result, err = asyncio.run(run()), None
    except ToolError as e:
        result, err = None, str(e)
    finally:
        messages.transport = None
        messages._token = original
    return calls, asked, result, err


def test_open_group_dm_posts_nothing_and_asks_nothing():
    calls, asked, result, err = _run("slack_open_conversation", {"user_ids": ["U1", " U2 "]})
    assert err is None and asked == []
    assert calls == [("conversations.open", {"users": "U1,U2", "return_im": "true"})]
    assert result.data["channel_id"] == "G123"


def test_open_needs_someone():
    calls, _, _, err = _run("slack_open_conversation", {"user_ids": [" "]})
    assert calls == [] and "at least one" in err


def test_create_channel_asks_first():
    calls, asked, result, err = _run("slack_create_channel", {"name": "test-room"})
    assert err is None and len(asked) == 1 and "Create this channel" in asked[0]
    assert calls == [("conversations.create", {"name": "test-room", "is_private": "false"})]


def test_create_channel_declined_creates_nothing():
    calls, asked, _, err = _run("slack_create_channel", {"name": "test-room"}, confirm=False)
    assert calls == [] and len(asked) == 1 and "Not sent" in err


@pytest.mark.parametrize("code,words", [("name_taken", "already exists"), ("missing_scope", "private-channel")])
def test_slack_errors_said_plainly(code, words):
    _, _, _, err = _run("slack_create_channel", {"name": "x", "is_private": True}, error=code)
    assert words in err
