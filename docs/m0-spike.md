# M0: the sign-in spike

**Goal:** prove that a member can add this server to claude.ai as a custom connector, sign in with Slack, and call `whoami`, which returns their Slack name, including after a token refresh. On the way, answer the five open questions from Technical notes §5.

**Blocked on:** DigitalOcean access and the Slack app, both from Josh (who holds the DigitalOcean account and is the only pubai owner).

## Order of the session

The Slack app must list the server's address, and the address only exists once the App Platform app does. So DigitalOcean comes first. No tunnel: the test runs on App Platform (decided 2026-12-10).

**Before:** the repo `forpublicai/movement-mcp` is pushed, since App Platform deploys from it. Generate a signing key: `python3 -c "import secrets;print(secrets.token_urlsafe(48))"`.

1. **DigitalOcean access.** Josh invites @emergentvibe to Public AI's team.
2. **Create the app** from `.do/app.yaml` (control panel → Create App → from the GitHub repo, or `doctl apps create --spec .do/app.yaml`). Set the secrets: `JWT_SIGNING_KEY` to the generated key, and `SLACK_CLIENT_ID` / `SLACK_CLIENT_SECRET` to any placeholder for now (the server needs a value to start). Note the app's address, `https://<app>.ondigitalocean.app`, and check `<address>/health` answers `{"ok": true}`.
3. **Slack app.** In `slack/manifest.yaml`, add `<address>/auth/callback` to `redirect_urls`. Josh creates the app from it (api.slack.com/apps → Create New App → From a manifest → pubai). Check: Agents → Slack MCP Server on; PKCE off; token rotation off. Josh adds @emergentvibe as a collaborator, installs it to pubai, and shares the client ID and secret through a password manager.
4. **Real credentials.** Replace the placeholder `SLACK_CLIENT_ID` and `SLACK_CLIENT_SECRET` in App Platform; it redeploys.

## The test

5. In claude.ai: Settings → Connectors → Add custom connector → `<address>/mcp` → Connect. Approve our consent page, then Slack's.
6. Ask Claude to call `whoami`. Then `spike_slack_mcp_tools`.
7. Set `ACCESS_TOKEN_TTL_SECONDS=120` in App Platform, wait for the redeploy, sign in again, wait past two minutes, call `whoami` again: this checks that clients refresh the tokens *we* issue. Remove the setting afterwards.

Sign-ins are kept in files on the container for M0, so every redeploy signs everyone out. Postgres fixes that in M1.

## The five questions

| Question | How the spike answers it | Answer |
|---|---|---|
| Does Slack's user sign-in need `user_scope` (and `team`) rather than `scope`? | Step 5. We send `scope`, comma-separated, which is what Slack's v2_user example shows. If Slack rejects it, try `user_scope` in `extra_authorize_params` | |
| Does Slack's MCP server accept our app's tokens? | Step 6, `spike_slack_mcp_tools`. A tool list means yes | |
| Do the read-only and destructive labels survive the proxy? | Step 6: the annotations `spike_slack_mcp_tools` returns are what Slack sends. Whether they survive *our* forwarding is checked when the proxy is built | |
| Does the proxy refresh Slack tokens? | **Not by this run.** Slack only issues refresh tokens with rotation on, and rotation can't be switched off. Slack documents refresh on `oauth.v2.access`; `OAuthProxy` sends it to `oauth.v2.user.access`, whose docs list `refresh_token` as a parameter but show no refresh example. Test it on a throwaway app with rotation on, in a test workspace, before switching rotation on in pubai | |
| Is history reading capped at 5 a minute alongside search? | Not by the spike: watch for rate-limit replies once live (M1) | |

When the run is done: fill in the table, remove `spike_slack_mcp_tools`, and record the answers on the board item.
