"""
tests/snapshot_panels/test_pgr_team_column_mode_wording.py
The Post Game Review team column only names checks the game's mode runs
(session 144, lane uiux, S144-U-507; closes S144-U-505 and S144-U-498).

THE DEFECTS. dashboard/builders_last_match.py _compute_quick_review fills
the "What went wrong (team)" column:
  - S144-U-505: an Arena game with no LCU enrichment (the store row only,
    mode ARENA) got "Team data unavailable", whose why (the hover tooltip)
    promises the section "unlocks team objectives + roster signals once
    that lands" - which Arena never does: once the detail is ingested the
    same game gets the ARENA_TEAM_ROW line (S144-U-503) instead. The
    operator-side proxies ("Death count cost the team", "Sub-1 KDA") also
    fired for that Arena game, so the same game's team column changed from
    team-blame lines to "Team checks do not apply in Arena" on ingest.
  - S144-U-498: _compute_wrong_team_from_enriched's "No team-level red
    flags this match" fallback carried one why for every mode, naming
    "tower diff <4" and "no soul/baron giveaway", so the ARAM ui_mock PGR
    (the producer's own payload) told the reader in its tooltip that the
    Howling Abyss had been checked for a soul and a Baron, and a URF game
    (queue 900, which runs neither the SR objective checks nor the tower
    diff) was described as having passed them.

THE FIX. An Arena game gets the one ARENA_TEAM_ROW line with or without
enrichment (mode ARENA on the store row, or an Arena queue / CHERRY game
mode on whatever enrichment exists), and the no-red-flags why lists the
checks that mode's bucket actually ran: SR keeps its wording byte for
byte; ARAM names first blood / first tower, towers lost with none taken
back and the team kill / gold gap; any other 5v5 mode names first blood / first tower and
the kill / gold gap. The text line and the view are unchanged.

Pinned here:
  - an unenriched Arena row (mode ARENA, also with an enrichment that has
    no teams) sends exactly [ARENA_TEAM_ROW], even with 12 deaths and a
    sub-1 KDA; SR / ARAM / BRAWL rows keep "Team data unavailable" and the
    proxies (control);
  - the no-red-flags why per mode bucket: SR unchanged, ARAM and URF name
    no soul, Baron, dragon, Herald or tower diff;
  - the ARAM ui_mock fixture's team tooltip is the ARAM why (the ARAM
    producer-equality pin re-derives the whole payload);
  - the page shows the Arena line and its why for an unenriched Arena
    payload, and the ARAM mock's tooltip, at 1920x1080 and 1920x920.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ui_mock_arena_last_match_shape import _READ

ROOT = Path(__file__).resolve().parent.parent.parent
ARENA_FX = ROOT / "web" / "data" / "ui_mock" / "last_match_arena.json"
ARAM_FX = ROOT / "web" / "data" / "ui_mock" / "last_match_aram.json"
SR_FX = ROOT / "web" / "data" / "ui_mock" / "last_match_sr.json"

NO_FLAGS = "No team-level red flags this match"
SR_ONLY = ("soul", "baron", "dragon", "drake", "herald", "tower diff")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _row(mode, k=2, d=12, a=3, enriched=None):
    return {"mode": mode, "kills": k, "deaths": d, "assists": a,
            "cs": 0, "cs_per_min": 0.0, "grade": "D", "kp_pct": 20.0,
            "enriched": enriched}


def _quiet_teams(queue_id, game_mode):
    """A two-team enrichment where no heuristic trips."""
    teams = [{"team_id": t, "win": t == 100, "first_blood": t == 100,
              "first_tower": t == 100, "tower_kills": 2 if t == 100 else 1,
              "dragon_kills": 0, "baron_kills": 0, "rift_herald_kills": 0}
             for t in (100, 200)]
    return {"queue_id": queue_id, "game_mode": game_mode, "team_id": 100,
            "teams": teams, "roster": []}


# -- S144-U-505: an unenriched Arena game gets the Arena line ---------------

@pytest.mark.parametrize("enriched", [
    None,
    {},
    {"queue_id": 1750, "game_mode": "CHERRY", "teams": []},
])
def test_an_unenriched_arena_row_sends_the_arena_line(enriched):
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_quick_review)

    qr = _compute_quick_review(_row("ARENA", enriched=enriched), [])
    assert qr["wrong_team"] == [ARENA_TEAM_ROW], qr["wrong_team"]
    # A fresh copy, not the module constant.
    qr["wrong_team"][0]["text"] = "mutated"
    assert ARENA_TEAM_ROW["text"] == "Team checks do not apply in Arena"


def test_an_arena_enrichment_without_teams_is_arena_whatever_the_row_mode():
    """The store mode is the primary key, but an enrichment that names an
    Arena queue or the CHERRY mode is Arena too, even with no teams."""
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_quick_review)

    for enriched in ({"queue_id": 1700, "teams": []},
                     {"game_mode": "cherry", "teams": []}):
        qr = _compute_quick_review(_row("", enriched=enriched), [])
        assert qr["wrong_team"] == [ARENA_TEAM_ROW], (enriched, qr)


@pytest.mark.parametrize(("mode", "deaths_line"), [
    ("SR", True), ("BRAWL", True),
    # 12 deaths is under the 15-death ARAM line (S144-U-923).
    ("ARAM", False),
])
def test_unenriched_non_arena_rows_keep_the_unavailable_line(mode,
                                                             deaths_line):
    """Positive control: the same 2/12/3 line on a non-Arena row keeps the
    "Team data unavailable" line and the operator-side proxies its mode's
    death line allows."""
    from dashboard.builders_last_match import _compute_quick_review

    qr = _compute_quick_review(_row(mode), [])
    texts = [r["text"] for r in qr["wrong_team"]]
    expected = ["Team data unavailable"]
    if deaths_line:
        expected.append("Death count cost the team (12 deaths)")
    expected.append("Sub-1 KDA (0.42)")
    assert texts == expected, texts


# -- S144-U-498: the no-red-flags why names only checks the mode ran -------

def _no_flags_why(queue_id, game_mode):
    from dashboard.builders_last_match import (
        _compute_wrong_team_from_enriched)

    out = _compute_wrong_team_from_enriched(
        _quiet_teams(queue_id, game_mode), 2, 3, 4)
    assert [r["text"] for r in out] == [NO_FLAGS], out
    return out[0]["why"]


def test_the_sr_no_flags_why_is_unchanged():
    why = _no_flags_why(420, "CLASSIC")
    assert why == _load(SR_FX)["quick_review"]["wrong_team"][0]["why"]
    assert "soul/baron" in why, why


@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (450, "ARAM"), (2400, "KIWI"), (0, "ARAM"), (900, "URF"),
    (1900, "URF"), (0, "")])
def test_a_non_sr_no_flags_why_names_no_sr_objective(queue_id, game_mode):
    why = _no_flags_why(queue_id, game_mode)
    low = why.lower()
    for word in SR_ONLY:
        assert word not in low, (queue_id, game_mode, word, why)
    assert "first blood" in low and "first tower" in low, why
    assert "gold/kill gap" in low, why
    assert why.isascii(), why


def test_the_aram_no_flags_why_names_the_tower_trade_check():
    """ARAM runs one check the other bucket does not: towers lost with
    none taken back ("Lost every tower trade")."""
    aram = _no_flags_why(450, "ARAM")
    other = _no_flags_why(900, "URF")
    assert "taken back" in aram.lower(), aram
    assert "taken back" not in other.lower(), other


def test_the_aram_mock_carries_the_aram_why():
    wt = _load(ARAM_FX)["quick_review"]["wrong_team"]
    assert [r["text"] for r in wt] == [NO_FLAGS], wt
    assert wt[0]["why"] == _no_flags_why(450, "ARAM"), wt


# -- The page --------------------------------------------------------------

def _render(mock_server, pw_browser, mode, body, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if body is not None:
        page.route(f"**/data/ui_mock/last_match_{mode}.json*",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body=body))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const t = document.getElementById('lm-mode-tag');"
            " const v = t ? t.textContent.trim() : '';"
            " return v !== '' && v !== '-'; })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return r


@pytest.mark.parametrize("height", [1080, 920])
def test_the_page_shows_the_arena_line_for_an_unenriched_arena_game(
        mock_server, pw_browser, height):
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_quick_review)

    fx = copy.deepcopy(_load(ARENA_FX))
    fx["match"]["enriched"] = None
    fx["match"]["gold_share_pct"] = None
    fx["match"]["dmg_share_pct"] = None
    fx["quick_review"] = _compute_quick_review(fx["match"], [])
    assert fx["quick_review"]["wrong_team"] == [ARENA_TEAM_ROW]
    r = _render(mock_server, pw_browser, "arena", json.dumps(fx), height)
    assert r["tag"] == "ARENA", r
    assert r["qrWrong"] == [ARENA_TEAM_ROW["text"]], r
    assert r["qrWrongTip"] == [ARENA_TEAM_ROW["why"]], r
    assert r["pageOverflow"] <= 0, r


@pytest.mark.parametrize("height", [1080, 920])
def test_the_aram_mock_tooltip_names_no_sr_objective(
        mock_server, pw_browser, height):
    r = _render(mock_server, pw_browser, "aram", None, height)
    assert r["qrWrong"] == [NO_FLAGS], r
    assert r["qrWrongTip"] == [_no_flags_why(450, "ARAM")], r
    for word in SR_ONLY:
        assert word not in r["qrWrongTip"][0].lower(), (word, r)
