"""The Public AI Movement MCP server."""

from __future__ import annotations

import os

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from movement_mcp.auth.slack import slack_auth_from_env
from movement_mcp.tools import account

INSTRUCTIONS = """\
Public AI's Slack workspace (pubai), as the signed-in member.
Use whoami to see who you are signed in as."""


def build() -> FastMCP:
    mcp = FastMCP(
        "Public AI Movement", instructions=INSTRUCTIONS, auth=slack_auth_from_env()
    )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    account.register(mcp)
    return mcp


def main() -> None:
    build().run(
        transport="http",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
    )


if __name__ == "__main__":
    main()
