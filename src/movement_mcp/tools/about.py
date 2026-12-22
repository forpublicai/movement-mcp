"""`what_can_you_do`: a short, accurate tour of this server for the member.

Built from the tools actually available to the caller right now (Slack's tools only
appear once signed in), so it can't drift from the allowlist.
"""

from __future__ import annotations

from fastmcp import Context, FastMCP

HOW_TO = "https://mcp.publicai.network"

# Plain-language groups, by tool name. Tools not listed here go under "Other".
GROUPS = [
    ("Find things", ["find_channels", "slack_search_public", "slack_search_public_and_private",
                     "slack_search_channels", "slack_search_users"]),
    ("Read", ["slack_read_channel", "slack_read_thread", "slack_get_reactions",
              "slack_read_file", "slack_read_canvas", "slack_read_list",
              "slack_read_list_comments", "slack_list_todos", "slack_search_emojis"]),
    ("Post and change (asks you first, unless you turn on auto-confirm)", ["slack_send_message", "slack_add_reaction",
                                                 "slack_edit_message", "slack_delete_message",
                                                 "slack_schedule_message",
                                                 "slack_get_file_upload_url",
                                                 "slack_complete_file_upload",
                                                 "slack_open_conversation", "slack_create_channel",
                                                 "slack_create_canvas", "slack_update_canvas",
                                                 "slack_create_todo", "slack_update_todo",
                                                 "slack_create_list", "slack_update_list",
                                                 "slack_add_list_record", "slack_update_list_record",
                                                 "slack_add_list_comment", "slack_update_list_comment"]),
    ("Drafts (you send them yourself)", ["slack_send_message_draft"]),
    ("Your account", ["whoami", "auto_confirm", "feedback", "disconnect", "what_can_you_do"]),
]

LIMITS = [
    "It acts as you: it sees only what you can see in Public AI's Slack.",
    "Public channels only, unless you have opted in to private channels and DMs.",
    "Posting, scheduling, uploading, reacting, editing and deleting ask you to confirm first.",
    "You can turn on auto-confirm (auto_confirm) so posts and changes go ahead without asking; it's off until you turn it on, and you can turn it off any time. Deleting a message always asks.",
    "Searches are limited (5 a minute per person; Slack allows about 10 a minute for the whole workspace), so it reads channels directly when it can.",
    "It stores your Slack token encrypted and logs which tools are used, never message or search text.",
]


def overview(available: list[str]) -> dict:
    names = set(available)
    groups = []
    listed = set()
    for title, tools in GROUPS:
        present = [t for t in tools if t in names]
        listed.update(present)
        if present:
            groups.append({"group": title, "tools": present})
    other = sorted(names - listed)
    if other:
        groups.append({"group": "Other", "tools": other})
    return {
        "what_this_is": "The Public AI Movement MCP: your AI assistant working in Public AI's Slack (pubai) as you.",
        "tools": groups,
        "limits": LIMITS,
        "more": f"How to connect and what's coming: {HOW_TO}. Tell the maintainers what it couldn't do with feedback.",
    }


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations={"readOnlyHint": True})
    async def what_can_you_do(ctx: Context) -> dict:
        """What this server can do for you, its limits, and where to learn more. Use it
        when someone first connects or asks what the Public AI MCP can do, and give
        them a short tour in your own words."""
        tools = await ctx.fastmcp.list_tools()
        return overview([t.name for t in tools])
