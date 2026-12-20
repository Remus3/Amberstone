"""S144-U-746: the ARAM balance grid names every champion the way a person reads it.

tests/snapshot_panels/test_aram_balance_display_names_s144u746.py

The ARAM balance grid (#aram-balance-panel, web/js/panels/aram_balance.js)
renders on the dashboard Active Match view and as the in-game overlay widget
w-arambalance. Each row keys on the canonical DDragon id (the
/api/aram-balance map key), and before this pin it PAINTED that id as the
champion's name: "LeeSin", "MonkeyKing", "DrMundo", "Kaisa", "TahmKench",
"Nunu", "Khazix", "Leblanc", "Renata", "MissFortune" - 21 of the 173 ids in
the shipped champions_index.json differ from the name champ select, the GPI
radar and the game itself show ("Lee Sin", "Wukong", "Dr. Mundo", "Kai'Sa",
...). Wukong read as "MonkeyKing" on the one surface that sits beside the
game's own scoreboard.

The contract pinned here, on the real page (headless Chromium, ui_mock ARAM
fixture with a roster of renamed champions, the /api/aram-balance map stubbed
with real 16.23.1 modifiers for them):
- every row's painted name is items_index.champDisplayName(id), on the
  dashboard and on the overlay; no row is dropped and the order (YOU, then
  the roster) is unchanged;
- a grid painted before champions_index.json lands (only the self row
  resolves, by its direct map hit) repaints with the display name once the
  index arrives, instead of keeping the id for the whole game;
- on the overlay (the 620px w-arambalance frame) every row, name and chip
  stays inside the frame's width and a name never breaks across lines; the
  panel scrolls vertically (overflow-y auto, 320px), so a lower row past the
  frame's bottom is by design and is not graded. Measured headless against
  the parent JS with this roster: every row's height and top are unchanged
  (the longest name, "Nunu & Willump", is 127px on one line).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_ARAM_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "active_match_aram.json"
_WID = "w-arambalance"

# The fixture's ten players, re-cast as champions whose display name differs
# from their DDragon id (fixture order: 5 ORDER, then 5 CHAOS; the first is
# the operator). Synthetic players; the champions are only names.
_ROSTER = [
    ("Lee Sin", "LeeSin"),
    ("Wukong", "MonkeyKing"),
    ("Dr. Mundo", "DrMundo"),
    ("Kai'Sa", "Kaisa"),
    ("Tahm Kench", "TahmKench"),
    ("Nunu & Willump", "Nunu"),
    ("Kha'Zix", "Khazix"),
    ("LeBlanc", "Leblanc"),
    ("Renata Glasc", "Renata"),
    ("Miss Fortune", "MissFortune"),
]

# Real 16.23.1 ARAM modifiers (core.aram_balance_context.balance_grid_map,
# read 2026-12-05) for that roster. MonkeyKing carries none this patch, so
# its row reads "no ARAM changes".
_BALANCE_MAP = {
    "ok": True,
    "patch": "16.23.1",
    "champions": {
        "LeeSin": {"aramDamageDealt": 1.05, "aramDamageTaken": 0.95,
                   "aramHealing": 1.1, "aramShielding": 1.2},
        "DrMundo": {"aramDamageDealt": 0.9, "aramDamageTaken": 1.05,
                    "aramHealing": 0.9},
        "Kaisa": {"aramDamageTaken": 0.9, "aramAttackSpeed": 1.025},
        "TahmKench": {"aramDamageTaken": 1.05},
        "Nunu": {"aramDamageDealt": 1.1, "aramDamageTaken": 0.9,
                 "aramHealing": 1.1, "aramShielding": 1.2,
                 "aramTenacity": 1.2},
        "Khazix": {"aramDamageDealt": 1.1, "aramDamageTaken": 0.9,
                   "aramHealing": 1.2, "aramTenacity": 1.2},
        "Leblanc": {"aramDamageDealt": 1.1, "aramDamageTaken": 0.9,
                    "aramAbilityHaste": 20.0},
        "Renata": {"aramDamageDealt": 0.95, "aramDamageTaken": 1.05},
        "MissFortune": {"aramDamageDealt": 0.95, "aramDamageTaken": 1.05},
    },
}

_NAMES = """
() => Array.from(document.querySelectorAll('#aram-balance-panel .ab-row'))
  .map((r) => ({
    kind: (r.querySelector('.ab-kind') || {}).textContent || null,
    name: (r.querySelector('.ab-name') || {}).textContent || null,
  }))
