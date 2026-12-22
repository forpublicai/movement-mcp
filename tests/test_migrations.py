"""Migrations build today's schema on a fresh database and leave the live one as it is."""

import asyncio
import os

import asyncpg
import pytest

from movement_mcp.migrations import MIGRATIONS, migrate

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to run")

# The schema exactly as usage.py created it before migrations existed.
PRE_MIGRATIONS_SCHEMA = """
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
"""

COLUMNS = """
SELECT c.table_name, c.column_name, c.data_type, c.is_nullable, c.column_default,
       k.constraint_name IS NOT NULL AS in_primary_key
FROM information_schema.columns c
LEFT JOIN information_schema.key_column_usage k
  ON k.table_schema = c.table_schema AND k.table_name = c.table_name
 AND k.column_name = c.column_name
WHERE c.table_schema = $1 AND c.table_name IN ('usage_log', 'feedback', 'member_settings')
ORDER BY c.table_name, c.ordinal_position
"""


async def _fresh_schema(name: str) -> asyncpg.Connection:
    """A connection whose tables all live in a new, empty Postgres schema."""
    conn = await asyncpg.connect(DB)
    await conn.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE; CREATE SCHEMA {name}")
    await conn.execute(f"SET search_path TO {name}")
    return conn


def test_migrations_are_numbered_in_order():
    numbers = [n for n, _, _ in MIGRATIONS]
    assert numbers == list(range(1, len(numbers) + 1))


def test_fresh_database_gets_exactly_the_old_tables():
    async def run():
        old = await _fresh_schema("mig_old")
        await old.execute(PRE_MIGRATIONS_SCHEMA)
        before = [tuple(r) for r in await old.fetch(COLUMNS, "mig_old")]
        await old.close()

        new = await _fresh_schema("mig_new")
        applied = await migrate(new)
        after = [tuple(r) for r in await new.fetch(COLUMNS, "mig_new")]
        again = await migrate(new)
        await new.close()
        return before, after, applied, again

    before, after, applied, again = asyncio.run(run())
    assert len(before) == 14  # the check sees all three tables
    assert sum(r[-1] for r in before) == 1  # and member_settings' primary key
    assert after == before
    assert applied == [n for n, _, _ in MIGRATIONS]
    assert again == []


def test_live_database_keeps_its_rows_and_records_001():
    async def run():
        conn = await _fresh_schema("mig_live")
        await conn.execute(PRE_MIGRATIONS_SCHEMA)
        await conn.execute(
            "INSERT INTO usage_log (member, tool, shape, latency_ms, ok)"
            " VALUES ('m', 'whoami', '{}', 3, true)"
        )
        applied = await migrate(conn)
        rows = await conn.fetchval("SELECT count(*) FROM usage_log")
        recorded = [r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")]
        await conn.close()
        return applied, rows, recorded

    applied, rows, recorded = asyncio.run(run())
    assert 1 in applied and 1 in recorded
    assert rows == 1


def test_a_failing_migration_applies_nothing(monkeypatch):
    import movement_mcp.migrations as m

    monkeypatch.setattr(
        m, "MIGRATIONS", MIGRATIONS + [(len(MIGRATIONS) + 1, "broken", "CREATE TABLE x (; ")]
    )

    async def run():
        conn = await _fresh_schema("mig_fail")
        with pytest.raises(asyncpg.PostgresSyntaxError):
            await m.migrate(conn)
        tables = await conn.fetchval(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'mig_fail'"
        )
        await conn.close()
        return tables

    assert asyncio.run(run()) == 0


def test_server_startup_applies_migrations(monkeypatch):
    from cryptography.fernet import Fernet
    from fastmcp import Client

    async def fresh_database() -> str:
        conn = await asyncpg.connect(DB)
        await conn.execute("DROP DATABASE IF EXISTS mig_startup")
        await conn.execute("CREATE DATABASE mig_startup")
        await conn.close()
        return DB.rsplit("/", 1)[0] + "/mig_startup"

    url = asyncio.run(fresh_database())
    for name, value in {
        "SLACK_CLIENT_ID": "123.456",
        "SLACK_CLIENT_SECRET": "test-secret",
        "BASE_URL": "https://example.test",
        "JWT_SIGNING_KEY": "test-signing-key-long-enough",
        "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "DATABASE_URL": url,
    }.items():
        monkeypatch.setenv(name, value)
    from movement_mcp.server import build

    async def run():
        async with Client(build()):
            conn = await asyncpg.connect(url)
            rows = await conn.fetch("SELECT version FROM schema_migrations")
            await conn.close()
            return [r["version"] for r in rows]

    assert asyncio.run(run()) == [n for n, _, _ in MIGRATIONS]
