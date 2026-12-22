"""Auto-confirm (#22): a member can stop the confirmation question for themselves."""

import asyncio
import os
from types import SimpleNamespace

import asyncpg
import pytest
from fastmcp import Client, FastMCP
from fastmcp.client.elicitation import ElicitResult
from fastmcp.exceptions import ToolError
from mcp_types import Implementation

import movement_mcp.confirm as confirm
import movement_mcp.usage as usage
from movement_mcp.confirm import ConfirmWrites
from movement_mcp.tools import auto_confirm
from movement_mcp.usage import Store, UsageLog

DB = os.environ.get("TEST_DATABASE_URL")


class RecordingStore(Store):
    """The in-memory store, keeping usage rows so tests can read them."""

    def __init__(self, url=None):
        super().__init__(url)
        self.rows = []

    async def log_call(self, **row):
        self.rows.append(row)
        if self.url:
            await super().log_call(**row)


@pytest.fixture(autouse=True)
def signed_in(monkeypatch):
    member = SimpleNamespace(subject="U_TEST_A", claims={"user_id": "U_TEST_A"})
    monkeypatch.setattr(usage, "get_access_token", lambda: member)

    async def no_slack(args):
        return "Current text: (test)"

    monkeypatch.setattr(confirm, "_current_text_line", no_slack)
    return member


def _server(store, posted):
    server = FastMCP("auto-confirm")
    server.add_middleware(UsageLog(store))
    server.add_middleware(ConfirmWrites(store))
    auto_confirm.register(server, store)

    @server.tool
    def slack_send_message(channel_id: str, message: str) -> str:
        posted.append(message)
        return "posted"

    @server.tool
    def slack_delete_message(channel_id: str, message_ts: str) -> str:
        posted.append("deleted:" + message_ts)
        return "deleted"

    return server


