"""Nothing is posted in Slack as a member until that member confirms it.

Slack marks none of its write tools as destructive, and some clients (claude.ai in
Auto mode) run such tools without asking. So the server asks itself, through MCP
elicitation, before forwarding a write:

- 2026-07-28 clients (Claude): the tool returns an InputRequiredResult with the
  question; the client asks the member and calls again with the answer.
- Older clients: the question is pushed mid-call with ctx.elicit.

A client that can't show the question (ChatGPT, which doesn't implement
elicitation) is not blocked: its own approval prompt runs before any tool not
marked read-only, so the member is still asked, by the client. Drafts need no
confirmation: a draft only appears in the member's own Slack composer.

Auto-confirm (#22): a member can turn it on for themselves with the auto_confirm
tool (off by default, stored per Slack user ID). While it's on, the server doesn't
ask before their writes, and the usage log marks those calls auto_confirmed. Two
things always ask anyway: slack_delete_message (it can't be undone) and turning
auto-confirm on, so an agent can't switch it on without the member. Turning it off
never asks.

Some apps advertise elicitation but never show the question, and the call hangs
until the app gives up (Cowork: about 180 s, anthropics/claude-ai-mcp#1046). The
server can't make the question appear, so it fails fast and says nothing was posted:

- Cowork (client version "(remote_cowork)" or header x-anthropic-client: Cowork) is
  refused at once, before any question. This depends on how Cowork identifies
  itself; if that changes, the call hangs again, but still posts nothing.
- Older clients: an unanswered ctx.elicit stops after CONFIRM_TIMEOUT_SECONDS
  (default 30).
- 2026-07-28 clients: the server can't time out (the client holds the question);
  a "cancel" answer gets a message saying the question may not have been shown.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from pydantic import BaseModel, Field

import mcp.types as mcp_types
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_http_headers
from fastmcp.server.middleware import Middleware, MiddlewareContext
from fastmcp.tools.base import InputRequiredToolResult
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from movement_mcp.usage import Store, mark_auto_confirmed, member_id

CONFIRM_TOOLS = frozenset(
    {
        "slack_send_message",
        "slack_add_reaction",
        "slack_schedule_message",
        "slack_edit_message",
        "slack_delete_message",
        # Uploads (#26): both steps ask until we see which one shares the file.
        "slack_get_file_upload_url",
        "slack_complete_file_upload",
        "slack_create_canvas",
        "slack_update_canvas",
        "slack_update_todo",
        "slack_create_todo",
        "slack_create_list",
        "slack_update_list",
        "slack_add_list_record",
        "slack_update_list_record",
        "slack_add_list_comment",
        "slack_update_list_comment",
        "slack_create_channel",
        # Turning auto-confirm on; turning it off passes straight through.
        "auto_confirm",
    }
)
# Asked even when the member has turned auto-confirm on.
ALWAYS_ASK = frozenset({"slack_delete_message", "auto_confirm"})
# Tools whose question also shows the message's current text.
SHOW_CURRENT = frozenset({"slack_edit_message", "slack_delete_message"})
REQUEST_KEY = "confirm"
NOT_CONFIRMED = "Not sent: the member didn't confirm."
CONFIRM_TIMEOUT = float(os.environ.get("CONFIRM_TIMEOUT_SECONDS", "30"))
_INSTEAD = (
    "Post from Claude chat or Claude Code instead, or ask for a Slack draft "
    "(slack_send_message_draft)."
)
NOT_ANSWERED = (
    "Not sent: the confirmation question got no answer, so nothing was posted. "
    "This app may not show confirmation questions. " + _INSTEAD
)
CANNOT_ASK = (
    "Not sent: this app (Cowork) doesn't show confirmation questions, so nothing "
    "was posted. " + _INSTEAD
)
CANCELLED = (
    "Not sent: the confirmation was cancelled, so nothing was posted. If you saw no "
    "question, this app may not show them. " + _INSTEAD
)

log = logging.getLogger("movement_mcp.confirm")


def describe(tool: str, args: dict[str, Any]) -> str:
    """The question shown to the member: what will happen, with every argument."""
    action = {
        "slack_send_message": "Post this message in Slack as you?",
        "slack_add_reaction": "Add this reaction in Slack as you?",
        "slack_schedule_message": "Schedule this message to post in Slack as you, later?",
        "slack_get_file_upload_url": "Start uploading this file to Slack as you?",
        "slack_complete_file_upload": "Share this uploaded file in Slack as you?",
        "slack_create_canvas": "Create this canvas in Slack as you?",
        "slack_update_canvas": "Change this canvas in Slack as you?",
        "slack_update_todo": "Change this to-do of yours in Slack?",
        "slack_create_todo": "Add this to-do to your Slack?",
        "slack_create_list": "Create this list in Slack as you?",
        "slack_update_list": "Change this list in Slack as you?",
        "slack_add_list_record": "Add this item to the list in Slack as you?",
        "slack_update_list_record": "Change this list item in Slack as you?",
        "slack_add_list_comment": "Add this comment to the list in Slack as you?",
        "slack_update_list_comment": "Change this list comment in Slack as you?",
        "slack_create_channel": "Create this channel in Slack as you?",
        "slack_edit_message": "Edit this message of yours in Slack?",
        "slack_delete_message": "Delete this message of yours in Slack? This can't be undone.",
        "auto_confirm": (
            "Turn on auto-confirm? Posting, scheduling, uploading, reacting and editing in "
            "Slack as you will then go ahead without this question. Deleting a message "
            "still asks. You can turn it off any time."
        ),
    }.get(tool, f"Run {tool} in Slack as you?")
    if tool == "auto_confirm":
        return action
    lines = [action]
    for key, value in args.items():
        text = str(value)
        lines.append(f"{key}: {text if len(text) <= 1500 else text[:1500] + '…'}")
    return "\n".join(lines)


class Confirmation(BaseModel):
    confirm: bool = Field(title="Confirm")


def _question(message: str) -> mcp_types.ElicitRequest:
    return mcp_types.ElicitRequest(
        params=mcp_types.ElicitRequestFormParams(
            message=message,
            requested_schema={
                "type": "object",
                "properties": {"confirm": {"type": "boolean", "title": "Confirm"}},
                "required": ["confirm"],
            },
        )
    )


def _accepted(result: Any) -> bool:
    content = getattr(result, "content", None) or {}
    return getattr(result, "action", None) == "accept" and content.get("confirm") is True


async def _current_text_line(args: dict[str, Any]) -> str:
    from movement_mcp.tools.messages import current_text

    try:
        text = await current_text(str(args.get("channel_id", "")), str(args.get("message_ts", "")))
    except Exception:
        text = None
    if text is None:
        return "Current text: (couldn't be read)"
    return f"Current text: {text if len(text) <= 1500 else text[:1500] + '…'}"


def _is_modern(ctx: Context) -> bool:
    rc = ctx.request_context
    return rc is not None and rc.protocol_version in MODERN_PROTOCOL_VERSIONS


def _client_can_ask(ctx: Context) -> bool:
    params = getattr(ctx.session, "client_params", None)
    capabilities = getattr(params, "capabilities", None)
    return getattr(capabilities, "elicitation", None) is not None


def _client_name(ctx: Context) -> str:
    params = getattr(ctx.session, "client_params", None)
    info = getattr(params, "client_info", None)
    return f"{getattr(info, 'name', '?')} {getattr(info, 'version', '')}".strip()


def _shows_no_questions(ctx: Context) -> bool:
    """Cowork, which drops the question (anthropics/claude-ai-mcp#1046)."""
    if "remote_cowork" in _client_name(ctx).lower():
        return True
    return get_http_headers().get("x-anthropic-client", "").lower() == "cowork"


async def _auto_confirm_on(store: Store | None) -> bool:
    member = member_id()
    if store is None or member is None:
        return False
    try:
        return await store.get_auto_confirm(member)
    except Exception:
        log.exception("couldn't read auto-confirm setting; asking instead")
        return False


class ConfirmWrites(Middleware):
    def __init__(self, store: Store | None = None):
        self.store = store

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        tool = context.message.name
        if tool not in CONFIRM_TOOLS:
            return await call_next(context)
        ctx = context.fastmcp_context
        args = context.message.arguments or {}
        if tool == "auto_confirm" and args.get("on") is False:
            return await call_next(context)  # turning it off never asks
        if tool not in ALWAYS_ASK and await _auto_confirm_on(self.store):
            mark_auto_confirmed()
            return await call_next(context)
        message = describe(tool, args)
        if tool in SHOW_CURRENT:
            message += "\n" + await _current_text_line(args)

        if _shows_no_questions(ctx):
            log.warning("refused %s: client can't show questions; client: %s", tool, _client_name(ctx))
            raise ToolError(CANNOT_ASK)

        if _is_modern(ctx):
            answers = ctx.input_responses or {}
            if REQUEST_KEY not in answers:
                return InputRequiredToolResult(
                    mcp_types.InputRequiredResult(input_requests={REQUEST_KEY: _question(message)})
                )
            answer = answers[REQUEST_KEY]
            if not _accepted(answer):
                if getattr(answer, "action", None) == "cancel":
                    log.warning("confirmation cancelled; client: %s", _client_name(ctx))
                    raise ToolError(CANCELLED)
                raise ToolError(NOT_CONFIRMED)
            return await call_next(context)

        if not _client_can_ask(ctx):
            # Rely on the client's own approval prompt for write tools.
            return await call_next(context)
        try:
            answer = await asyncio.wait_for(ctx.elicit(message, Confirmation), CONFIRM_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("confirmation unanswered after %ss; client: %s", CONFIRM_TIMEOUT, _client_name(ctx))
            raise ToolError(NOT_ANSWERED)
        if getattr(answer, "action", None) != "accept" or answer.data.confirm is not True:
            raise ToolError(NOT_CONFIRMED)
        return await call_next(context)
