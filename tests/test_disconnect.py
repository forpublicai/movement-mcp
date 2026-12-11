"""disconnect revokes at Slack and ends the member's grant in our storage."""

import asyncio
from types import SimpleNamespace

from fastmcp.server.auth import OAuthProxy

from movement_mcp.tools.disconnect import disconnect_member


class _Store:
    def __init__(self, items):
        self.items = dict(items)

    async def get(self, key):
        return self.items.get(key)

    async def delete(self, key):
        self.items.pop(key, None)


def test_disconnect_revokes_and_ends_grant():
    ended, revoked, forgotten = [], [], []
    auth = SimpleNamespace(
        jwt_issuer=SimpleNamespace(verify_token=lambda bearer: {"jti": "jti-1"}),
        _jti_mapping_store=_Store({"jti-1": SimpleNamespace(upstream_token_id="grant-1")}),
        _end_grant=lambda grant: _record(ended, grant),
        _token_validator=SimpleNamespace(forget=forgotten.append),
    )

    async def revoke(token):
        revoked.append(token)

    asyncio.run(disconnect_member(auth, "our-jwt", "xoxp-member", revoke=revoke))
    assert revoked == ["xoxp-member"]
    assert ended == ["grant-1"]
    assert auth._jti_mapping_store.items == {}
    assert forgotten == ["xoxp-member"]


async def _record(into, value):
    into.append(value)


def test_oauth_proxy_internals_disconnect_relies_on_still_exist():
    """disconnect uses OAuthProxy internals; fail loudly if a FastMCP upgrade moves them."""
    for name in ("_end_grant", "_jti_mapping_store", "_token_validator", "jwt_issuer"):
        assert hasattr(OAuthProxy, name) or name in OAuthProxy.__init__.__code__.co_names, name
