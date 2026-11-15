"""
tests/snapshot_panels/test_champ_select_arena_team_head.py
S144-U-476 (s144 uiux cycle 473) - an Arena enemy card's head names the
sub-team the payload names, not its position in the list.

THE DEFECT. lcu/champ_select_shape.py `arena_teams` is the only producer
of cs.arena_teams[]; each team is {id, name, is_me, cells}, where `name`
is the LCU subteam name or, when the LCU sends none, "Team <subteamId>".
web/js/panels/champ_select.js _csvRenderEnemiesArena read the head as
`t.label`, a key the shaper never sends, so every head fell back to the
positional "TEAM <idx + 2>". With the operator on sub-team 3 the first
two enemy cards read "TEAM 2" / "TEAM 3" over teams the payload names
"Team 1" / "Team 2", and a named sub-team never showed its name.

THE FIX. _csvArenaTeamLabel(t, idx): the team's `name`, then the legacy
`label` (a non-empty string, trimmed; a name the shaper built from a
missing id, "Team None", names nothing), then "TEAM <id>" for a positive
integer id, and the positional "TEAM <idx + 2>" only when the payload
names nothing. The text is escaped (CodeQL js/xss); the head's CSS
upper-cases it, unchanged.

WHAT IS MEASURED:
  - the shaper emits {id, name, is_me, cells} and the Arena fixture's
    teams carry exactly those keys (the renderer reads what is sent);
  - under /?ui_mock=1&mode=arena each enemy head's text is the rule above
    for the served fixture (red on the prior JS: "TEAM 2" / "TEAM 3"
    over "TEAM 1" / "TEAM 2"), for LCU-style names, for a name carrying
    markup (rendered as text, no element), for teams with no name, for a
    "Team None" name and for the legacy `label`.

Names here are synthetic sub-team labels; no game data.
"""
import json
import re
from pathlib import Path

import pytest

from lcu.champ_select_shape import arena_teams
from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "champ_select_arena.json"
_NAMELESS = re.compile(r"^team\s*(none|null|undefined)?$", re.I)


def _doc():
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _expected_heads(cs):
    """The head text per enemy card, in render order (five cards; a
    missing team pads with the positional label)."""
    others = [t for t in cs["arena_teams"] if t and not t.get("is_me")][:5]
    others += [None] * (5 - len(others))
    out = []
    for idx, t in enumerate(others):
        label = None
        if isinstance(t, dict):
            for v in (t.get("name"), t.get("label")):
                if isinstance(v, str) and v.strip() \
                        and not _NAMELESS.match(v.strip()):
                    label = v.strip()
                    break
            tid = t.get("id")
            if label is None and type(tid) is int and tid > 0:
                label = f"TEAM {tid}"
        out.append(label or f"TEAM {idx + 2}")
    return out


_READ = r"""
() => Array.from(document.querySelectorAll(
    '#csv-enemies-list .csv-arena-team-head')).map((h) => ({
  text: h.textContent,
  elements: h.children.length,
  transform: getComputedStyle(h).textTransform,
}))
"""


def _render(pw_browser, mock_server, doc):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/champ-select/pickban-recs*",
               lambda r: r.fulfill(status=200, body='{"ok": true}',
                                   content_type="application/json"))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    body = json.dumps(doc)
    page.route("**/data/ui_mock/champ_select_arena.json*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll('#csv-enemies-list"
            " .csv-arena-team-head').length === 5"
            " && document.querySelector('#csv-enemies-list"
            " .csv-arena-cell:not(.is-empty)')",
            timeout=12_000)
        page.wait_for_timeout(300)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


def test_fixture_teams_carry_the_shaper_keys():
    shaped = arena_teams({
        "localPlayerCellId": 0,
        "additionalSubteamData": [
            {"subteamId": 1, "members": [{"cellId": 0, "championId": 1}]},
            {"subteamId": 2, "name": "Krug",
             "members": [{"cellId": 1, "championId": 2}]},
            {"members": [{"cellId": 2, "championId": 3}]},
        ],
    })
    want = set(shaped[0])
    assert want == {"id", "name", "is_me", "cells"}, want
    # What the head rule has to read: the shaper's own fallback name, an
    # LCU name, and the "Team None" a missing id produces.
    assert [t["name"] for t in shaped] == ["Team 1", "Krug", "Team None"]
    teams = _doc()["champ_select"]["arena_teams"]
    assert len(teams) == 6, teams
    for t in teams:
        assert set(t) == want, t
        assert isinstance(t["name"], str) and t["name"], t
    # Anchor: the served heads differ from the positional labels, so the
    # render test fails on a reader that ignores the payload's names.
    heads = _expected_heads(_doc()["champ_select"])
    assert heads != [f"TEAM {i + 2}" for i in range(5)], heads


def _set_names(doc, names):
    others = [t for t in doc["champ_select"]["arena_teams"]
              if not t["is_me"]]
    for t, nm in zip(others, names):
        if nm is _DROP:
            t.pop("name", None)
        else:
            t["name"] = nm
    return doc


_DROP = object()


def _variant(name):
    doc = _doc()
    if name == "lcu_names":
        return _set_names(doc, ["Poro", "Krug", "Scuttle", "Raptor", "Wolf"])
    if name == "markup":
        return _set_names(doc, ["<b>Poro</b>", "  Krug  ", "Scuttle",
                                "Raptor", "Wolf"])
    if name == "no_name":
        return _set_names(doc, [_DROP] * 5)
    if name == "nameless_id":
        doc = _set_names(doc, ["Team None", "", "Team", None, "Wolf"])
        others = [t for t in doc["champ_select"]["arena_teams"]
                  if not t["is_me"]]
        others[0]["id"] = None
        others[3]["id"] = "4"
        return doc
    if name == "legacy_label":
        doc = _set_names(doc, [_DROP] * 5)
        others = [t for t in doc["champ_select"]["arena_teams"]
                  if not t["is_me"]]
        others[1]["label"] = "Brambleback"
        return doc
    return doc


@pytest.mark.parametrize("variant", ["served", "lcu_names", "markup",
                                     "no_name", "nameless_id",
                                     "legacy_label"])
def test_arena_enemy_heads_name_the_payload_sub_team(
        variant, mock_server, pw_browser):
    doc = _variant(variant)
    want = _expected_heads(doc["champ_select"])
    got = _render(pw_browser, mock_server, doc)
    assert [h["text"] for h in got] == want, (variant, got)
    assert all(h["elements"] == 0 for h in got), got
    assert all(h["transform"] == "uppercase" for h in got), got
    # Per-variant anchors, so the Python mirror cannot drift with the JS.
    pinned = {
        "served": ["TEAM 1", "TEAM 2", "TEAM 4", "TEAM 5", "TEAM 6"],
        "lcu_names": ["Poro", "Krug", "Scuttle", "Raptor", "Wolf"],
        "markup": ["<b>Poro</b>", "Krug", "Scuttle", "Raptor", "Wolf"],
        "no_name": ["TEAM 1", "TEAM 2", "TEAM 4", "TEAM 5", "TEAM 6"],
        "nameless_id": ["TEAM 2", "TEAM 2", "TEAM 4", "TEAM 5", "Wolf"],
        "legacy_label": ["TEAM 1", "Brambleback", "TEAM 4", "TEAM 5",
                         "TEAM 6"],
    }[variant]
    assert want == pinned, (variant, want)
