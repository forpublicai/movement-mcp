"""`auto_confirm`: a member turns the server's confirmation question on or off for themselves.

Off by default. Turning it on goes through ConfirmWrites like a post does, so an
agent can't switch it on without the member; turning it off never asks. The setting
is stored per Slack user ID (from the verified token) in the usage store.
"""

from __future__ import annotations

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from movement_mcp.usage import Store, member_id

TURNED_ON = (
    "Auto-confirm is on. Posting, scheduling, uploading, reacting and editing in Slack "
    "as you will go ahead without asking. Deleting a message still asks. Turn it off "
    "with auto_confirm(on=false)."
)
TURNED_OFF = "Auto-confirm is off. Every post and change in Slack will ask you to confirm first."


def register(mcp: FastMCP, store: Store) -> None:
    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    async def auto_confirm(on: bool) -> str:
        """Turn auto-confirm on or off, for you only. It is off until you turn it on.
        When on, this server stops asking you to confirm before posting, scheduling,
        uploading, reacting or editing in Slack as you: those go ahead straight away.
        Deleting a message (slack_delete_message) still asks every time, because it
        can't be undone. Turning it on asks you to confirm; turning it off doesn't.
        Your AI app may still show its own approval prompt."""
        member = member_id()
        if member is None:
            raise ToolError("Not signed in")
        await store.set_auto_confirm(member, on)
        return TURNED_ON if on else TURNED_OFF
