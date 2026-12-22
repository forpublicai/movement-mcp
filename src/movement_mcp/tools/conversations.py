"""Start DMs and group DMs, and create channels, as the member (#36, #37).

Slack's MCP server lists no tool for these (seen in its tool list on 2026-12-22, though
its docs describe one), so they call Slack's Web API with the member's token, like
messages.py. Opening a DM posts nothing: the message that follows goes through
slack_send_message and its confirmation. Creating a channel asks first (confirm.py).
"""

from __future__ import annotations

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from movement_mcp.tools.messages import call_slack

ERRORS = {
    "missing_scope": "Your sign-in doesn't include that permission. For private channels, "
    "disconnect and sign in again with the private-channel boxes ticked.",
    "user_not_found": "One of those people wasn't found. Use slack_search_users for their IDs.",
    "users_not_found": "One of those people wasn't found. Use slack_search_users for their IDs.",
    "too_many_users": "A group DM can have at most 8 other people.",
    "not_enough_users": "Give at least one person's user ID.",
    "cannot_dm_bot": "That's a bot, which can't be messaged this way.",
    "name_taken": "A channel with that name already exists.",
    "invalid_name": "Slack doesn't accept that channel name: use lowercase letters, numbers, - and _.",
    "invalid_name_specials": "Slack doesn't accept that channel name: use lowercase letters, numbers, - and _.",
    "invalid_name_maxlength": "That channel name is too long (80 characters at most).",
    "restricted_action": "This workspace doesn't let you create channels.",
}


def _check(data: dict) -> dict:
    if data.get("ok"):
        return data
    code = data.get("error", "unknown_error")
    raise ToolError(ERRORS.get(code, f"Slack refused it: {code}."))


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    async def slack_open_conversation(user_ids: list[str]) -> dict:
        """Open a DM (one person) or group DM (2 to 8 people) with these Slack user IDs
        and return its channel_id. It posts nothing: send the message with
        slack_send_message and that channel_id, which asks you to confirm. Find user IDs
        with slack_search_users. Opening the same people again returns the same DM."""
        users = [u.strip() for u in user_ids if u.strip()]
        if not users:
            raise ToolError(ERRORS["not_enough_users"])
        data = _check(await call_slack("conversations.open", {"users": ",".join(users), "return_im": "true"}))
        channel = data.get("channel") or {}
        return {"channel_id": channel.get("id"), "already_open": bool(data.get("already_open"))}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
    async def slack_create_channel(name: str, is_private: bool = False) -> dict:
        """Create a Slack channel as you, and join it. Names are lowercase, with - or _
        instead of spaces. You'll be asked to confirm. A private channel needs the
        private-channel permission from sign-in."""
        data = _check(await call_slack(
            "conversations.create", {"name": name, "is_private": "true" if is_private else "false"}
        ))
        channel = data.get("channel") or {}
        return {"channel_id": channel.get("id"), "name": channel.get("name"), "is_private": is_private}
