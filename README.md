# movement-mcp

The Public AI Movement MCP: a member's AI assistant's way into the Public AI movement. Today it works in Public AI's Slack workspace **as that member**: sign in with Slack once, then search, read, post, write canvases, lists and to-dos, and start DMs, with confirmation. Later phases add the movement's memory (a mirror of public channels and summaries), publicai.network, Google Drive, Luma events and /progress ([plan and spec](https://claude.ai/artifact/NkwPSQPDtqUtBtD4g5jj3A)).

**Status, 22 December 2026:** live at `https://mcp.publicai.network/mcp`. The MVP (M0–M2) plus private channels and DMs (opt-in), uploads, scheduling, editing and deleting your own messages, canvases, lists, to-dos, DMs and group DMs, new channels, and auto-confirm.

## What it does

Add `https://mcp.publicai.network/mcp` in any app that supports remote MCP servers and sign in with Slack ([how to connect](https://mcp.publicai.network)). Your assistant then works in pubai as you, seeing only what you can see:

| Tool | What it does |
|---|---|
| `slack_search_public`, `slack_search_channels`, `slack_search_users` | Search public messages and files, channels, and people (Slack's own tools) |
| `slack_read_channel`, `slack_read_thread`, `slack_get_reactions` | Read a channel's history, a thread, or reactions |
| `slack_send_message`, `slack_add_reaction`, `slack_schedule_message` | Post, react or schedule a message as you, **after you confirm** |
| Slack's upload tools | Upload a file to a channel as you, **after you confirm** |
| Slack's other read tools | Open shared files, read canvases, lists and to-dos, search files and emoji: any tool Slack marks read-only |
| `slack_send_message_draft` | Put a draft in your Slack composer; you send it |
| `slack_create_canvas`, `slack_update_canvas`, `slack_create_todo`, `slack_update_todo`, `slack_create_list`, `slack_update_list`, `slack_add_list_record`, `slack_update_list_record`, `slack_add_list_comment`, `slack_update_list_comment` | Write canvases, to-dos and lists (Slack's own tools), **after you confirm** |
| `slack_open_conversation` | Open a DM or group DM (up to 8 people) and return its ID; posts nothing ([ours](src/movement_mcp/tools/conversations.py): Slack's MCP has no such tool) |
| `slack_create_channel` | Create a channel as you, **after you confirm** (private ones need the private permission) |
| `slack_search_public_and_private`, `slack_list_user_channels` | Search and list private channels, DMs and group DMs too, for members who granted the private permissions |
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

Private channels, DMs and group DMs are optional: Slack's sign-in screen lists them under *Edit permissions* as tick-boxes a member can untick (#24). Whether they're granted when the panel is never opened is being checked (#48). Searches are capped at 5 a minute per member, because Slack's search allowance is shared by the whole workspace.

## Apps and models (tested 22 December 2026)

- **Sign-in.** Claude Code and claude.ai sign in directly. Zed's and LM Studio's built-in sign-ins don't complete yet (#45); both work through the helper `npx -y mcp-remote https://mcp.publicai.network/mcp`.
- **Context.** The tool list is about 19,000 tokens, so a local model needs a context of at least 32k (LM Studio's default 8k fails).
- **Models.** The model must be able to call tools. Through Public AI's API (`https://api.publicai.co/v1`, OpenAI-compatible), `aisingapore/Qwen-SEA-LION-v5-27B` works end to end. Apertus 1.5 picks the right tools but its calls arrive as text there (#47); through the Swiss AI / CSCS endpoint it works. Apertus 8B run locally in LM Studio wrote fake tool calls.
- **Public AI Chat** (chat.publicai.co) can't add MCP servers for members yet; its administrators could (#49).
- **Jan** connected for one member with the full address ending in `/mcp`.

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

Sign-ins live in the attached Managed Postgres, so deploys don't sign anyone out. Schema changes are numbered migrations in [src/movement_mcp/migrations.py](src/movement_mcp/migrations.py), applied at startup.

The Slack app's permissions are in [slack/manifest.yaml](slack/manifest.yaml); a test checks they match the code. Changing them means updating the app's manifest in Slack and reinstalling it, with token rotation and PKCE left off. Slack tools the server hides are logged by name (`Slack tools hidden: …`), so new ones can be reviewed.

**Usage report.** Only the app can reach the database, so run it from the app's Console tab in the control panel: `/app/.venv/bin/python -m movement_mcp.report` (options: `--days 7`, `--feedback 20`). It is read-only and prints calls per day, active members (counts only), top tools, errors, rate-limit hits and recent feedback. Locally, `uv run --env-file .env python -m movement_mcp.report`.

## License

MIT. See [LICENSE](LICENSE).
