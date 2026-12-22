"""The usage log and the feedback box, in Postgres.

Per call we keep: time, a hashed member ID, the tool, the shape of the request
(argument names, hashed channel and user IDs, limits), latency, and whether it failed or hit a Slack
rate limit, and whether the server's confirmation was skipped because the member
turned on auto-confirm. Never search text or message content. Feedback text is the one place a
member's words are kept, because they chose to send it.

The member's own settings (auto-confirm) are kept here too, keyed by Slack user ID.

Without DATABASE_URL (local development) records go to the log instead, and settings
are kept in memory.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from contextvars import ContextVar
from typing import Any

import asyncpg
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware, MiddlewareContext

log = logging.getLogger("movement_mcp.usage")

SCHEMA = """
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

# Argument names whose values describe the request's shape, not its content.
SHAPE_VALUES = {"limit", "cursor", "after", "before", "sort"}
# Conversation IDs are kept only hashed: a private channel's ID looks like a public
# one's, and a DM can be addressed by a user ID, so no ID is safe to store as is.
HASHED_VALUES = {"channel_id", "channel", "user_id", "user"}


def _hash(value: str) -> str:
    key = (os.environ.get("TOKEN_ENCRYPTION_KEY") or os.environ.get("JWT_SIGNING_KEY") or "").encode()
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()[:16]


def member_hash() -> str:
    token = get_access_token()
    return _hash((token.subject if token else None) or "unknown")


def member_id() -> str | None:
    """The caller's Slack user ID, from the verified token; None if not signed in."""
    token = get_access_token()
    return (token.subject if token else None) or None


# Per-call flags that inner middleware (ConfirmWrites) sets for the usage log.
_call_flags: ContextVar[dict[str, bool] | None] = ContextVar("movement_mcp_call_flags", default=None)


def mark_auto_confirmed() -> None:
    """Record, for this call's usage log row, that confirmation was skipped."""
    flags = _call_flags.get()
    if flags is not None:
        flags["auto_confirmed"] = True


def request_shape(args: dict[str, Any]) -> dict[str, Any]:
    shape: dict[str, Any] = {"args": sorted(args)}
    for name in SHAPE_VALUES & set(args):
        shape[name] = args[name] if name != "cursor" else bool(args[name])
    for name in HASHED_VALUES & set(args):
        shape[name] = _hash(str(args[name]))
    return shape


class Store:
    def __init__(self, url: str | None):
        self.url = url
        self._pool: asyncpg.Pool | None = None
        self._settings: dict[str, bool] = {}  # without a database

    async def _get_pool(self) -> asyncpg.Pool | None:
        if not self.url:
            return None
        if self._pool is None:
            self._pool = await asyncpg.create_pool(self.url, min_size=1, max_size=3)
            async with self._pool.acquire() as conn:
                await conn.execute(SCHEMA)
        return self._pool

    async def log_call(self, **row: Any) -> None:
        pool = await self._get_pool()
        if pool is None:
            log.info("usage %s", row)
            return
        await pool.execute(
            "INSERT INTO usage_log (member, tool, shape, latency_ms, ok, error, rate_limited)"
            " VALUES ($1, $2, $3::jsonb, $4, $5, $6, $7)",
            row["member"], row["tool"], json.dumps(row["shape"]), row["latency_ms"],
            row["ok"], row["error"], row["rate_limited"],
        )

    async def add_feedback(self, member: str, text: str) -> None:
        pool = await self._get_pool()
        if pool is None:
            log.info("feedback from %s: %s", member, text)
            return
        await pool.execute("INSERT INTO feedback (member, text) VALUES ($1, $2)", member, text)

    async def get_auto_confirm(self, member: str) -> bool:
        pool = await self._get_pool()
        if pool is None:
            return self._settings.get(member, False)
        value = await pool.fetchval(
            "SELECT auto_confirm FROM member_settings WHERE member = $1", member
        )
        return value is True

    async def set_auto_confirm(self, member: str, on: bool) -> None:
        pool = await self._get_pool()
        if pool is None:
            self._settings[member] = on
            return
        await pool.execute(
            "INSERT INTO member_settings (member, auto_confirm) VALUES ($1, $2)"
            " ON CONFLICT (member) DO UPDATE SET auto_confirm = $2, updated_at = now()",
            member, on,
        )


class UsageLog(Middleware):
    def __init__(self, store: Store):
        self.store = store

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        started = time.monotonic()
        ok, error, detail = True, None, ""
        flags: dict[str, bool] = {}
        flags_token = _call_flags.set(flags)
        try:
            result = await call_next(context)
            if getattr(result, "is_error", False):
                ok, error = False, "tool_error"
            return result
        except Exception as e:
            ok, error, detail = False, type(e).__name__, str(e)
            raise
        finally:
            _call_flags.reset(flags_token)
            shape = request_shape(context.message.arguments or {})
            if flags.get("auto_confirmed"):
                shape["auto_confirmed"] = True
            try:
                await self.store.log_call(
                    member=member_hash(),
                    tool=context.message.name,
                    shape=shape,
                    latency_ms=int((time.monotonic() - started) * 1000),
                    ok=ok,
                    error=error,
                    rate_limited="limit" in detail.lower(),
                )
            except Exception:
                log.exception("usage log write failed")


def register(mcp: FastMCP, store: Store) -> None:
    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
    async def feedback(text: str) -> str:
        """Tell the maintainers what this server couldn't do or got wrong. The text is
        stored with an anonymised member ID; don't include anything private."""
        if not text.strip():
            return "Nothing sent: the feedback was empty."
        await store.add_feedback(member_hash(), text.strip()[:4000])
        return "Thanks, the maintainers will see it."