"""

# Overlay geometry: every row, name and chip box against the widget frame's
# left and right edges, and the name's line count (its height over its line
# height).
_BOXES = """
(wid) => {
  const w = document.querySelector('.ovx-widget[data-ovx-id="' + wid + '"]');
  const wb = w.getBoundingClientRect();
  const out = [];
  for (const el of w.querySelectorAll('.ab-row, .ab-name, .ab-chip')) {
    const b = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    out.push({cls: el.className, text: el.textContent.slice(0, 32),
              left: b.left - wb.left, right: wb.right - b.right,
              lines: el.classList.contains('ab-name')
                ? Math.round(b.height / parseFloat(cs.lineHeight)) : 1});
  }
  return out;
}
"""


def _fixture(roster=True):
    fx = json.loads(_ARAM_FIXTURE.read_text(encoding="utf-8"))
    fx["coach"]["champion"] = _ROSTER[0][0]
    players = fx["liveclient"]["allPlayers"]
    assert len(players) == len(_ROSTER), "the ARAM fixture roster changed"
    for pl, (name, cid) in zip(players, _ROSTER):
        pl["championName"] = name
        pl["rawChampionName"] = "game_character_displayname_" + cid
    if not roster:
        fx["coach"]["champion"] = "LeeSin"
        fx["liveclient"]["allPlayers"] = []
    return json.dumps(fx)


# S144-U-1025: at the default layout this roster runs past the overlay grid's
# room and takes the compact rows. With the two cues under the grid hidden it
# has room for the full rows, which the S144-U-868 / -870 pins measure.
FULL_ROWS = {"w-callouts": {"hidden": True}, "w-nextbuy": {"hidden": True}}


def _open(pw_browser, mock_server, *, overlay, roster=True, hold_index=False,
          layout=None):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    body = _fixture(roster)
    ctx.route("**/data/ui_mock/active_match_aram.json",
              lambda route: route.fulfill(
                  status=200, content_type="application/json", body=body))
    ctx.route("**/api/aram-balance",
              lambda route: route.fulfill(
                  status=200, content_type="application/json",
                  body=json.dumps(_BALANCE_MAP)))
    held = []
    if hold_index:
        ctx.route("**/data/champions_index.json*",
                  lambda route: held.append(route))
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if layout is not None:
        page.add_init_script("localStorage.setItem('rc-overlay-layout', "
                             + json.dumps(json.dumps(layout)) + ");")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if overlay:
        url = mock_server.url + "/?ui_mock=1&mode=aram&overlay=1"
    else:
        url = mock_server.url + "/?ui_mock=1&mode=aram#active-match"
    page.goto(url, wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors, held


@pytest.mark.parametrize("overlay", [False, True], ids=["dashboard", "overlay"])
def test_every_row_names_its_champion_as_a_person_reads_it(
        mock_server, pw_browser, overlay):
    ctx, page, errors, _ = _open(pw_browser, mock_server, overlay=overlay)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#aram-balance-panel .ab-row').length"
            f" >= {len(_ROSTER)}", timeout=10_000)
        page.wait_for_timeout(300)
        rows = page.evaluate(_NAMES)
        boxes = page.evaluate(_BOXES, _WID) if overlay else []
    finally:
        ctx.close()

    want_kinds = ["YOU"] + ["ALLY"] * 4 + ["ENEMY"] * 5
    assert [r["kind"] for r in rows] == want_kinds, rows
    assert [r["name"] for r in rows] == [n for n, _ in _ROSTER], (
        "each row must paint the champion's display name, never its DDragon "
        f"id; got {[r['name'] for r in rows]}")
    for b in boxes:
        for edge in ("left", "right"):
            assert b[edge] >= -0.5, f"{b['cls']} leaves the frame: {b}"
        assert b["lines"] == 1, f"a name breaks across lines: {b}"
    if overlay:
        assert len([b for b in boxes if "ab-name" in b["cls"]]) == len(_ROSTER)
    assert errors == [], errors


def test_a_grid_painted_before_the_champion_index_repaints_its_names(
        mock_server, pw_browser):
    """Only the self row (a direct map hit) can paint before
    champions_index.json lands; when the index arrives that row must take
    its display name, not keep the id for the rest of the game."""
    ctx, page, errors, held = _open(
        pw_browser, mock_server, overlay=False, roster=False, hold_index=True)
    try:
        page.wait_for_function(
            "(document.querySelector('#aram-balance-panel .ab-name') || {})"
            ".textContent === 'LeeSin'", timeout=10_000)
        assert held, "the champion index request was not held"
        before = page.evaluate(_NAMES)
        index = (_REPO / "web" / "data" / "champions_index.json").read_text(
            encoding="utf-8")
        for route in held:
            route.fulfill(status=200, content_type="application/json",
                          body=index)
        page.wait_for_function(
            "(document.querySelector('#aram-balance-panel .ab-name') || {})"
            ".textContent === 'Lee Sin'", timeout=8_000)
        after = page.evaluate(_NAMES)
    finally:
        ctx.close()
    assert before == [{"kind": "YOU", "name": "LeeSin"}], before
    assert after == [{"kind": "YOU", "name": "Lee Sin"}], after
    assert errors == [], errors
