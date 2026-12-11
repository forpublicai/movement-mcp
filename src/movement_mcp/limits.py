"""Keep one member's agent from using up the workspace's Slack search allowance.

Slack allows about 10 searches a minute for the whole workspace, shared by every
member, plus 10 a minute per member. We cap each member below that, and turn Slack's
own rate-limit replies into a message an agent can act on.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware, MiddlewareContext

SEARCHES_PER_MINUTE = 5
SLOW_DOWN = (
    "Slack's search limit for Public AI was reached. Wait a minute before searching "
    "again, or read the channels you already know with slack_read_channel."
)


def _is_search(tool: str) -> bool:
    return tool.startswith("slack_search_")


def _looks_rate_limited(text: str) -> bool:
    text = text.lower()
    return "ratelimited" in text or "rate limit" in text or "429" in text


class SearchLimit(Middleware):
    def __init__(self, per_minute: int = SEARCHES_PER_MINUTE):
        self.per_minute = per_minute
        self._calls: defaultdict[str, deque[float]] = defaultdict(deque)

    def _allow(self, member: str) -> bool:
        now = time.monotonic()
        calls = self._calls[member]
        while calls and now - calls[0] > 60:
            calls.popleft()
        if len(calls) >= self.per_minute:
            return False
        calls.append(now)
        return True

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        tool = context.message.name
        if _is_search(tool):
            token = get_access_token()
            member = token.subject if token and token.subject else "unknown"
            if not self._allow(member):
                raise ToolError(
                    f"You've made {self.per_minute} searches in the last minute, the "
                    "most this server allows per member. " + SLOW_DOWN
                )
        try:
            result = await call_next(context)
        except Exception as e:
            if _looks_rate_limited(str(e)):
                raise ToolError(SLOW_DOWN) from e
            raise
        if getattr(result, "is_error", False) or getattr(result, "isError", False):
            text = " ".join(getattr(c, "text", "") for c in result.content or [])
            if _looks_rate_limited(text):
                raise ToolError(SLOW_DOWN)
        return result
