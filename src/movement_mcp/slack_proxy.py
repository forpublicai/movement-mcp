"""Forward an allowlist of Slack's own MCP tools, using the calling member's Slack token.

FastMCP's ProxyProvider opens a backend connection through `client_factory` on every
call, so each call carries the token of whoever is calling. We use a plain Client, not
ProxyClient: ProxyClient forwards the incoming request's headers, which would send our
own access token to Slack.
"""

from __future__ import annotations

import logging
from typing import Any

from fastmcp import Client
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.providers.proxy import ProxyProvider

SLACK_MCP_URL = "https://mcp.slack.com/mcp"

# Write tools let through, each behind the member confirmation (confirm.py), plus the
# draft tool, which posts nothing. Read tools aren't listed by name: any tool Slack
# marks read-only is let through (owner, 2026-12-19: "enable all the read abilities"),
# so new read tools such as files, canvases and lists appear without a code change.
WRITE_TOOLS = frozenset(
    {
        "slack_send_message",
        "slack_send_message_draft",
        "slack_add_reaction",
        "slack_schedule_message",
        # File uploads (#26); names from Slack's MCP docs, to confirm in tools/list.
        "slack_get_file_upload_url",
        "slack_complete_file_upload",
        # Canvases, to-dos and lists (#37); names from Slack's tool list (the "hidden"
        # log below, 2026-12-22). Slack has no tool for new channels or DMs:
        # tools/conversations.py does those.
        "slack_create_canvas",
        "slack_update_canvas",
        "slack_create_todo",
        "slack_update_todo",
        "slack_create_list",
        "slack_update_list",
        "slack_add_list_record",
        "slack_update_list_record",
        "slack_add_list_comment",
        "slack_update_list_comment",
    }
)
# Never let through, even if Slack calls them read-only.
BLOCKED_TOOLS = frozenset()

# Read-only tools seen in Slack's tool list; calls are checked against it.
_read_only_seen: set[str] = set()
# Slack tools we hide, logged by name once each so new write tools can be reviewed.
_hidden_logged: set[str] = set()

log = logging.getLogger("movement_mcp.slack_proxy")


def _is_read_only(tool: Any) -> bool:
    annotations = getattr(tool, "annotations", None)
    return bool(annotations and annotations.read_only_hint is True)


def allowed(tool: Any) -> bool:
    if tool.name in BLOCKED_TOOLS:
        return False
    return tool.name in WRITE_TOOLS or _is_read_only(tool)


class SlackClient(Client):
    """A connection to Slack's MCP server exposing only read-only and allowed write tools."""

    async def list_tools(self, *args: Any, **kwargs: Any):
        tools = await super().list_tools(*args, **kwargs)
        kept = [t for t in tools if allowed(t)]
        _read_only_seen.update(t.name for t in kept if _is_read_only(t))
        hidden = {t.name for t in tools} - {t.name for t in kept} - _hidden_logged
        if hidden:
            log.warning("Slack tools hidden: %s", ", ".join(sorted(hidden)))
            _hidden_logged.update(hidden)
        return kept

    async def call_tool_mcp(self, name: str, *args: Any, **kwargs: Any):
        if name in BLOCKED_TOOLS or (name not in WRITE_TOOLS and name not in _read_only_seen):
            raise ValueError(f"Tool {name!r} is not available through this server")
        return await super().call_tool_mcp(name, *args, **kwargs)


def _slack_client() -> SlackClient:
    token = get_access_token()
    if token is None:
        raise RuntimeError("Not signed in")
    return SlackClient(SLACK_MCP_URL, auth=token.token)


def slack_tools() -> ProxyProvider:
    return ProxyProvider(_slack_client)
