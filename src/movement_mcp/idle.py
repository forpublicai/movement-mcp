"""End sign-ins nobody has used for 90 days (the plan's least-data promise).

A grant is one member's sign-in from one AI app: OAuthProxy keeps their encrypted
Slack token under it. `GrantSeen` records when each grant last made a call, at most
once an hour per grant. Once a day `sweep` revokes the Slack token of every grant
idle for 90 days and ends the grant the way `disconnect` does; when it was the
member's last tracked grant, their settings go too.

Grants that exist but have never been seen (sign-ins from before this ran, or a
sign-in never used) start their 90 days when the sweep first finds them. Finding
them reads the keys of OAuthProxy's upstream-token collection straight from
`oauth_store`; test_idle pins that layout.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Awaitable, Callable

import asyncpg
from fastmcp.server.auth import OAuthProxy
from fastmcp.server.dependencies import get_access_token, get_http_headers
from fastmcp.server.middleware import Middleware, MiddlewareContext

from movement_mcp.tools.disconnect import end_grant, revoke_at_slack
from movement_mcp.usage import Store

log = logging.getLogger("movement_mcp.idle")

IDLE_AFTER = timedelta(days=90)
SWEEP_EVERY_SECONDS = 24 * 60 * 60
WRITE_EVERY_SECONDS = 60 * 60
# Where OAuthProxy keeps upstream (Slack) tokens: table oauth_store (auth/slack.py),
# collection set in OAuthProxy.__init__.
OAUTH_TABLE = "oauth_store"
UPSTREAM_COLLECTION = "mcp-upstream-tokens"


class GrantSeen(Middleware):
    """Records the last use of the calling member's grant."""

    def __init__(self, auth: OAuthProxy, store: Store):
        self.auth = auth
        self.store = store
        self._grant_by_jti: dict[str, str] = {}
        self._written: dict[str, float] = {}

    def _bearer(self) -> str | None:
        header = get_http_headers(include={"authorization"}).get("authorization", "")
        return header[7:] if header.lower().startswith("bearer ") else None

    async def _grant(self, bearer: str) -> str | None:
        jti = self.auth.jwt_issuer.verify_token(bearer)["jti"]
        if jti not in self._grant_by_jti:
            mapping = await self.auth._jti_mapping_store.get(key=jti)
            if mapping is None:
                return None
            if len(self._grant_by_jti) > 10_000:
                self._grant_by_jti.clear()
            self._grant_by_jti[jti] = mapping.upstream_token_id
        return self._grant_by_jti[jti]

    async def record(self, bearer: str, member: str | None) -> None:
        grant = await self._grant(bearer)
        if grant is None:
            return
        now = time.monotonic()
        if now - self._written.get(grant, -WRITE_EVERY_SECONDS) < WRITE_EVERY_SECONDS:
            return
        pool = await self.store._get_pool()
        if pool is None:
            return
        await pool.execute(
            "INSERT INTO grant_seen (grant_id, member) VALUES ($1, $2)"
            " ON CONFLICT (grant_id) DO UPDATE"
            " SET last_seen = now(), member = coalesce($2, grant_seen.member)",
            grant,
            member,
        )
        self._written[grant] = now

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        try:
            return await call_next(context)
        finally:
            try:
                bearer = self._bearer()
                if bearer:
                    token = get_access_token()
                    await self.record(bearer, (token.subject if token else None) or None)
            except Exception:
                log.exception("recording grant use failed")


async def sweep(
    auth: OAuthProxy,
    store: Store,
    idle_after: timedelta = IDLE_AFTER,
    revoke: Callable[[str], Awaitable[None]] = revoke_at_slack,
) -> int:
    """End every grant idle for `idle_after`. Returns how many were ended."""
    pool = await store._get_pool()
    if pool is None:
        return 0
    async with pool.acquire() as conn:
        try:
            live = await conn.fetch(
                f"SELECT key FROM {OAUTH_TABLE} WHERE collection = $1"
                " AND (expires_at IS NULL OR expires_at > now())",
                UPSTREAM_COLLECTION,
            )
        except asyncpg.UndefinedTableError:
            live = []  # nobody has signed in yet
        live_ids = [r["key"] for r in live]
        async with conn.transaction():
            # Forget grants that are gone (disconnected or expired); start the clock
            # on ones never seen.
            await conn.execute(
                "DELETE FROM grant_seen WHERE NOT (grant_id = ANY($1::text[]))", live_ids
            )
            await conn.execute(
                "INSERT INTO grant_seen (grant_id) SELECT unnest($1::text[])"
                " ON CONFLICT (grant_id) DO NOTHING",
                live_ids,
            )
        idle = await conn.fetch(
            "SELECT grant_id, member FROM grant_seen WHERE last_seen < now() - $1::interval",
            idle_after,
        )

    ended = 0
    for row in idle:
        grant = row["grant_id"]
        try:
            tokens = await auth._upstream_token_store.get(key=grant)
            slack_token = tokens.access_token if tokens else ""
            if slack_token:
                try:
                    await revoke(slack_token)
                except Exception:
                    # Still delete our copy: holding no token is the point.
                    log.exception("Slack revoke failed for an idle grant; ending it anyway")
            member = row["member"] or _slack_user(tokens)
            others = member and await pool.fetchval(
                "SELECT count(*) FROM grant_seen WHERE member = $1 AND grant_id <> $2",
                member,
                grant,
            )
            # Settings stay while the member has another sign-in.
            await end_grant(auth, grant, slack_token, store, None if others else member)
            await pool.execute("DELETE FROM grant_seen WHERE grant_id = $1", grant)
            ended += 1
        except Exception:
            log.exception("ending an idle grant failed")
    if ended:
        log.info("ended %d sign-ins idle for %s", ended, idle_after)
    return ended


def _slack_user(tokens) -> str | None:
    """The Slack user ID in a grant's stored sign-in response, for grants never seen."""
    raw = getattr(tokens, "raw_token_data", None) or {}
    return raw.get("user_id") or (raw.get("authed_user") or {}).get("id")


async def sweep_daily(auth: OAuthProxy, store: Store) -> None:
    """Run `sweep` now and then once a day, until cancelled."""
    while True:
        try:
            await sweep(auth, store)
        except Exception:
            log.exception("idle sign-in sweep failed")
        await asyncio.sleep(SWEEP_EVERY_SECONDS)
