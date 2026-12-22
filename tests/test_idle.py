"""Sign-ins unused for 90 days are ended; used ones are kept."""

import asyncio
import os
import time
from types import SimpleNamespace

import asyncpg
import pytest
from cryptography.fernet import Fernet
from fastmcp import Client, FastMCP
from fastmcp.server.auth.oauth_proxy.models import UpstreamTokenSet

from movement_mcp.idle import GrantSeen, sweep
from movement_mcp.usage import Store

from conftest import fresh_database

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to run")


@pytest.fixture
def auth(monkeypatch):
    """A real OAuthProxy on a fresh database, as in production."""
    url = fresh_database("idle_test")
    for name, value in {
        "SLACK_CLIENT_ID": "123.456",
        "SLACK_CLIENT_SECRET": "test-secret",
        "BASE_URL": "https://example.test",
        "JWT_SIGNING_KEY": "test-signing-key-long-enough",
        "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "DATABASE_URL": url,
    }.items():
        monkeypatch.setenv(name, value)
    from movement_mcp.auth.slack import slack_auth_from_env

    proxy = slack_auth_from_env()
    proxy.test_url = url
    return proxy


async def _sign_in(auth, grant: str, slack_token: str, slack_user: str | None = None) -> None:
    await auth._upstream_token_store.put(
        key=grant,
        value=UpstreamTokenSet(
            upstream_token_id=grant,
            access_token=slack_token,
            refresh_token=None,
            refresh_token_expires_at=None,
            expires_at=time.time() + 3600,
            token_type="Bearer",
            scope="search:read.public",
            client_id="client",
            created_at=time.time(),
            raw_token_data={"user_id": slack_user} if slack_user else {},
        ),
        ttl=365 * 24 * 3600,
    )


async def _age(pool, grant: str, days: int) -> None:
    await pool.execute(
        "UPDATE grant_seen SET last_seen = now() - make_interval(days => $2) WHERE grant_id = $1",
        grant,
        days,
    )


def test_a_grant_idle_for_90_days_is_ended(auth):
    revoked = []

    async def revoke(token):
        revoked.append(token)

    async def run():
        store = Store(auth.test_url)
        pool = await store._get_pool()
        await _sign_in(auth, "grant-idle", "xoxp-idle")
        await _sign_in(auth, "grant-recent", "xoxp-recent")
        # The first sweep finds both sign-ins and starts their clocks.
        first = await sweep(auth, store, revoke=revoke)
        await _age(pool, "grant-idle", 91)
        await _age(pool, "grant-recent", 89)
        second = await sweep(auth, store, revoke=revoke)
        idle_left = await auth._upstream_token_store.get(key="grant-idle")
        recent_left = await auth._upstream_token_store.get(key="grant-recent")
        tracked = [r["grant_id"] for r in await pool.fetch("SELECT grant_id FROM grant_seen")]
        await pool.close()
        return first, second, idle_left, recent_left, tracked

    first, second, idle_left, recent_left, tracked = asyncio.run(run())
    assert first == 0
    assert second == 1
    assert revoked == ["xoxp-idle"]
    assert idle_left is None  # the stored Slack token is gone
    assert recent_left is not None and recent_left.access_token == "xoxp-recent"
    assert tracked == ["grant-recent"]


def test_a_call_resets_the_clock(auth):
    """GrantSeen, as middleware on a real call, records the grant's use."""

    class Mappings:
        async def get(self, key):
            return SimpleNamespace(upstream_token_id="grant-used") if key == "jti-1" else None

    fake_auth = SimpleNamespace(
        jwt_issuer=SimpleNamespace(verify_token=lambda bearer: {"jti": "jti-1"}),
        _jti_mapping_store=Mappings(),
    )

    async def run():
        store = Store(auth.test_url)
        pool = await store._get_pool()
        await _sign_in(auth, "grant-used", "xoxp-used")
        await sweep(auth, store, revoke=_no_revoke)
        await _age(pool, "grant-used", 91)

        seen = GrantSeen(fake_auth, store)
        seen._bearer = lambda: "our-jwt"
        server = FastMCP("idle")
        server.add_middleware(seen)

        @server.tool
        def whoami() -> str:
            return "you"

        async with Client(server) as c:
            await c.call_tool("whoami", {})
        ended = await sweep(auth, store, revoke=_no_revoke)
        left = await auth._upstream_token_store.get(key="grant-used")
        await pool.close()
        return ended, left

    ended, left = asyncio.run(run())
    assert ended == 0
    assert left is not None


async def _no_revoke(token):
    pass


def test_a_failed_slack_revoke_still_deletes_our_copy(auth):
    async def failing_revoke(token):
        raise RuntimeError("Slack is down")

    async def run():
        store = Store(auth.test_url)
        pool = await store._get_pool()
        await _sign_in(auth, "grant-idle", "xoxp-idle")
        await sweep(auth, store, revoke=failing_revoke)
        await _age(pool, "grant-idle", 91)
        ended = await sweep(auth, store, revoke=failing_revoke)
        left = await auth._upstream_token_store.get(key="grant-idle")
        await pool.close()
        return ended, left

    ended, left = asyncio.run(run())
    assert ended == 1 and left is None


def test_settings_go_with_a_members_last_sign_in(auth):
    """U_A has a second sign-in still in use, so keeps settings; U_B had one, so loses them."""

    class Mappings:
        async def get(self, key):
            return SimpleNamespace(upstream_token_id=key.removeprefix("jti-"))

    fake_auth = SimpleNamespace(
        jwt_issuer=SimpleNamespace(verify_token=lambda bearer: {"jti": "jti-" + bearer}),
        _jti_mapping_store=Mappings(),
    )

    async def run():
        store = Store(auth.test_url)
        pool = await store._get_pool()
        await _sign_in(auth, "a-claude", "xoxp-a1")
        await _sign_in(auth, "a-chatgpt", "xoxp-a2")
        await _sign_in(auth, "b-only", "xoxp-b", slack_user="U_B")  # never seen
        seen = GrantSeen(fake_auth, store)
        await seen.record("a-claude", "U_A")
        await seen.record("a-chatgpt", "U_A")
        await sweep(auth, store, revoke=_no_revoke)
        await store.set_auto_confirm("U_A", True)
        await store.set_auto_confirm("U_B", True)
        await _age(pool, "a-chatgpt", 91)
        await _age(pool, "b-only", 91)
        ended = await sweep(auth, store, revoke=_no_revoke)
        settings = {r["member"] for r in await pool.fetch("SELECT member FROM member_settings")}
        await pool.close()
        return ended, settings

    ended, settings = asyncio.run(run())
    assert ended == 2
    assert settings == {"U_A"}
