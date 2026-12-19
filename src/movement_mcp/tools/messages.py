"""Edit and delete the member's own Slack messages.

Slack's MCP server has no edit or delete tool, so these call Slack's Web API
(chat.update, chat.delete) directly with the member's token. Slack itself allows a
user token to change only that user's own messages. Both go through confirm.py, and
the question shows the message's current text (fetched first) so the member sees
what they are changing.
"""

from __future__ import annotations

from typing import Any

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token

SLACK_API = "https://slack.com/api/"

# Slack's error codes, said plainly.
ERRORS = {
    "cant_update_message": "Slack only lets you edit your own messages.",
    "cant_delete_message": "Slack only lets you delete your own messages.",
    "edit_window_closed": "This workspace no longer allows editing that message (its edit window has closed).",
    "message_not_found": "No message found at that channel and timestamp.",
    "channel_not_found": "That channel wasn't found, or you can't see it.",
    "is_inactive": "That channel is archived or frozen.",
    "msg_too_long": "The new text is too long for Slack.",
    "no_text": "The new text is empty.",
}

# Tests swap this for a fake Slack.
transport: httpx.AsyncBaseTransport | None = None


def _token() -> str:
    token = get_access_token()
    if token is None:
        raise ToolError("Not signed in")
    return token.token


async def call_slack(method: str, data: dict[str, Any], token: str | None = None) -> dict:
    async with httpx.AsyncClient(timeout=15, transport=transport) as client:
        response = await client.post(
            SLACK_API + method,
            headers={"Authorization": f"Bearer {token or _token()}"},
            data=data,
        )
    if response.status_code == 429:
        raise ToolError("Slack is rate-limiting this; try again in a minute.")
    return response.json()


async def current_text(channel_id: str, message_ts: str) -> str | None:
    """The message's text as Slack has it now, for the confirmation question."""
    for method in ("conversations.history", "conversations.replies"):
        data = await call_slack(
            method,
            {"channel": channel_id, "latest": message_ts, "oldest": message_ts,
             "ts": message_ts, "inclusive": "true", "limit": "1"},
        )
        for message in data.get("messages") or []:
            if message.get("ts") == message_ts:
                return message.get("text", "")
    return None


def _check(data: dict) -> dict:
    if data.get("ok"):
        return data
    code = data.get("error", "unknown_error")
    raise ToolError(ERRORS.get(code, f"Slack refused it: {code}."))


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
    async def slack_edit_message(channel_id: str, message_ts: str, message: str) -> dict:
        """Edit one of your own Slack messages. `message_ts` is the message's timestamp
        (from slack_read_channel or slack_search_public). You'll be asked to confirm,
        seeing the current text and the new text."""
        data = _check(await call_slack(
            "chat.update", {"channel": channel_id, "ts": message_ts, "text": message}
        ))
        return {"edited": True, "channel_id": data.get("channel"), "message_ts": data.get("ts")}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
    async def slack_delete_message(channel_id: str, message_ts: str) -> dict:
        """Delete one of your own Slack messages. This can't be undone. You'll be asked
        to confirm, seeing the message's current text."""
        _check(await call_slack("chat.delete", {"channel": channel_id, "ts": message_ts}))
        return {"deleted": True, "channel_id": channel_id, "message_ts": message_ts}
