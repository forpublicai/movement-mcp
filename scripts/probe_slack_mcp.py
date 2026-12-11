"""M0 probe: does Slack's MCP server accept our app's user token, and what labels do its tools carry?

Reads the token from SLACK_USER_TOKEN and never prints it.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

import httpx
from fastmcp import Client

SLACK_MCP_URL = "https://mcp.slack.com/mcp"


async def main() -> None:
    token = os.environ.get("SLACK_USER_TOKEN", "").strip()
    if not token:
        sys.exit("Set SLACK_USER_TOKEN first.")

    who = httpx.post(
        "https://slack.com/api/auth.test",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
    ).json()
    if not who.get("ok"):
        sys.exit(f"auth.test failed: {who.get('error')}")
    print(f"Token belongs to {who['user']} in {who['team']}\n")

    async with Client(SLACK_MCP_URL, auth=token) as slack:
        tools = await slack.list_tools()

    print(f"Slack's MCP server accepted the token and offers {len(tools)} tools:\n")
    for t in tools:
        labels = t.annotations.model_dump(exclude_none=True) if t.annotations else {}
        print(f"- {t.name}  {json.dumps(labels)}")


if __name__ == "__main__":
    asyncio.run(main())
