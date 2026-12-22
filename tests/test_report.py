"""The usage report counts calls, members, tools, errors and rate limits, read-only."""

import asyncio
import os
import subprocess
import sys

import asyncpg
import pytest

from movement_mcp.report import gather
from movement_mcp.usage import Store

from conftest import fresh_database

DB = os.environ.get("TEST_DATABASE_URL")

ROWS = [
    # days ago, member hash, tool, ok, error, rate_limited
    (0, "aaaa1111", "slack_search_public", True, None, False),
    (0, "aaaa1111", "slack_read_channel", True, None, False),
    (0, "bbbb2222", "slack_search_public", False, "ToolError", True),
    (3, "bbbb2222", "slack_search_public", True, None, False),
    (10, "cccc3333", "whoami", True, None, False),
    (45, "dddd4444", "whoami", True, None, False),  # outside the 30-day window
]


@pytest.fixture(scope="module")
def db():
    if not DB:
        pytest.skip("set TEST_DATABASE_URL to run")
    url = fresh_database("report_test")

    async def fill():
        store = Store(url)
        await store.open()
        await store._pool.close()
        conn = await asyncpg.connect(url)
        for ago, member, tool, ok, error, limited in ROWS:
            await conn.execute(
                "INSERT INTO usage_log (at, member, tool, shape, latency_ms, ok, error, rate_limited)"
                " VALUES (now() - make_interval(days => $1), $2, $3, '{}', 40, $4, $5, $6)",
                ago, member, tool, ok, error, limited,
            )
        await conn.execute("INSERT INTO feedback (member, text) VALUES ('aaaa1111', 'needs DMs')")
        await conn.close()

    asyncio.run(fill())
    return url


def test_numbers(db):
    async def run():
        conn = await asyncpg.connect(db)
        data = await gather(conn, days=30)
        await conn.close()
        return data

    data = asyncio.run(run())
    assert data["totals"]["calls"] == 5
    assert data["totals"]["errors"] == 1 and data["totals"]["rate_limited"] == 1
    assert data["active"] == {"d1": 2, "d7": 2, "d30": 3, "ever": 4}
    assert [(t["tool"], t["calls"]) for t in data["tools"]] == [
        ("slack_search_public", 3), ("slack_read_channel", 1), ("whoami", 1)
    ]
    assert [(e["tool"], e["error"]) for e in data["errors"]] == [("slack_search_public", "ToolError")]
    assert [r["tool"] for r in data["rate_limits"]] == ["slack_search_public"]
    assert sum(d["calls"] for d in data["per_day"]) == 5 and len(data["per_day"]) == 3
    assert [f["text"] for f in data["feedback"]] == ["needs DMs"]


def test_runs_as_a_module_and_shows_no_member_ids(db):
    result = subprocess.run(
        [sys.executable, "-m", "movement_mcp.report", "--days", "30"],
        env={**os.environ, "DATABASE_URL": db},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "Top tools" in result.stdout and "slack_search_public" in result.stdout
    assert "needs DMs" in result.stdout
    for _, member, *_ in ROWS:
        assert member not in result.stdout


def test_without_database_url_it_says_so():
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    result = subprocess.run(
        [sys.executable, "-m", "movement_mcp.report"], env=env, capture_output=True, text=True
    )
    assert result.returncode == 2 and "DATABASE_URL" in result.stderr
