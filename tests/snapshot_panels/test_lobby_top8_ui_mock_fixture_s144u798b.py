"""Pin the ui_mock Lobby fixture's top8 list to the served /api/top8 shape.

tests/snapshot_panels/test_lobby_top8_ui_mock_fixture_s144u798b.py
S144-U-798 (b), first half (s144 uiux). lobby.json "top8" was the
pre-/api/top8 row shape (games, main_role, online), which no reader in
web/js/main.js understands: _renderTop8 reads games_with_me,
preferred_role, is_online, user_tag, rank {tier, division, lp} and
summoner_level, so any read of the old rows would paint "-" games, "-"
role and every row offline.

Contract pinned here (data only; the page does not read the list yet,
that read is S144-U-800, behind the S144-U-801 baseline fit):
  - every top8 entry survives dashboard/routes_lobby_aux.py
    _sanitize_top8_entry unchanged, so it is exactly what /api/top8
    would serve;
  - at most TOP8_MAX rows, no puuid, and every riot_id is in main.js
    _TOP8_FAKE_RIOT_IDS (the s170 sim-fixture set), so a migration can
    never push one into the real store (RM-906: synthetic ids only);
  - the rows cover an empty slot, an unranked row, a tagged row, both
    online states and a member of the fixture's own party.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from dashboard.routes_lobby_aux import _sanitize_top8_entry

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "lobby.json"
_MAIN_JS = _ROOT / "web" / "js" / "main.js"
# the keys _renderTop8 reads (web/js/main.js), beside riot_id
_READ_KEYS = ("games_with_me", "preferred_role", "is_online", "user_tag")


def _fixture() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _js_const(name: str) -> str:
    src = _MAIN_JS.read_text(encoding="utf-8")
    m = re.search(name + r" = (.+?);", src, re.S)
    assert m, f"{name} not found in web/js/main.js"
    return m.group(1)


def test_fixture_top8_is_the_served_row_shape():
    """Every lobby.json top8 row is what /api/top8 would serve."""
    rows = _fixture().get("top8")
    top8_max = int(_js_const("const TOP8_MAX"))
    assert isinstance(rows, list) and 0 < len(rows) <= top8_max, rows
    for e in rows:
        assert _sanitize_top8_entry(e) == e, e
        for key in _READ_KEYS:
            assert key in e, (key, e)
        # a ranked row carries the full served rank; an unranked one the
        # summoner level _renderTop8 prints in its place
        assert ("rank" in e) != ("summoner_level" in e), e
        if "rank" in e:
            assert set(e["rank"]) == {"tier", "division", "lp"}, e
    assert "puuid" not in json.dumps(rows)


def test_fixture_top8_ids_are_the_known_synthetic_set():
    """No real player: every riot_id is a known sim-fixture id."""
    fake = set(re.findall(r'"([^"]+)"',
                          _js_const("const _TOP8_FAKE_RIOT_IDS")))
    assert fake, "empty _TOP8_FAKE_RIOT_IDS"
    for e in _fixture()["top8"]:
        assert e["riot_id"] in fake, e["riot_id"]
        assert e["summoner_name"] == e["riot_id"].split("#")[0], e


def test_fixture_top8_covers_the_row_states():
    """An empty slot, unranked, tagged, online, offline, in-party."""
    fx = _fixture()
    rows = fx["top8"]
    members = {m["riot_id"] for m in fx["lobby"]["members"]}
    assert len(rows) < int(_js_const("const TOP8_MAX"))
    assert any("rank" not in e for e in rows)
    assert any(e["user_tag"] for e in rows)
    assert {e["is_online"] for e in rows} == {True, False}
    assert any(e["riot_id"] in members for e in rows)
