"""The page at https://mcp.publicai.network/: what this is and how to connect.

It points people to Public AI's own models (the Inference Utility), not to any other
company's AI service (owner, 2026-12-22). Plus the favicon, the server icon (sent inline
in serverInfo, since some apps don't fetch icons from URLs) and the logo.
"""

from __future__ import annotations

import base64
from pathlib import Path

import mcp_types
from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, Response

STATIC = Path(__file__).resolve().parents[2] / "static"
MCP_URL = "https://mcp.publicai.network/mcp"
NAME = "Public AI Movement"
API_URL = "https://api.publicai.co/v1"
PLATFORM = "https://platform.publicai.co"
REPO = "https://github.com/forpublicai/movement-mcp"


def server_icons() -> list[mcp_types.Icon]:
    data = base64.b64encode((STATIC / "icon-64.png").read_bytes()).decode()
    return [mcp_types.Icon(src=f"data:image/png;base64,{data}", mime_type="image/png", sizes=["64x64"])]


PAGE = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{NAME} MCP</title>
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
  pre {{ background: #fff; border: 1px solid var(--line); border-radius: 6px; padding: .7em; overflow-x: auto; font-size: .85rem; }}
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
<h1>{NAME}</h1>
<p class="lede">Your AI assistant's way into the Public AI movement. Today it works in Public AI's Slack
as you: it sees only what you can see, and asks before it posts. Next: the movement's memory, Drive,
events and /progress.</p>

<h2>Connect</h2>
<ol>
  <li>In any AI app that supports MCP, add this server and sign in with Slack:<br>
      <span class="addr">{MCP_URL}</span></li>
  <li>If your app doesn't open the Slack sign-in, add it through the <code>mcp-remote</code> helper
      (needs <a href="https://nodejs.org">Node.js</a>):
<pre>"public-ai-slack": {{
  "command": "npx",
  "args": ["-y", "mcp-remote", "{MCP_URL}"]
}}</pre></li>
  <li>Use a model that can call tools. For Public AI's own models, get a key at
      <a href="{PLATFORM}">platform.publicai.co</a> and use <code>{API_URL}</code> as an
      OpenAI-compatible provider.</li>
  <li>Ask your assistant: <em>"What can you do?"</em></li>
</ol>

<h2>Privacy</h2>
<ul>
  <li>It acts as you, with your own Slack access, and nothing more.</li>
  <li>Private channels and DMs are your choice: on Slack's screen, <em>Edit permissions</em> shows them.</li>
  <li>Your Slack token is stored encrypted on Public AI's server and never shared with AI apps. Message text
      isn't logged.</li>
  <li>Ask it to <em>disconnect</em> at any time.</li>
</ul>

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
