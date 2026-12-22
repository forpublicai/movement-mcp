import asyncio

from fastmcp import Client, FastMCP

from movement_mcp.tools import about


def test_tour_lists_only_tools_that_exist():
    server = FastMCP("about")
    about.register(server)

    @server.tool
    def slack_search_public(query: str) -> str:
        return ""

    @server.tool
    def slack_send_message(channel_id: str, message: str) -> str:
        return ""

    async def run():
        async with Client(server) as c:
            return (await c.call_tool("what_can_you_do", {})).data

    tour = asyncio.run(run())
    listed = {t for g in tour["tools"] for t in g["tools"]}
    assert listed == {"what_can_you_do", "slack_search_public", "slack_send_message"}
    posting = next(g for g in tour["tools"] if g["group"].startswith("Post"))
    assert "asks you first" in posting["group"]
    assert any("confirm" in line for line in tour["limits"])


def test_unknown_tools_still_appear_under_other():
    tour = about.overview(["whoami", "slack_new_thing"])
    assert {"group": "Other", "tools": ["slack_new_thing"]} in tour["tools"]
