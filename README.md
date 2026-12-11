# movement-mcp

The Public AI Movement MCP server. It lets a member's AI assistant (Claude, ChatGPT, and others) work in Public AI's Slack workspace **as that member**: sign in with Slack once, then search, read and post with confirmation.

**Status:** M0, the sign-in spike, is live at `https://mcp.publicai.network/mcp`. Members can sign in with Slack; the only real tool is `whoami`. Searching, reading and posting come in M1 and M2. See [docs/m0-spike.md](docs/m0-spike.md).

## How it works

The server is built with [FastMCP](https://gofastmcp.com). Its `OAuthProxy` makes this server the sign-in point AI clients see; behind it, each member signs in to Slack and their Slack user token is stored encrypted. Every tool call then reaches Slack with that member's own token.

Later milestones forward Slack's own MCP tools (`mcp.slack.com/mcp`) and add a channel finder, feedback and disconnect tools.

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

Until sign-ins are stored in Postgres (milestone M1), every deploy signs everyone out.

## License

MIT. See [LICENSE](LICENSE).
