"""
tests/snapshot_panels/test_patch_impact_row_spoken.py
S144-U-399 (s144 uiux): the Session view PATCH card is a named list of
champions, and each champion row speaks its games, its win rate and what
moved in words. A champion with nothing changed says "no changes", an
absent win rate is "not available", and the card's "-" sentinels are
never read as a bare dash.

WHY. web/js/panels/patch_impact.js _champRow painted each champion as
three plain divs (name + "81g" | "65%" | chips or a "-" sentinel) inside
a plain div. MEASURED on the prior tree (Playwright aria snapshot,
/?ui_mock=1#session, /api/patch-impact routed to the
patch_impact.test.mjs payload shape, 1920x920): the rows were no list and
no items, one run per row, "Jinx 81g 65% 1 stat 1 ability ...", the games
count read "81 g", a zero-change champion read "Tristana 61g 71% -", a
null win rate read "-", a nameless champion "-", and with no patch pair
the head read "PATCH - from -".

Fix: .pi-rows is role=list named "Changes for your champions", each row a
listitem whose painted cells stay drawn but aria-hidden beside ONE
visually hidden run (one run, because Chromium pads an absolute box with
spaces): "Jinx, 81 games, 65% win rate, 1 stat change, 1 ability change,
1 build change, 1 item change"; "Tristana, 61 games, 71% win rate, no
changes"; "unknown champion, 1 game, win rate not available, no
changes". A head patch that is absent paints "-" and is spoken "not
available"; so is the quoted "-" of the no-reason empty line. Paint is
unchanged.

Drive path: /?ui_mock=1#session with /api/patch-impact routed (the
recipe of test_session_text_contrast).
"""
import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

# Synthetic champions in the patch_impact.test.mjs shape (ids and names are
# DDragon champions, not players; no game, match or player id anywhere).
_JINX = {
    "champion_id": 222, "champion": "Jinx", "name": "Jinx",
    "games": 81, "wins": 53, "winrate": 65.1, "play_share": 4.0,
    "change_count": 5,
    "champion_changes": [{"field": "stats.attackdamage", "old": 59,
                          "new": 57}],
    "ability_changes": [{"key": "Q", "field": "cooldown", "old": [0.9],
                         "new": [0.8]}],
    "build_changes": [{"archetype": "balanced", "old": ["3153", "3031"],
                       "new": ["3153", "3095"]}],
    "item_changes": [
        {"item_id": "3153", "name": "Blade of the Ruined King",
         "fields": [{"field": "gold.total", "old": 3200, "new": 3100}]},
        {"item_id": "3031", "name": "Infinity Edge",
         "fields": [{"field": "stats.crit", "old": 25, "new": 20}]},
    ],
}
_QUIET = {
    "champion_id": 18, "champion": "Tristana", "name": "Tristana",
    "games": 61, "wins": 40, "winrate": 71.4, "play_share": 3.0,
    "change_count": 0, "champion_changes": [], "ability_changes": [],
    "build_changes": [], "item_changes": [],
}
_NAMELESS = {
    "champion_id": 99999, "champion": None, "name": None,
    "games": 1, "wins": 0, "winrate": None, "play_share": None,
    "change_count": 0, "champion_changes": [], "ability_changes": [],
    "build_changes": [], "item_changes": [],
}
_PATCH = {
    "ok": True, "mode": "aram", "old_patch": "16.13.1",
    "new_patch": "16.14.1", "n_matches": 2044, "changed_items": 8,
    "reason": None, "champions": [_JINX, _QUIET, _NAMELESS],
}

