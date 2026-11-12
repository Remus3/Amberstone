"""
tests/snapshot_panels/test_ds_matchup_grid_named.py
S144-U-394: the Active Match DS matchup card's enemy list is named by its
painted title, and the lane opponent row says it is the lane opponent.

Measured headless under ?ui_mock=1&mode=sr#active-match at 1920x920 (s144
uiux cycle 389), every /api/ds-matchup pairing answered: Playwright's aria
snapshot of the card (web/js/panels/ds_matchup.js _gridHtml) read

  - text: Jinx lands full combo Enemy team - lane opponent marked
  - list:
    - listitem: TOP Teemo ALL IN Jinx's swing 62%, favours Jinx
    ...
    - listitem: BOT Kai'Sa TRADE Jinx's swing 55%, favours Jinx

The title was loose text run on after the full-combo note, the list itself
had no name, and the title promised a mark ("lane opponent marked") that
only the row's tint (.is-lane) carried: nothing a screen reader reads said
which row it was (S144-U-392 FUTURE (3)).

After: the list is named by the title text (aria-label, the same string the
title paints), the painted title is aria-hidden so it is read once, and the
.is-lane row speaks "lane opponent" in a visually hidden .dsm-sr after the
champion. A role-less grid (ARAM / Arena: no lane claim, no tint) is named
"Enemy team" and no row says "lane opponent".

/api/ds-matchup is answered by page routes so nothing leaves the box; the
direct-render case hands renderDsMatchup synthetic payloads (DDragon ids,
no Riot ids). Text-first: aria snapshot, DOM attributes and boxes; no pixels.
"""
import json
from urllib.parse import parse_qs, urlparse

from tests.snapshot_panels.conftest import _WS_STUB

_PAIRS = {
    "Kaisa": (55, 0.30, 0.55, "trade", True, "A"),
    "Teemo": (62, 0.20, 0.70, "all_in", False, "A"),
    "Elise": (30, 0.60, 0.20, "back_off", False, "B"),
    "Ekko": (52, 0.40, 0.44, "even", False, "even"),
    "Blitzcrank": (51, 0.40, 0.42, "even", False, "even"),
}
_TITLE = "Enemy team - lane opponent marked"


def _payload(champ_a: str, champ_b: str) -> dict:
    swing, a_rem, b_rem, verdict, combo, favored = _PAIRS[champ_b]
    return {"ok": True, "champ_a": champ_a, "champ_b": champ_b,
            "verdict": verdict, "swing_pct": swing, "favored": favored,
            "pct_a_removed": a_rem, "pct_b_removed": b_rem,
            "a_can_full_combo": combo, "b_can_full_combo": False,
            "notes": []}


def _route(route):
    q = parse_qs(urlparse(route.request.url).query)
    a = q.get("champ_a", [""])[0]
    b = q.get("champ_b", [""])[0]
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(_payload(a, b)))


def _open(pw_browser, mock_server, size):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=size)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-matchup*", _route)
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.querySelectorAll("
        "'#csv-sugg-ds-matchup .dsm-grid-cell:not(.is-empty)').length === 5"
        " && !!document.querySelector('#csv-sugg-ds-matchup .dsm-notes')",
        timeout=10_000)
    page.evaluate("() => new Promise((r) => requestAnimationFrame("
                  "() => requestAnimationFrame(() => r())))")
    return ctx, page, errors


_GEOM = """() => {
  const host = document.getElementById('csv-sugg-ds-matchup');
  const t = host.querySelector('.dsm-grid-title');
  const tr = t.getBoundingClientRect();
  const list = host.querySelector('.dsm-grid-list');
  const cells = [...host.querySelectorAll('.dsm-grid-cell')];
  const srIn = (c) => [...c.querySelectorAll('.dsm-sr')].map((s) => {
    const r = s.getBoundingClientRect();
    return {text: s.textContent, w: r.width, h: r.height,
            pos: getComputedStyle(s).position};
  });
  return {
    titleText: t.textContent,
    titleHidden: t.getAttribute('aria-hidden'),
    titleBox: [tr.width > 0, tr.height > 0],
    titleVis: getComputedStyle(t).visibility,
    listLabel: list.getAttribute('aria-label'),
    rows: cells.map((c) => ({lane: c.classList.contains('is-lane'),
                             h: c.getBoundingClientRect().height,
                             sr: srIn(c)})),
  };
}"""


