"""The usage log keeps the shape of calls, never their content."""

import asyncio
import os

import asyncpg
import pytest
from fastmcp import Client, FastMCP

from movement_mcp.usage import Store, UsageLog, register, request_shape

DB = os.environ.get("TEST_DATABASE_URL")


def test_shape_keeps_channel_and_limit_but_not_text():
    shape = request_shape(
        {"query": "secret plans", "channel_id": "C123", "limit": 20, "cursor": "abc"}
    )
    assert shape["args"] == ["channel_id", "cursor", "limit", "query"]
    assert shape["limit"] == 20 and shape["cursor"] is True
    assert "secret plans" not in str(shape)
    # Channel IDs are hashed: private channels and DMs can't be told apart by ID.
    assert "C123" not in str(shape) and len(shape["channel_id"]) == 16
    assert request_shape({"channel_id": "C123"})["channel_id"] == shape["channel_id"]
    assert "U999" not in str(request_shape({"channel_id": "U999"}))


@pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to run")
def test_calls_and_feedback_are_recorded():
    async def run():
        conn = await asyncpg.connect(DB)
        await conn.execute("DROP TABLE IF EXISTS usage_log; DROP TABLE IF EXISTS feedback")
        await conn.close()

        store = Store(DB)
        server = FastMCP("usage")
        server.add_middleware(UsageLog(store))
        register(server, store)

        @server.tool
        def slack_search_public(query: str, limit: int = 10) -> str:
            return "results"

        async with Client(server) as c:
            await c.call_tool("slack_search_public", {"query": "secret plans", "limit": 5})
            await c.call_tool("feedback", {"text": "couldn't find the grant doc"})

        conn = await asyncpg.connect(DB)
        calls = await conn.fetch("SELECT tool, shape::text AS shape, ok FROM usage_log ORDER BY at")
        notes = await conn.fetch("SELECT text FROM feedback")
        await conn.close()
        return calls, notes

    calls, notes = asyncio.run(run())
    assert [c["tool"] for c in calls] == ["slack_search_public", "feedback"]
    assert all(c["ok"] for c in calls)
    assert '"limit": 5' in calls[0]["shape"] and "secret plans" not in calls[0]["shape"]
    assert [n["text"] for n in notes] == ["couldn't find the grant doc"]