_READ = """() => {
  const host = document.getElementById('patch-impact-card');
  const list = host.querySelector('.pi-rows');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.pi-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const box = (el) => {
    const b = el.getBoundingClientRect();
    return [b.x, b.y, b.width, b.height].map((v) => Math.round(v * 100) / 100);
  };
  const rows = [...host.querySelectorAll('.pi-row')].map((row) => ({
    role: row.getAttribute('role'),
    painted: vis(row),
    sr: [...row.querySelectorAll('.pi-sr')].map((n) => n.textContent),
    hidden: [...row.children].filter((n) => !n.classList.contains('pi-sr'))
      .map((n) => n.getAttribute('aria-hidden')),
    boxes: ['.pi-champ', '.pi-wr', '.pi-chips']
      .map((s) => box(row.querySelector(s))),
  }));
  const srBoxes = [...host.querySelectorAll('.pi-sr')].map((n) => {
    const b = n.getBoundingClientRect();
    return [b.width, b.height, getComputedStyle(n).position];
  });
  const head = host.querySelector('.session-card-head');
  const empty = host.querySelector('.pi-empty');
  return {
    listRole: list ? list.getAttribute('role') : null,
    listName: list ? list.getAttribute('aria-label') : null,
    rows, srBoxes,
    head: head ? vis(head) : null,
    empty: empty ? vis(empty) : null,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _read(mock_server, pw_browser, body, width=1920, height=920,
          ready=".pi-row"):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/patch-impact", lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(body)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#session",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(f"#patch-impact-card {ready}",
                               state="visible", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#patch-impact-card").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _lines(snap):
    return [ln.strip() for ln in snap.splitlines()]


def test_the_rows_are_a_named_list_of_champions(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _PATCH)
    assert r["listRole"] == "list", r
    assert r["listName"] == "Changes for your champions", r
    assert [x["role"] for x in r["rows"]] == ["listitem"] * 3, r["rows"]
    assert '- list "Changes for your champions":' in _lines(snap), snap
    assert not errors, errors[:3]


def test_each_row_speaks_games_win_rate_and_changes(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _PATCH)
    # S144-U-402: each run also says the play share, and a changed row
    # nests its hidden detail list, so the run is read from the row (its
    # first hidden box) and found in the tree, not parsed from listitem
    # lines (the detail lines are listitems too).
    items = [x["sr"][0] for x in r["rows"]]
    assert items == [
        "Jinx, 81 games, 4% of your games this mode, 65% win rate, "
        "1 stat change, 1 ability change, 1 build change, 2 item changes",
        "Tristana, 61 games, 3% of your games this mode, 71% win rate, "
        "no changes",
        "unknown champion, 1 game, win rate not available, no changes",
    ], r["rows"]
    flat = _lines(snap)
    assert f"- text: {items[0]}" in flat, snap
    assert f"- listitem: {items[1]}" in flat, snap
    assert f"- listitem: {items[2]}" in flat, snap
    # No bare dash and no "<n>g" games count reaches the tree from a row.
    assert not [i for i in items if "-" in i], items
    assert not [i for i in items if re.search(r"\d+g\b", i)], items
    assert not errors, errors[:3]


def test_the_rows_still_paint_their_sentinels(mock_server, pw_browser):
    r, _, errors = _read(mock_server, pw_browser, _PATCH)
    assert [x["painted"] for x in r["rows"]] == [
        "Jinx81g65%1 stat1 ability1 build2 item",
        "Tristana61g71%-",
        "-1g--",
    ], r["rows"]
    # Every painted cell is hidden from the tree; ONE hidden run per row,
    # plus (S144-U-402) the hidden detail list on the one changed row.
    for x in r["rows"]:
        assert x["hidden"] == ["true", "true", "true"], x
    assert [len(x["sr"]) for x in r["rows"]] == [2, 1, 1], r["rows"]
    # Every hidden word is a 1px clipped absolute box: drawn nowhere
    # (3 runs, 1 detail list, the caption's spoken "crossed with").
    assert len(r["srBoxes"]) == 5, r["srBoxes"]
    for w, h, pos in r["srBoxes"]:
        assert w <= 1 and h <= 1 and pos == "absolute", r["srBoxes"]
    assert not errors, errors[:3]


def test_an_absent_patch_pair_is_spoken_not_available(mock_server, pw_browser):
    body = dict(_PATCH, old_patch=None, new_patch=None, champions=[],
                reason="fewer than two patch snapshots on disk")
    r, snap, errors = _read(mock_server, pw_browser, body, ready=".pi-empty")
    assert r["head"] == "PATCH -from -", r
    flat = " ".join(_lines(snap))
    assert "PATCH not available from not available" in flat, snap
    assert "PATCH -" not in flat and "from -" not in flat, snap
    assert r["listRole"] is None and r["rows"] == [], r
    assert not errors, errors[:3]


def test_the_no_reason_empty_line_speaks_its_dash(mock_server, pw_browser):
    body = dict(_PATCH, champions=[], reason=None)
    r, snap, errors = _read(mock_server, pw_browser, body, ready=".pi-empty")
    assert r["empty"] == ('No played champion has enough games yet - "-" '
                          'until the corpus clears.'), r
    flat = " ".join(_lines(snap))
    assert "not available until the corpus clears." in flat, snap
    assert '"-"' not in flat and '\\"-\\"' not in flat, snap
    assert not errors, errors[:3]


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_rows_paint_as_before(mock_server, pw_browser, width, height):
    r, _, errors = _read(mock_server, pw_browser, _PATCH,
                         width=width, height=height)
    # name | win rate | chips left to right on one line, nothing sideways.
    for x in r["rows"]:
        champ, wr, chips = x["boxes"]
        assert champ[0] < wr[0] < chips[0], x
        assert abs(champ[1] - wr[1]) <= 4, x
    assert r["overflow"] <= 0, r["overflow"]
    assert not errors, errors[:3]
