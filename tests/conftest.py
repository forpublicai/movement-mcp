import asyncio
import os

import asyncpg

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def fresh_database(name: str) -> str:
    """An empty database next to TEST_DATABASE_URL's; returns its URL."""

    async def make() -> None:
        conn = await asyncpg.connect(TEST_DATABASE_URL)
        await conn.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        await conn.execute(f"CREATE DATABASE {name}")
        await conn.close()

    asyncio.run(make())
    return TEST_DATABASE_URL.rsplit("/", 1)[0] + "/" + name
