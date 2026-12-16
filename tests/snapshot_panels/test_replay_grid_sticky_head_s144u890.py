"""
tests/snapshot_panels/test_replay_grid_sticky_head_s144u890.py
S144-U-890 (s144 uiux): on a 16-player Arena replay the scoreboard head
stays in view while the main pane scrolls through the rows.

S144-U-879 made `.replay-grid-wrap` (web/css/panels/primitives.css) grow
with its rows (flex: 1 0 auto), so the scoreboard no longer scrolls on y
inside `.replay-main-pane`; the pane's one scrollbar reaches every player.
But the head cells are `position: sticky; top: 0`, and a sticky box sticks
to its NEAREST scroll container. The wrap keeps `overflow: auto` for the
sideways scroll (RM-1777), so it is still that container, and it never
scrolls on y any more: the head is sticky to a box that does not move, and
it scrolls away with the pane like a plain row.

Ten rows hide it: the Normal Draft mock match (586 px of rows) ends inside
the 727 px pane at 1920x920, so the head is still on screen at the pane's
end. A real Arena game has 16 players. MEASURED (headless Chromium,
/?ui_mock=1#replay, the Arena match given 16 participants) before the fix:
at 1920x920 and 1280x800, scrolled to the last player, the head sat above
the pane's top edge, out of view, with six or more player rows on screen
under no column names.

The 16 rows are rooted in a real map-30 game in data/rewind_history.db
(queue 1700, read-only, 2026-12-16): its 16 participant rows give the
champion id / name, team_id (the store writes 100 or 200 for every queue,
S144-U-782) and win, and its frames at 0 and 300061 ms give each player's
level, total gold and cs (minions + jungle). Player names are synthetic and
no match id, puuid or Riot ID is copied (RM-906). The served replay.json is
the tracked fixture with only the Arena match's participants and snapshots
swapped, through a route on that one path; the tracked file is unchanged.

The fix: where the table fits the wrap (no sideways scroll) the wrap is
`overflow: clip`, which is not a scroll container, so the head sticks to
the pane; where the table is wider than the wrap it keeps `overflow: auto`
and its sideways scroll. dev.js marks the wrap `data-xscroll` from a
ResizeObserver on the wrap and its table.
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels._route_match import on_path
from tests.snapshot_panels.test_focus_ring_token_sites import _new_page
from tests.snapshot_panels.test_replay_timeline_rows_and_grid_reach import _settle_layout

_FIXTURE = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock" / "replay.json"
_ARENA_ID = "MOCK_ARENA_LOSS_OVERFLOW_LONG_NAME_FOR_ELLIPSIS_TEST"

# (participant_id, team_id, champion_id, champion_name, win) - the real game.
_PARTS = [
    (1, 100, 122, "Darius", True),
    (2, 100, 79, "Gragas", True),
    (3, 200, 24, "Jax", False),
    (4, 200, 254, "Vi", False),
    (5, 100, 420, "Illaoi", True),
    (6, 100, 86, "Garen", True),
    (7, 100, 202, "Jhin", True),
    (8, 100, 92, "Riven", True),
    (9, 200, 200, "Belveth", False),
    (10, 100, 50, "Swain", True),
    (11, 100, 36, "DrMundo", True),
    (12, 200, 50, "Swain", False),
    (13, 200, 33, "Rammus", False),
    (14, 200, 236, "Lucian", False),
    (15, 200, 143, "Zyra", False),
    (16, 200, 54, "Malphite", False),
]
# Frame at 300061 ms: participant_id -> (level, total_gold, cs).
_FRAME5 = {
    1: (7, 1515, 0),
    2: (7, 1511, 0),
    3: (7, 1250, 0),
    4: (7, 1250, 0),
    5: (7, 1500, 1),
    6: (7, 1500, 0),
    7: (7, 1750, 0),
    8: (7, 1750, 0),
    9: (7, 1512, 0),
    10: (7, 1756, 0),
    11: (7, 1762, 0),
    12: (7, 1500, 0),
    13: (7, 1500, 0),
    14: (7, 1000, 0),
    15: (7, 1000, 0),
    16: (7, 1500, 0),
}


def _sixteen_row_fixture():
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    arena = next(m for m in data["matches"] if m["match_id"] == _ARENA_ID)
    arena["participants"] = [
        {
            "participant_id": pid,
            "team_id": team,
            "champion_id": cid,
            "champion_name": name,
            "summoner_name": f"ArenaPlayer{pid:02d}",
            "team_won": win,
        }
        for pid, team, cid, name, win in _PARTS
    ]
    arena["snapshots"] = [
        {
            "timestamp_ms": 0,
            "minute": 0,
            "entries": [{"participant_id": p[0], "level": 3, "total_gold": 0, "cs": 0, "items": []} for p in _PARTS],
        },
        {
            "timestamp_ms": 300061,
            "minute": 5,
            "entries": [
                {"participant_id": pid, "level": lv, "total_gold": g, "cs": cs, "items": []}
                for pid, (lv, g, cs) in _FRAME5.items()
            ],
        },
    ]
    return json.dumps(data)


def _alpha(color):
    """Alpha of a computed color: rgb() / rgba() commas, or the slash form
    every other function (oklch(), color()) uses; no alpha part = 1."""
    c = color.strip()
    if c == "transparent":
        return 0.0
    if "/" in c:
        a = c.rsplit("/", 1)[1].strip().rstrip(")").strip()
        return float(a[:-1]) / 100 if a.endswith("%") else float(a)
    if c.startswith("rgba("):
        return float(c[5:-1].split(",")[3])
    return 1.0


def _open_arena(pw_browser, mock_server, vp):
    ctx, page, errors = _new_page(pw_browser, mock_server, vp)
    body = _sixteen_row_fixture()
    ctx.route(
        on_path("/data/ui_mock/replay.json"),
        lambda r: r.fulfill(status=200, content_type="application/json", body=body),
    )
    page.goto(mock_server.url + "/?ui_mock=1#replay", wait_until="domcontentloaded", timeout=15_000)
    sel = f'#replay-match-list .replay-match-row[data-match-id="{_ARENA_ID}"]'
    page.wait_for_selector(sel, timeout=10_000)
    page.click(sel)
    page.wait_for_function(
        "() => document.querySelectorAll('#replay-grid-body tr:not(:has(td.home-empty))').length === 16",
        timeout=10_000,
    )
    _settle_layout(page)
    return ctx, page, errors


# Scroll the PANE (never the wrap) to `st` and report the head and the rows
# against the pane's visible box.
_AT = """
(st) => {
  const w = document.querySelector('.replay-grid-wrap');
  // The box the page scrolls the scoreboard in: the pane, or below 720 px
  // (RM-1785, the pane no longer scrolls) the view section.
  const pane = document.querySelector('.replay-main-pane');
  const p = /(auto|scroll)/.test(getComputedStyle(pane).overflowY)
    ? pane : pane.closest('.view-section');
  const table = w.querySelector('table');
  p.scrollTop = st;
  const pb = p.getBoundingClientRect();
  const top = pb.top + p.clientTop;
  const bottom = Math.min(innerHeight, top + p.clientHeight);
  const th = w.querySelector('thead th');
  const h = th.getBoundingClientRect();
  const rows = [...w.querySelectorAll('tbody tr')];
  const last = rows[rows.length - 1].getBoundingClientRect();
  const onScreen = rows.filter(r => {
    const b = r.getBoundingClientRect();
    return b.bottom > top + 1 && b.top < bottom - 1;
  }).length;
  // The pinned head must be the first thing under the scroller's top edge:
  // no row may show in a strip above it.
  const above = document.elementFromPoint(h.left + h.width / 2, top + 1);
  const hit = document.elementFromPoint(h.left + h.width / 2, h.top + h.height / 2);
  return {
    rows: rows.length, st: p.scrollTop,
    psh: p.scrollHeight, pch: p.clientHeight,
    top, bottom, headTop: h.top, headBottom: h.bottom,
    wrapTop: w.getBoundingClientRect().top,
    lastTop: last.top, lastBottom: last.bottom, onScreen,
    headHit: !!(hit && th.contains(hit)),
    aboveIsRow: !!(above && above.closest('tbody')),
    scroller: p === pane ? 'pane' : 'view',
    headBg: getComputedStyle(th).backgroundColor,
    tableW: table.getBoundingClientRect().width, wrapCw: w.clientWidth,
    wsw: w.scrollWidth, wsh: w.scrollHeight, wch: w.clientHeight,
    overflowX: getComputedStyle(w).overflowX, xscroll: w.dataset.xscroll || null,
  };
}
"""

# Viewports where the 7-column table fits its wrap (measured: 1424 in 1424 at
# 1920x920, 784 in 784 at 1280x800); there the head can follow the pane. At
# 720 wide (RM-1785) the view section scrolls instead, and the head follows it.
_FIT = [(1920, 920), (1280, 800), (720, 900)]


@pytest.mark.parametrize("vp", _FIT, ids=lambda v: f"{v[0]}x{v[1]}")
def test_head_stays_in_view_at_the_last_player(mock_server, pw_browser, vp):
    ctx, page, errors = _open_arena(pw_browser, mock_server, vp)
    try:
        m = page.evaluate(_AT, 10**6)
        # Premise: 16 rows, the pane scrolls, the table fits, the scoreboard
        # does not scroll on y inside the pane (S144-U-879), and the head's
        # own row position has gone above the pane's top edge.
        assert m["rows"] == 16, m
        assert m["psh"] > m["pch"], m
        assert m["tableW"] <= m["wrapCw"] + 1, f"case vacuous, table scrolls sideways: {m}"
        assert m["wsh"] <= m["wch"] + 1, m
        assert m["wrapTop"] < m["top"] - 40, f"head never left its place, case vacuous: {m}"
        assert m["lastBottom"] <= m["bottom"] + 1, m
        # The head is in view at the pane's top edge, over the rows.
        assert m["top"] - 1 <= m["headTop"] <= m["top"] + 2, (
            f"the scoreboard head scrolled out of view with the pane: head top {m['headTop']}, pane top {m['top']}: {m}"
        )
        assert m["headHit"], f"a row paints over the pinned head: {m}"
        assert not m["aboveIsRow"], f"a row shows above the pinned head: {m}"
        assert m["scroller"] == ("view" if vp[0] <= 720 else "pane"), m
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("vp", _FIT, ids=lambda v: f"{v[0]}x{v[1]}")
def test_head_rests_in_place_and_is_opaque(mock_server, pw_browser, vp):
    ctx, page, errors = _open_arena(pw_browser, mock_server, vp)
    try:
        m = page.evaluate(_AT, 0)
        # At rest the head sits on its own row, not pulled to the pane top.
        assert abs(m["headTop"] - m["wrapTop"]) <= 1, m
        # Rows slide under a pinned head: it must be opaque to stay legible.
        assert _alpha(m["headBg"]) >= 0.999, f"pinned head is see-through: {m['headBg']}"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_sideways_scroll_kept_where_the_table_is_wider(mock_server, pw_browser):
    # Control (RM-1777): at 923x1280 the table is wider than the wrap, which
    # keeps scrolling it sideways (a scroll container, data-xscroll true).
    ctx, page, errors = _open_arena(pw_browser, mock_server, (923, 1280))
    try:
        m = page.evaluate(_AT, 0)
        assert m["tableW"] > m["wrapCw"] + 1, m
        assert m["wsw"] > m["wrapCw"], m
        assert m["overflowX"] == "auto", m
        assert m["xscroll"] == "true", m
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_resize_flips_the_wrap_between_scroll_and_clip(mock_server, pw_browser):
    # The mark follows the layout, not the load: narrow then widen the window.
    ctx, page, errors = _open_arena(pw_browser, mock_server, (923, 1280))
    try:
        assert page.evaluate(_AT, 0)["xscroll"] == "true"
        page.set_viewport_size({"width": 1920, "height": 920})
        _settle_layout(page)
        m = page.evaluate(_AT, 10**6)
        assert m["xscroll"] == "false", m
        assert m["overflowX"] == "clip", m
        assert m["top"] - 1 <= m["headTop"] <= m["top"] + 2, m
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
