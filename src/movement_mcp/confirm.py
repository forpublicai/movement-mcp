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
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

import mcp.types as mcp_types
from fastmcp.exceptions import ToolError
from fastmcp.server.context import Context
from fastmcp.server.middleware import Middleware, MiddlewareContext
from fastmcp.tools.base import InputRequiredToolResult
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

CONFIRM_TOOLS = frozenset(
    {"slack_send_message", "slack_add_reaction", "slack_edit_message", "slack_delete_message"}
)
# Tools whose question also shows the message's current text.
SHOW_CURRENT = frozenset({"slack_edit_message", "slack_delete_message"})
REQUEST_KEY = "confirm"
NOT_CONFIRMED = "Not sent: the member didn't confirm."


def describe(tool: str, args: dict[str, Any]) -> str:
    """The question shown to the member: what will happen, with every argument."""
    action = {
        "slack_send_message": "Post this message in Slack as you?",
        "slack_add_reaction": "Add this reaction in Slack as you?",
        "slack_edit_message": "Edit this message of yours in Slack?",
        "slack_delete_message": "Delete this message of yours in Slack? This can't be undone.",
    }.get(tool, f"Run {tool} in Slack as you?")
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


class ConfirmWrites(Middleware):
    async def on_call_tool(self, context: MiddlewareContext, call_next):
        tool = context.message.name
        if tool not in CONFIRM_TOOLS:
            return await call_next(context)
        ctx = context.fastmcp_context
        args = context.message.arguments or {}
        message = describe(tool, args)
        if tool in SHOW_CURRENT:
            message += "\n" + await _current_text_line(args)

        if _is_modern(ctx):
            answers = ctx.input_responses or {}
            if REQUEST_KEY not in answers:
                return InputRequiredToolResult(
                    mcp_types.InputRequiredResult(input_requests={REQUEST_KEY: _question(message)})
                )
            if not _accepted(answers[REQUEST_KEY]):
                raise ToolError(NOT_CONFIRMED)
            return await call_next(context)

        if not _client_can_ask(ctx):
            # Rely on the client's own approval prompt for write tools.
            return await call_next(context)
        answer = await ctx.elicit(message, Confirmation)
        if getattr(answer, "action", None) != "accept" or answer.data.confirm is not True:
            raise ToolError(NOT_CONFIRMED)
        return await call_next(context)
