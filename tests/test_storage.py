"""Sign-in storage in Postgres. Runs only when TEST_DATABASE_URL points at a disposable database."""

import asyncio
import os

import asyncpg
import pytest
from cryptography.fernet import Fernet

from movement_mcp.auth.slack import _storage_from_env

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to run")


def test_tokens_round_trip_and_are_encrypted_at_rest(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB)
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    secret = "xoxp-not-a-real-token-12345"

    async def run():
        store = _storage_from_env()
        await store.put(key="member", value={"token": secret}, collection="tokens")
        back = await store.get(key="member", collection="tokens")
        conn = await asyncpg.connect(DB)
        raw = await conn.fetch("SELECT * FROM oauth_store")
        await conn.close()
        return back, " ".join(str(dict(r)) for r in raw)

    back, raw = asyncio.run(run())
    assert back == {"token": secret}
    assert "member" in raw  # the row is there...
    assert secret not in raw  # ...but the token isn't readable in it
