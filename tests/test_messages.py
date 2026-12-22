"""Editing and deleting one's own messages: confirmed first, Slack's errors said plainly."""

import asyncio
from urllib.parse import parse_qs

import httpx
import pytest
from fastmcp import Client, FastMCP
from fastmcp.client.elicitation import ElicitResult
from fastmcp.exceptions import ToolError

from movement_mcp.confirm import ConfirmWrites
from movement_mcp.tools import messages


class FakeSlack:
    """Records Web API calls; answers like Slack for one stored message."""

    def __init__(self, error: str | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.error = error

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert request.headers["authorization"] == "Bearer xoxp-member"
        self.calls.append((method, data))
        if method == "conversations.history":
            return httpx.Response(200, json={"ok": True, "messages": [{"ts": "111.222", "text": "old text"}]})
        if self.error:
            return httpx.Response(200, json={"ok": False, "error": self.error})
        return httpx.Response(200, json={"ok": True, "channel": data.get("channel"), "ts": data.get("ts")})


def _run(tool, args, confirm=True, error=None, mode="auto"):
    slack = FakeSlack(error)
    asked = []
    server = FastMCP("messages")
    server.add_middleware(ConfirmWrites())
    messages.register(server)

    async def handler(message, response_type, params, context):
        asked.append(message)
        return ElicitResult(action="accept", content={"confirm": confirm})

    async def run():
        async with Client(server, mode=mode, elicitation_handler=handler) as c:
            return await c.call_tool(tool, args)

    messages.transport = httpx.MockTransport(slack.handler)
    original = messages._token
    messages._token = lambda: "xoxp-member"
    try:
        result, err = asyncio.run(run()), None
    except ToolError as e:
        result, err = None, str(e)
    finally:
        messages.transport = None
        messages._token = original
    return slack, asked, result, err


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_edit_shows_old_and_new_text_then_edits(mode):
    slack, asked, result, err = _run(
        "slack_edit_message",
        {"channel_id": "C1", "message_ts": "111.222", "message": "new text <@U2>"},
        mode=mode,
    )
    assert err is None
    assert len(asked) == 1 and "Edit this message" in asked[0]
    assert "Current text: old text" in asked[0] and "new text <@U2>" in asked[0]
    assert ("chat.update", {"channel": "C1", "ts": "111.222", "text": "new text <@U2>"}) in slack.calls


def test_declining_an_edit_changes_nothing():
    slack, asked, result, err = _run(
        "slack_edit_message", {"channel_id": "C1", "message_ts": "111.222", "message": "x"}, confirm=False
    )
    assert "didn't confirm" in err
    assert not any(method == "chat.update" for method, _ in slack.calls)


def test_delete_is_confirmed_and_says_it_cant_be_undone():
    slack, asked, result, err = _run("slack_delete_message", {"channel_id": "C1", "message_ts": "111.222"})
    assert err is None
    assert "can't be undone" in asked[0] and "Current text: old text" in asked[0]
    assert ("chat.delete", {"channel": "C1", "ts": "111.222"}) in slack.calls


@pytest.mark.parametrize(
    "error,says",
    [("cant_update_message", "only lets you edit your own"), ("edit_window_closed", "edit window has closed")],
)
def test_slack_refusals_are_said_plainly(error, says):
    slack, asked, result, err = _run(
        "slack_edit_message", {"channel_id": "C1", "message_ts": "111.222", "message": "x"}, error=error
    )
    assert says in err
