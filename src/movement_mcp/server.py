"""The Public AI Movement MCP server."""

from __future__ import annotations

import asyncio
import contextlib
import os

from fastmcp import FastMCP
from fastmcp.server.lifespan import lifespan
from fastmcp.server.middleware.response_limiting import ResponseLimitingMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from movement_mcp.auth.slack import slack_auth_from_env
from movement_mcp.confirm import ConfirmWrites
from movement_mcp.limits import SearchLimit
from movement_mcp.slack_proxy import slack_tools
from movement_mcp import channel_map, home, idle, usage
from movement_mcp.tools import about, account, auto_confirm, conversations, disconnect, messages
from movement_mcp.usage import Store, UsageLog

INSTRUCTIONS = """\
Public AI's Slack workspace (pubai), as the signed-in member: you see what they can see.
When the member seems new to this server, or asks what it can do, call what_can_you_do
and give them a short tour in your own words: what they can ask, and its limits.
For questions about a project, chapter, topic or event, call find_channels first to get
its channels instead of guessing names.
Search with slack_search_public, then read channels and threads with slack_read_channel
and slack_read_thread. Slack allows only a few searches a minute for the whole workspace,
so prefer one well-filtered search over many broad ones, and read channels directly when
you know them. Posting, scheduling, uploading, reacting, and editing or deleting the
member's own messages (slack_edit_message, slack_delete_message) ask the member to
confirm first. A member can turn that question off for themselves with auto_confirm
(off by default; turning it on asks them, turning it off doesn't); deleting still asks.
Only turn it on when the member asks you to.
To message one or several people together, get a DM or group DM with slack_open_conversation
(user IDs from slack_search_users), then post there with slack_send_message.
If something can't be done, tell the maintainers with feedback. Use whoami to see who you are signed in as."""


def build() -> FastMCP:
    auth = slack_auth_from_env()
    store = Store(os.environ.get("DATABASE_URL"))

    @lifespan
    async def startup(server: FastMCP):
        # Migrations run before the server takes traffic; a failure stops startup.
        await store.open()
        sweeper = asyncio.create_task(idle.sweep_daily(auth, store)) if store.url else None
        try:
            yield {}
        finally:
            if sweeper:
                sweeper.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sweeper

    mcp = FastMCP(
        "Public AI Movement",
        instructions=INSTRUCTIONS,
        auth=auth,
        lifespan=startup,
        website_url="https://mcp.publicai.network",
        icons=home.server_icons(),
    )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    home.register(mcp)
    account.register(mcp)
    auto_confirm.register(mcp, store)
    about.register(mcp)
    channel_map.register(mcp)
    usage.register(mcp, store)
    disconnect.register(mcp, auth, store)
    messages.register(mcp)
    conversations.register(mcp)
    mcp.add_provider(slack_tools())
    mcp.add_middleware(UsageLog(store))
    mcp.add_middleware(idle.GrantSeen(auth, store))
    mcp.add_middleware(ConfirmWrites(store))
    mcp.add_middleware(SearchLimit())
    # About 20k tokens: under Claude Code's ~25k-token cap per tool result. Slack's own
    # tools take limit and cursor arguments for paging; this is the safety net.
    mcp.add_middleware(
        ResponseLimitingMiddleware(
            max_size=80_000,
            truncation_suffix="\n\n[Truncated: ask for fewer results or the next page.]",
        )
    )
    return mcp


def main() -> None:
    build().run(
        transport="http",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
    )


if __name__ == "__main__":
    main()
