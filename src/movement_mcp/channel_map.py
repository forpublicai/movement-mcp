"""find_channels: which Slack channels belong to a project, chapter, topic or event.

The map lives in registry/channels.yaml. Without it, agents guess channel names when
asked about a project or chapter (spec decision A10).
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from fastmcp import FastMCP

REGISTRY = Path(__file__).resolve().parents[2] / "registry" / "channels.yaml"
KINDS = ("project", "chapter", "topic", "event", "community")


@lru_cache(maxsize=1)
def load(path: Path = REGISTRY) -> list[dict[str, Any]]:
    return yaml.safe_load(path.read_text())


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _score(hub: dict[str, Any], query: str) -> int:
    q = query.lower().strip().lstrip("#")
    names = [hub["name"], *hub.get("aliases", []), *hub["channels"]]
    if any(q == n.lower() for n in names):
        return 100
    if any(q in n.lower() for n in names):
        return 50
    overlap = _words(q) & set().union(*(_words(n) for n in names))
    return 10 * len(overlap)


def find(query: str = "", kind: str | None = None, hubs: list[dict] | None = None) -> list[dict]:
    hubs = all_hubs = load() if hubs is None else hubs
    if kind:
        hubs = [h for h in hubs if h["kind"] == kind]
    if not query.strip():
        matches = hubs
    else:
        scored = sorted(((_score(h, query), h) for h in hubs), key=lambda p: -p[0])
        # A name or channel match beats hubs that only share a word like "public".
        floor = 50 if scored and scored[0][0] >= 50 else 1
        matches = [h for s, h in scored if s >= floor][:5]
    children = {}
    for h in all_hubs:
        if h.get("parent"):
            children.setdefault(h["parent"], []).append(h["name"])
    return [
        {
            "name": h["name"],
            "kind": h["kind"],
            "channels": ["#" + c for c in h["channels"]],
            **({"part_of": h["parent"]} if h.get("parent") else {}),
            **({"includes": children[h["name"]]} if h["name"] in children else {}),
        }
        for h in matches
    ]


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations={"readOnlyHint": True})
    def find_channels(query: str = "", kind: str | None = None) -> dict:
        """Find the Slack channels for a project, chapter, topic or event in Public AI.

        Call this before reading channels about a project or chapter, rather than
        guessing channel names. `query` is a name or keyword (e.g. "Public Library AI",
        "students", "dc"); leave it empty with a `kind` (project, chapter, topic, event,
        community) to list them all. The map is maintained by hand and may be
        incomplete: if nothing matches, try slack_search_channels.
        """
        if kind and kind not in KINDS:
            return {"error": f"kind must be one of {', '.join(KINDS)}"}
        results = find(query, kind)
        if not results:
            return {
                "matches": [],
                "hint": "Not in the map. Try slack_search_channels, then tell the maintainers with feedback.",
            }
        return {"matches": results}
