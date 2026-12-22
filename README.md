# movement-mcp

The Public AI Movement MCP server. It lets a member's AI assistant, ideally running Public AI's own models such as Apertus, work in Public AI's Slack workspace **as that member**: sign in with Slack once, then search, read and post with confirmation.

**Status:** the first version (MVP, milestones M0–M2) at `https://mcp.publicai.network/mcp`.

## What it does

Add `https://mcp.publicai.network/mcp` in any app that supports remote MCP servers and sign in with Slack. How to connect with Public AI's models: https://mcp.publicai.network. Your assistant then works in pubai as you, seeing only what you can see:

| Tool | What it does |
|---|---|
| `slack_search_public`, `slack_search_channels`, `slack_search_users` | Search public messages and files, channels, and people (Slack's own tools) |
| `slack_read_channel`, `slack_read_thread`, `slack_get_reactions` | Read a channel's history, a thread, or reactions |
| `slack_send_message`, `slack_add_reaction`, `slack_schedule_message` | Post, react or schedule a message as you, **after you confirm** |
| Slack's upload tools | Upload a file to a channel as you, **after you confirm** |
| Slack's other read tools | Open shared files, read canvases, lists and to-dos, search files and emoji: any tool Slack marks read-only |
| `slack_send_message_draft` | Put a draft in your Slack composer; you send it |
| Canvas, list and to-do writes; new channels, DMs and group DMs | Slack's own write tools, **after you confirm** |
| `slack_edit_message`, `slack_delete_message` | Edit or delete **your own** messages, **after you confirm** (you see the current text first) |
| `find_channels` | Which channels belong to a project, chapter, topic or event ([registry/channels.yaml](registry/channels.yaml)) |
| `auto_confirm` | Turn auto-confirm on or off for yourself: posts and changes go ahead without the confirmation question. Off by default; turning it on asks you first; deleting a message always asks |
| `feedback` | Tell the maintainers what it couldn't do |
| `disconnect` | Revoke the server's access to your Slack and delete your stored token |
| `what_can_you_do` | A short tour of what the server can do for you, built from the tools you actually have |
| `whoami` | Who you're signed in as |

Which apps can post (technical notes on the confirmation question):

| App | Posting |
|---|---|
| Claude chat (claude.ai, desktop, mobile), Claude Code | Yes: the app shows the confirmation question |
| ChatGPT | Yes: its own approval prompt asks you instead |
| Cowork | No: it receives the question but doesn't show it ([anthropics/claude-ai-mcp#1046](https://github.com/anthropics/claude-ai-mcp/issues/1046)). The server refuses posts from Cowork at once with "nothing was posted"; drafts still work, and so do posts by a member who has turned on auto-confirm (no question to show) |

Other apps that don't show the question: on the older MCP protocol the post stops after 30 seconds (`CONFIRM_TIMEOUT_SECONDS`) with "nothing was posted". On the 2026-07-28 protocol the app holds the question, so the server can't stop it sooner; nothing is posted either way. Confirmation is skipped only for a member who has turned on auto-confirm, and never for deleting a message.

Private channels, DMs and group DMs are optional: Slack's sign-in screen shows them as tick-boxes, which start ticked; a member who unticks them keeps to public channels (#24). Searches are capped at 5 a minute per member, because Slack's search allowance is shared by the whole workspace.

## How it works

The server is built with [FastMCP](https://gofastmcp.com). Its `OAuthProxy` makes this server the sign-in point AI clients see; behind it, each member signs in to Slack, and their Slack token is stored encrypted in Postgres. Slack's own tools are forwarded to Slack's MCP server (`mcp.slack.com/mcp`) with the calling member's token. Before a post or reaction, the server asks the member to confirm through their AI app (MCP elicitation); apps without that feature use their own approval prompt.

Usage is logged per call (hashed member ID, tool, request shape, latency, errors, and whether the call was auto-confirmed), never message or search content. Each member's auto-confirm setting is stored in Postgres by Slack user ID.

A sign-in unused for 90 days is ended: once a day the server revokes its Slack token and deletes the stored copy, as `disconnect` does. Disconnecting also deletes the member's settings (auto-confirm); the daily sweep does so when it ends their last sign-in.

## Run it locally

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/), plus a Slack app made from [slack/manifest.yaml](slack/manifest.yaml).

```
cp .env.example .env   # fill in the Slack client ID and secret
uv run --env-file .env movement-mcp
uv run pytest
```

The MCP endpoint is `http://127.0.0.1:8000/mcp`; `/health` answers `{"ok": true}`.

## Deploy

It runs at `https://mcp.publicai.network` on DigitalOcean App Platform (Frankfurt), built from the `Dockerfile` on every push to `main`. [.do/app.yaml](.do/app.yaml) is an export of the live config; the control panel is where it is actually set. Secrets are set there too, never in the repo.

Sign-ins live in the attached Managed Postgres, so deploys don't sign anyone out.

**Usage report.** Only the app can reach the database, so run it from the app's Console tab in the control panel: `/app/.venv/bin/python -m movement_mcp.report` (options: `--days 7`, `--feedback 20`). It is read-only and prints calls per day, active members (counts only), top tools, errors, rate-limit hits and recent feedback. Locally, `uv run --env-file .env python -m movement_mcp.report`.

## License

MIT. See [LICENSE](LICENSE).
