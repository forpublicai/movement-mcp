from pathlib import Path

import yaml

from movement_mcp.auth.slack import USER_SCOPES

ROOT = Path(__file__).parent.parent


def test_manifest_user_scopes_match_code():
    manifest = yaml.safe_load((ROOT / "slack" / "manifest.yaml").read_text())
    assert manifest["oauth_config"]["scopes"]["user"] == USER_SCOPES


def test_server_builds_with_tools(monkeypatch):
    monkeypatch.setenv("SLACK_CLIENT_ID", "123.456")
    monkeypatch.setenv("SLACK_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("BASE_URL", "https://example.test")
    monkeypatch.setenv("JWT_SIGNING_KEY", "test-signing-key-long-enough")

    import asyncio

    from movement_mcp.server import build

    tools = asyncio.run(build().list_tools())
    assert {t.name for t in tools} >= {"whoami", "spike_slack_mcp_tools"}
