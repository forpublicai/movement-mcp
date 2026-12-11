from movement_mcp.channel_map import KINDS, find, load


def test_registry_is_well_formed():
    hubs = load()
    names = {h["name"] for h in hubs}
    seen = set()
    for h in hubs:
        assert h["kind"] in KINDS, h
        assert h["channels"], h
        assert h.get("parent") in (None, *names), h
        for c in h["channels"]:
            assert c == c.lower() and not c.startswith("#"), c
            assert c not in seen, f"#{c} is mapped twice"
            seen.add(c)
    # Shared Slack Connect channels stay out (spec: mostly other organisations' members).
    assert not seen & {"metagov", "research", "research-papers"}


def _first(query, **kw):
    return find(query, **kw)[0]


def test_lookups_people_will_make():
    assert _first("Public Library AI")["channels"][0] == "#public-library-ai"
    assert _first("#policy-gap-map")["name"] == "Policy Gap Map"
    assert _first("dc")["channels"] == ["#local-us-dc-dmv-area"]
    assert _first("bay area")["channels"] == ["#local-us-sf-bay-area"]
    students = _first("students")
    assert students["includes"] == ["Student pod Dragon", "Student pod Griffin"]
    assert _first("dragon")["part_of"] == "Students"


def test_kind_filter_and_misses():
    chapters = find("", kind="chapter")
    assert len(chapters) == 14 and all(h["kind"] == "chapter" for h in chapters)
    assert find("zzzz no such thing") == []


def test_a_clear_match_hides_word_overlaps():
    assert [h["name"] for h in find("Public Library AI")] == ["Public Library AI"]
    assert len(find("inference")) > 1  # no single clear match: show the candidates
