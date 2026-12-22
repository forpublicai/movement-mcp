"""Database migrations: an ordered list of SQL steps, applied once each at startup.

Each migration has a number and SQL. `migrate` runs the ones a database hasn't had
yet, in order, in one transaction, and records them in `schema_migrations`. Running
it again does nothing. To change the schema, append a migration; never edit one
that has shipped.

Migration 001 is the schema from before migrations existed, written with IF NOT
EXISTS so a database that already has those tables just records it as applied.

Sign-ins are not here: FastMCP's key-value store creates and owns `oauth_store`.
"""

from __future__ import annotations

import asyncpg

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "usage log, feedback, member settings",
        """
        CREATE TABLE IF NOT EXISTS usage_log (
            at          timestamptz NOT NULL DEFAULT now(),
            member      text NOT NULL,
            tool        text NOT NULL,
            shape       jsonb NOT NULL,
            latency_ms  integer NOT NULL,
            ok          boolean NOT NULL,
            error       text,
            rate_limited boolean NOT NULL DEFAULT false
        );
        CREATE TABLE IF NOT EXISTS feedback (
            at      timestamptz NOT NULL DEFAULT now(),
            member  text NOT NULL,
            text    text NOT NULL
        );
        CREATE TABLE IF NOT EXISTS member_settings (
            member        text PRIMARY KEY,
            auto_confirm  boolean NOT NULL DEFAULT false,
            updated_at    timestamptz NOT NULL DEFAULT now()
        );
        """,
    ),
    (
        2,
        "last use of each sign-in",
        # One row per grant (a member's sign-in from one AI app), keyed by
        # OAuthProxy's upstream token ID. member is the Slack user ID, as in
        # member_settings, so ending a member's last grant can delete their settings.
        """
        CREATE TABLE grant_seen (
            grant_id    text PRIMARY KEY,
            member      text,
            last_seen   timestamptz NOT NULL DEFAULT now()
        );
        """,
    ),
]

# Any constant works; it only has to be the same in every instance of the app,
# so two instances starting at once take turns instead of both migrating.
_LOCK_KEY = 0x6D6D6967  # "mmig"


async def migrate(conn: asyncpg.Connection) -> list[int]:
    """Apply pending migrations. Returns the numbers applied (empty if none)."""
    numbers = [n for n, _, _ in MIGRATIONS]
    assert numbers == sorted(set(numbers)), "migration numbers must be unique and ascending"
    applied: list[int] = []
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK_KEY)
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version integer PRIMARY KEY,"
            " name text NOT NULL,"
            " applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
        for number, name, sql in MIGRATIONS:
            if number in done:
                continue
            await conn.execute(sql)
            await conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES ($1, $2)", number, name
            )
            applied.append(number)
    return applied
