"""A read-only usage report, printed as plain text.

    python -m movement_mcp.report [--days 30] [--feedback 10]

Reads DATABASE_URL. Only the app can reach the production database, so run it from
the App Platform console (see README). It opens a read-only transaction and never
writes. Members appear only as counts: the log keeps hashed IDs, never names.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import Any

import asyncpg


async def gather(conn: asyncpg.Connection, days: int = 30, feedback: int = 10) -> dict[str, Any]:
    since = "now() - make_interval(days => $1)"
    async with conn.transaction(readonly=True):
        await conn.execute("SET LOCAL TIME ZONE 'UTC'")  # days are UTC days
        totals = await conn.fetchrow(
            f"SELECT count(*) AS calls, count(*) FILTER (WHERE NOT ok) AS errors,"
            f" count(*) FILTER (WHERE rate_limited) AS rate_limited,"
            f" count(DISTINCT member) AS members, min(at) AS first, max(at) AS last"
            f" FROM usage_log WHERE at >= {since}",
            days,
        )
        per_day = await conn.fetch(
            f"SELECT date_trunc('day', at)::date AS day, count(*) AS calls,"
            f" count(DISTINCT member) AS members, count(*) FILTER (WHERE NOT ok) AS errors,"
            f" count(*) FILTER (WHERE rate_limited) AS rate_limited"
            f" FROM usage_log WHERE at >= {since} GROUP BY 1 ORDER BY 1",
            days,
        )
        active = await conn.fetchrow(
            "SELECT count(DISTINCT member) FILTER (WHERE at >= now() - interval '1 day') AS d1,"
            " count(DISTINCT member) FILTER (WHERE at >= now() - interval '7 days') AS d7,"
            " count(DISTINCT member) FILTER (WHERE at >= now() - interval '30 days') AS d30,"
            " count(DISTINCT member) AS ever FROM usage_log"
        )
        tools = await conn.fetch(
            f"SELECT tool, count(*) AS calls, count(DISTINCT member) AS members,"
            f" count(*) FILTER (WHERE NOT ok) AS errors,"
            f" percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)::int AS median_ms"
            f" FROM usage_log WHERE at >= {since} GROUP BY tool ORDER BY calls DESC, tool",
            days,
        )
        errors = await conn.fetch(
            f"SELECT tool, coalesce(error, '?') AS error, count(*) AS calls, max(at) AS last"
            f" FROM usage_log WHERE at >= {since} AND NOT ok"
            f" GROUP BY 1, 2 ORDER BY calls DESC, last DESC LIMIT 20",
            days,
        )
        rate_limits = await conn.fetch(
            f"SELECT tool, count(*) AS calls, max(at) AS last FROM usage_log"
            f" WHERE at >= {since} AND rate_limited GROUP BY tool ORDER BY calls DESC",
            days,
        )
        notes = await conn.fetch(
            "SELECT at, text FROM feedback ORDER BY at DESC LIMIT $1", feedback
        )
    return {
        "days": days,
        "totals": dict(totals),
        "per_day": [dict(r) for r in per_day],
        "active": dict(active),
        "tools": [dict(r) for r in tools],
        "errors": [dict(r) for r in errors],
        "rate_limits": [dict(r) for r in rate_limits],
        "feedback": [dict(r) for r in notes],
    }


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "  (none)"
    cells = [[str(c) for c in headers]] + [["" if c is None else str(c) for c in r] for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(headers))]
    lines = ["  " + "  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in cells]
    lines.insert(1, "  " + "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def _when(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def render(data: dict[str, Any]) -> str:
    t, a = data["totals"], data["active"]
    out = [
        f"Usage report, last {data['days']} days",
        "",
        f"Calls: {t['calls']}  errors: {t['errors']}  rate-limited: {t['rate_limited']}"
        f"  members: {t['members']}",
        f"First call: {_when(t['first'])}  last call: {_when(t['last'])} (UTC)",
        "",
        "Active members (count only)",
        f"  last day: {a['d1']}  last 7 days: {a['d7']}  last 30 days: {a['d30']}"
        f"  ever: {a['ever']}",
        "",
        "Calls per day",
        _table(
            ["day", "calls", "members", "errors", "rate-limited"],
            [[r["day"], r["calls"], r["members"], r["errors"], r["rate_limited"]]
             for r in data["per_day"]],
        ),
        "",
        "Top tools",
        _table(
            ["tool", "calls", "members", "errors", "median ms"],
            [[r["tool"], r["calls"], r["members"], r["errors"], r["median_ms"]]
             for r in data["tools"]],
        ),
        "",
        "Errors",
        _table(
            ["tool", "error", "calls", "last"],
            [[r["tool"], r["error"], r["calls"], _when(r["last"])] for r in data["errors"]],
        ),
        "",
        "Rate-limit hits",
        _table(
            ["tool", "calls", "last"],
            [[r["tool"], r["calls"], _when(r["last"])] for r in data["rate_limits"]],
        ),
        "",
        "Recent feedback",
    ]
    if data["feedback"]:
        for r in data["feedback"]:
            text = " ".join(r["text"].split())
            out.append(f"  {_when(r['at'])}  {text[:300]}{'...' if len(text) > 300 else ''}")
    else:
        out.append("  (none)")
    return "\n".join(out) + "\n"


async def run(url: str, days: int, feedback: int) -> str:
    conn = await asyncpg.connect(url)
    try:
        return render(await gather(conn, days, feedback))
    finally:
        await conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print a read-only usage report.")
    parser.add_argument("--days", type=int, default=30, help="window in days (default 30)")
    parser.add_argument("--feedback", type=int, default=10, help="feedback notes to show")
    args = parser.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set.", file=sys.stderr)
        return 2
    sys.stdout.write(asyncio.run(run(url, args.days, args.feedback)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
