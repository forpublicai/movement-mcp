"""The page at https://mcp.publicai.network/: what this is and how to connect.

Plus the favicon, the server icon (sent inline in serverInfo, since Claude doesn't
fetch icons from URLs) and the logo.
"""

from __future__ import annotations

import base64
from pathlib import Path
from urllib.parse import quote

import mcp_types
from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, Response

STATIC = Path(__file__).resolve().parents[2] / "static"
MCP_URL = "https://mcp.publicai.network/mcp"
NAME = "Public AI Slack"
ADD_TO_CLAUDE = (
    "https://claude.ai/customize/connectors?modal=add-custom-connector"
    f"&connectorName={quote(NAME)}&connectorUrl={quote(MCP_URL, safe='')}"
)
REPO = "https://github.com/forpublicai/movement-mcp"


def server_icons() -> list[mcp_types.Icon]:
    data = base64.b64encode((STATIC / "icon-64.png").read_bytes()).decode()
    return [mcp_types.Icon(src=f"data:image/png;base64,{data}", mime_type="image/png", sizes=["64x64"])]


PAGE = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{NAME}: the Public AI Movement MCP</title>
<link rel="icon" href="/favicon.ico">
<style>
  :root {{ --red: #ef3c24; --ink: #2b2622; --soft: #6b625a; --paper: #f7f3ec; --line: #e4ddd2; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--paper); color: var(--ink);
         font: 17px/1.6 system-ui, -apple-system, "Segoe UI", sans-serif; }}
  main {{ max-width: 44rem; margin: 0 auto; padding: 2.5rem 1.25rem 4rem; }}
  img.logo {{ height: 2.4rem; }}
  h1 {{ font-size: 1.7rem; line-height: 1.25; margin: 1.5rem 0 .5rem; }}
  h2 {{ font-size: 1.15rem; margin: 2.2rem 0 .4rem; }}
  p, li {{ color: var(--ink); }}
  .lede {{ color: var(--soft); }}
  code, .addr {{ font: .92em ui-monospace, SFMono-Regular, Menlo, monospace; background: #fff;
                border: 1px solid var(--line); border-radius: 6px; padding: .1em .4em; }}
  .addr {{ display: inline-block; padding: .45em .7em; font-size: 1rem; user-select: all; }}
  a {{ color: var(--red); }}
  a.button {{ display: inline-block; background: var(--red); color: #fff; text-decoration: none;
              padding: .6em 1.1em; border-radius: 8px; font-weight: 600; margin: .4rem 0; }}
  table {{ border-collapse: collapse; width: 100%; font-size: .95rem; }}
  td, th {{ border-top: 1px solid var(--line); padding: .5em .4em; text-align: left; vertical-align: top; }}
  footer {{ margin-top: 3rem; color: var(--soft); font-size: .9rem; }}
</style>
</head>
<body>
<main>
<img class="logo" src="/static/logo-wordmark.png" alt="Public AI">
<h1>{NAME}: your AI assistant in Public AI's Slack</h1>
<p class="lede">Connect your AI assistant (Claude, ChatGPT, Cursor and others) once, sign in with Slack,
and it can search, read and post in the Public AI Slack <strong>as you</strong>, seeing only what you can see.</p>

<h2>Connect</h2>
<p>The address is <span class="addr">{MCP_URL}</span></p>
<p><a class="button" href="{ADD_TO_CLAUDE}">Add to Claude</a></p>
<ul>
  <li><strong>Claude</strong> (claude.ai, desktop, mobile): the button above, or Settings → Connectors →
      Add custom connector, name it <em>{NAME}</em> and paste the address. Click Connect, approve, then
      Allow on Slack's screen.</li>
  <li><strong>Claude Code</strong>: <code>claude mcp add --transport http public-ai-slack {MCP_URL}</code>,
      then <code>/mcp</code> to sign in.</li>
  <li><strong>ChatGPT, Cursor and other apps</strong>: add a custom MCP connector with the address above.</li>
</ul>

<h2>What it can do</h2>
<ul>
  <li>Search public messages, channels and people, and read channels and threads.</li>
  <li>Find which channels belong to a project, chapter, topic or event.</li>
  <li>Post messages and reactions as you, and edit or delete your own messages,
      <strong>always after you confirm</strong>, or put a draft in your Slack for you to send.</li>
  <li>Take your feedback, and <em>disconnect</em> you: that revokes its access and deletes your stored token.</li>
</ul>

<h2>Which apps can post</h2>
<table>
  <tr><th>App</th><th>Posting</th></tr>
  <tr><td>Claude chat (web, desktop, mobile), Claude Code</td><td>Yes: the app shows the confirmation question.
      In a Claude <em>project's main chat</em> the question may not appear; use a normal chat.</td></tr>
  <tr><td>ChatGPT</td><td>Yes: its own approval prompt asks you instead.</td></tr>
  <tr><td>Cowork</td><td>Not yet: it doesn't show the question, so nothing is posted. Drafts work.</td></tr>
</table>

<h2>Privacy</h2>
<ul>
  <li>It acts as you, with your own Slack access, and nothing more. Public channels only for now.</li>
  <li>Your Slack token is stored encrypted on Public AI's own server, and never shared with AI apps.</li>
  <li>It logs which tools are used, never the text of messages or searches. Nothing is used to train models.</li>
  <li>Disconnect at any time. Public AI's workspace owner can also remove the app.</li>
</ul>

<h2>Limits</h2>
<p>Slack allows only a few searches a minute for the whole workspace, so searches are capped at 5 a minute
per person. Reading channels directly isn't affected as much.</p>

<footer>Questions or ideas: #movement-tech in the Public AI Slack. Open source (MIT):
<a href="{REPO}">{REPO.removeprefix('https://')}</a>.</footer>
</main>
</body>
</html>
"""


def register(mcp: FastMCP) -> None:
    @mcp.custom_route("/", methods=["GET"])
    async def home(request: Request) -> Response:
        return HTMLResponse(PAGE, headers={"Cache-Control": "public, max-age=300"})

    @mcp.custom_route("/favicon.ico", methods=["GET"])
    async def favicon(request: Request) -> Response:
        return FileResponse(STATIC / "favicon.ico", media_type="image/x-icon")

    @mcp.custom_route("/static/{name}", methods=["GET"])
    async def static(request: Request) -> Response:
        name = request.path_params["name"]
        path = (STATIC / name).resolve()
        if path.parent != STATIC or not path.is_file():
            return Response(status_code=404)
        return FileResponse(path)