def test_the_enemy_list_is_named_by_its_title_and_read_once(
        pw_browser, mock_server):
    for size in ({"width": 1920, "height": 920},
                 {"width": 923, "height": 1280}):
        ctx, page, errors = _open(pw_browser, mock_server, size)
        try:
            aria = page.locator("#csv-sugg-ds-matchup").aria_snapshot()
            geom = page.evaluate(_GEOM)
        finally:
            page.close()
            ctx.close()
        assert not errors, errors[:3]
        assert f'- list "{_TITLE}":' in aria, (size, aria)
        # Read once: as the list's name, never again as loose text.
        assert aria.count("Enemy team") == 1, (size, aria)
        assert "- text: Jinx lands full combo\n" in aria + "\n", (size, aria)
        # Still painted: the title is visible text with a box.
        assert geom["titleText"] == _TITLE, geom
        assert geom["titleHidden"] == "true", geom
        assert geom["titleBox"] == [True, True], geom
        assert geom["titleVis"] == "visible", geom
        assert geom["listLabel"] == _TITLE, geom


def test_the_lane_row_says_it_is_the_lane_opponent(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server,
                              {"width": 1920, "height": 920})
    try:
        aria = page.locator("#csv-sugg-ds-matchup").aria_snapshot()
        geom = page.evaluate(_GEOM)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    rows = [ln.strip() for ln in aria.splitlines() if "listitem:" in ln]
    assert rows == [
        "- listitem: TOP Teemo ALL IN Jinx's swing 62%, favours Jinx",
        "- listitem: JNG Elise BACK OFF Jinx's swing 30%, favours Elise",
        "- listitem: MID Ekko EVEN Jinx's swing 52%, even",
        "- listitem: BOT Kai'Sa lane opponent TRADE Jinx's swing 55%,"
        " favours Jinx",
        "- listitem: SUP Blitzcrank EVEN Jinx's swing 51%, even",
    ], aria
    lane = [r for r in geom["rows"] if r["lane"]]
    assert len(lane) == 1, geom
    mark = [s for s in lane[0]["sr"] if s["text"] == "lane opponent"]
    assert len(mark) == 1, lane
    # Painted nowhere: a 1x1 clipped box out of flow.
    assert (mark[0]["w"], mark[0]["h"], mark[0]["pos"]) == (
        1, 1, "absolute"), mark
    for r in geom["rows"]:
        if not r["lane"]:
            assert all(s["text"] != "lane opponent" for s in r["sr"]), r
    # No reflow: the marked row is as tall as every other row.
    assert len({r["h"] for r in geom["rows"]}) == 1, geom


_ROLELESS = """async () => {
  const m = await import('/js/panels/ds_matchup.js');
  const host = document.getElementById('csv-sugg-ds-matchup');
  m.setDsMatchupScheduler(null);
  host.removeAttribute('id');
  const landed = (b, s) => ({ok: true, champ_a: 'Jinx', champ_b: b,
    verdict: 'trade', swing_pct: s, favored: 'A', pct_a_removed: 0.3,
    pct_b_removed: 0.55, notes: [], a_can_full_combo: false,
    b_can_full_combo: false});
  // ARAM / Arena: no role, so _laneOpponentIdx falls back to pick order and
  // the grid makes no lane claim (the first row still carries isLane).
  const grid = [
    {champ: 'Garen', champA: 'Jinx', role: '', isLane: true,
     payload: landed('Garen', 60)},
    {champ: 'Lulu', champA: 'Jinx', role: '', isLane: false,
     payload: landed('Lulu', 58)},
  ];
  m._resetDsMatchup();
  m.renderDsMatchup(host, grid[0].payload, grid);
  host.id = 'dsm-named-probe';
  const t = host.querySelector('.dsm-grid-title');
  return {
    titleText: t.textContent,
    titleHidden: t.getAttribute('aria-hidden'),
    listLabel: host.querySelector('.dsm-grid-list').getAttribute('aria-label'),
    laneRows: host.querySelectorAll('.dsm-grid-cell.is-lane').length,
  };
}"""


def test_a_roleless_grid_is_named_enemy_team_with_no_lane_mark(
        pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server,
                              {"width": 1920, "height": 920})
    try:
        got = page.evaluate(_ROLELESS)
        aria = page.locator("#dsm-named-probe").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got == {"titleText": "Enemy team", "titleHidden": "true",
                   "listLabel": "Enemy team", "laneRows": 0}, got
    assert '- list "Enemy team":' in aria, aria
    assert aria.count("Enemy team") == 1, aria
    assert "lane opponent" not in aria, aria
