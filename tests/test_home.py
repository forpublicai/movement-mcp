import asyncio

import httpx


def _app(monkeypatch):
    monkeypatch.setenv("SLACK_CLIENT_ID", "123.456")
    monkeypatch.setenv("SLACK_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("BASE_URL", "https://example.test")
    monkeypatch.setenv("JWT_SIGNING_KEY", "test-signing-key-long-enough")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from movement_mcp.server import build

    return build()


def _get(app, path):
    async def run():
        transport = httpx.ASGITransport(app=app.http_app())
        async with httpx.AsyncClient(transport=transport, base_url="https://example.test") as c:
            return await c.get(path)

    return asyncio.run(run())


def test_home_page_points_to_public_ai_models_not_other_services(monkeypatch):
    r = _get(_app(monkeypatch), "/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "https://mcp.publicai.network/mcp" in r.text
    assert "https://api.publicai.co/v1" in r.text and '"mcp-remote"' in r.text
    assert "asks\nbefore it posts" in r.text or "asks before it posts" in r.text
    assert "Edit permissions" in r.text
    for other in ("Claude", "ChatGPT", "claude.ai", "OpenAI's", "Cursor"):
        assert other not in r.text


def test_static_files_and_no_path_escape(monkeypatch):
    app = _app(monkeypatch)
    assert _get(app, "/favicon.ico").status_code == 200
    assert _get(app, "/static/logo-wordmark.png").status_code == 200
    assert _get(app, "/static/..%2Fpyproject.toml").status_code == 404
    assert _get(app, "/static/nope.png").status_code == 404


def test_server_icon_is_small_inline_png(monkeypatch):
    icon = _app(monkeypatch).icons[0]
    assert icon.src.startswith("data:image/png;base64,")
    assert len(icon.src) < 10_000 * 4 // 3 + 30  # under 10 KB once decoded