class Member:
    """One member's AI app: answers every question with `answer` and records it."""

    def __init__(self, store, mode="auto", answer=True, client_info=None):
        self.store, self.mode, self.answer, self.client_info = store, mode, answer, client_info
        self.posted, self.asked = [], []

    async def _handler(self, message, response_type, params, context):
        self.asked.append(message)
        return ElicitResult(action="accept", content={"confirm": self.answer})

    def call(self, tool, args):
        async def run():
            async with Client(
                _server(self.store, self.posted), mode=self.mode,
                elicitation_handler=self._handler, client_info=self.client_info,
            ) as c:
                return (await c.call_tool(tool, args)).data

        try:
            return asyncio.run(run()), None
        except ToolError as e:
            return None, str(e)

    def send(self):
        return self.call("slack_send_message", {"channel_id": "C1", "message": "hello"})

    def turn(self, on):
        return self.call("auto_confirm", {"on": on})


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_off_by_default(mode):
    member = Member(RecordingStore(), mode)
    member.send()
    assert len(member.asked) == 1 and member.posted == ["hello"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_turning_on_asks_and_then_posts_skip_the_question(mode):
    store = RecordingStore()
    member = Member(store, mode)
    result, error = member.turn(True)
    assert error is None and "on" in result
    assert len(member.asked) == 1 and "Turn on auto-confirm" in member.asked[0]

    member.asked.clear()
    member.send()
    assert member.asked == [] and member.posted == ["hello"]


def test_declining_to_turn_on_leaves_it_off():
    store = RecordingStore()
    member = Member(store, answer=False)
    _, error = member.turn(True)
    assert "didn't confirm" in error
    assert asyncio.run(store.get_auto_confirm("U_TEST_A")) is False


def test_delete_still_asks_when_on():
    store = RecordingStore()
    asyncio.run(store.set_auto_confirm("U_TEST_A", True))
    member = Member(store)
    member.call("slack_delete_message", {"channel_id": "C1", "message_ts": "1.2"})
    assert len(member.asked) == 1 and "can't be undone" in member.asked[0]
    assert member.posted == ["deleted:1.2"]


def test_turning_off_needs_no_confirmation_and_asking_resumes():
    store = RecordingStore()
    asyncio.run(store.set_auto_confirm("U_TEST_A", True))
    member = Member(store, answer=False)  # would decline any question
    result, error = member.turn(False)
    assert error is None and "off" in result and member.asked == []
    assert asyncio.run(store.get_auto_confirm("U_TEST_A")) is False

    _, error = member.send()
    assert len(member.asked) == 1 and member.posted == [] and "didn't confirm" in error


def test_setting_is_per_member(signed_in):
    store = RecordingStore()
    asyncio.run(store.set_auto_confirm("U_TEST_A", True))
    signed_in.subject = "U_TEST_B"
    member = Member(store)
    member.send()
    assert len(member.asked) == 1


def test_usage_log_marks_auto_confirmed_calls_only():
    store = RecordingStore()
    member = Member(store)
    member.send()  # asked
    member.turn(True)
    member.send()  # auto-confirmed
    sends = [r for r in store.rows if r["tool"] == "slack_send_message"]
    # Modern clients call twice when asked (question, then answer): only the last row posts.
    assert "auto_confirmed" not in sends[0]["shape"]
    assert sends[-1]["shape"]["auto_confirmed"] is True
    assert "hello" not in str(store.rows)
    turn_on = [r for r in store.rows if r["tool"] == "auto_confirm"]
    assert all("auto_confirmed" not in r["shape"] for r in turn_on)


def test_cowork_can_post_when_on():
    """No question is needed, so Cowork's missing question doesn't matter."""
    store = RecordingStore()
    asyncio.run(store.set_auto_confirm("U_TEST_A", True))
    cowork = Implementation(name="claude-code", version="2.1.273 (remote_cowork)")
    member = Member(store, client_info=cowork)
    _, error = member.send()
    assert error is None and member.posted == ["hello"]
    _, error = member.call("slack_delete_message", {"channel_id": "C1", "message_ts": "1.2"})
    assert "Cowork" in error


def test_unreadable_setting_falls_back_to_asking():
    class Broken(RecordingStore):
        async def get_auto_confirm(self, member):
            raise RuntimeError("database down")

    member = Member(Broken())
    member.send()
    assert len(member.asked) == 1


def test_description_says_what_it_does():
    async def run():
        server = FastMCP("t")
        auto_confirm.register(server, Store(None))
        async with Client(server) as c:
            return {t.name: t for t in await c.list_tools()}["auto_confirm"]

    tool = asyncio.run(run())
    assert "off until you turn it on" in tool.description
    assert "slack_delete_message" in tool.description and "still asks" in tool.description
    assert tool.annotations.read_only_hint is False


@pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to run")
def test_setting_and_flag_are_stored_in_postgres():
    """One event loop throughout: an asyncpg pool can't cross asyncio.run calls."""

    async def yes(message, response_type, params, context):
        return ElicitResult(action="accept", content={"confirm": True})

    async def run():
        conn = await asyncpg.connect(DB)
        await conn.execute(
            "DROP TABLE IF EXISTS usage_log; DROP TABLE IF EXISTS feedback;"
            " DROP TABLE IF EXISTS member_settings"
        )
        await conn.close()

        store = Store(DB)
        async with Client(_server(store, []), elicitation_handler=yes) as c:
            await c.call_tool("auto_confirm", {"on": True})
            await c.call_tool("slack_send_message", {"channel_id": "C1", "message": "hello"})
        on_in_fresh_store = await Store(DB).get_auto_confirm("U_TEST_A")
        async with Client(_server(store, []), elicitation_handler=yes) as c:
            await c.call_tool("auto_confirm", {"on": False})

        conn = await asyncpg.connect(DB)
        settings = await conn.fetch("SELECT member, auto_confirm FROM member_settings")
        calls = await conn.fetch("SELECT tool, shape::text AS shape FROM usage_log ORDER BY at")
        await conn.close()
        return on_in_fresh_store, settings, calls

    on_in_fresh_store, settings, calls = asyncio.run(run())
    assert on_in_fresh_store is True
    assert [(s["member"], s["auto_confirm"]) for s in settings] == [("U_TEST_A", False)]
    sends = [c for c in calls if c["tool"] == "slack_send_message"]
    assert len(sends) == 1 and '"auto_confirmed": true' in sends[0]["shape"]
    assert "hello" not in str(calls)
