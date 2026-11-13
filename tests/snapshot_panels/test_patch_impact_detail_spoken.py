"""
tests/snapshot_panels/test_patch_impact_detail_spoken.py
S144-U-402 (s144 uiux): the Session view PATCH card speaks what its
title= tooltips hold. Each champion row's spoken run carries the play
share ("4% of your games this mode"), a champion with changes carries a
visually hidden list named "What changed for Jinx" with one spoken line
per change ("stat: stats attackdamage from 59 to 57"), capped like the
tooltip, and the caption's painted "x" is spoken "crossed with".

WHY. After S144-U-399 the rows spoke their games, win rate and change
COUNTS, but the change DETAIL ("stats.attackdamage: 59 -> 57") lived only
in the chips' title= tooltips and the play share only in the champion
cell's title=. MEASURED on the prior tree (Playwright aria snapshot,
/?ui_mock=1#session, /api/patch-impact routed to the U-399 payload,
1920x920): no change detail and no play share reached the tree at all,
and the caption read "Snapshot diff x your own", the "x" spoken as a
letter.

Paint is unchanged: the hidden list and the hidden caption words are
1px clipped absolute boxes, the chips keep their title= tooltips for the
mouse. Keyboard-visible detail is a FUTURE row, not this slice.

Drive path: /?ui_mock=1#session with /api/patch-impact routed (the
recipe of test_patch_impact_row_spoken).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_patch_impact_row_spoken import _PATCH, _QUIET

_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

_READ = """() => {
  const host = document.getElementById('patch-impact-card');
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
    painted: vis(row),
    details: [...row.querySelectorAll('ul.pi-detail')].map((u) => ({
      name: u.getAttribute('aria-label'),
      lines: [...u.querySelectorAll('li')].map((li) => li.textContent),
    })),
    chipTips: [...row.querySelectorAll('.pi-chip')]
      .map((n) => n.getAttribute('title')),
    champTip: row.querySelector('.pi-champ').getAttribute('title'),
    boxes: ['.pi-champ', '.pi-wr', '.pi-chips']
      .map((s) => box(row.querySelector(s))),
  }));
  const srBoxes = [...host.querySelectorAll('.pi-sr')].map((n) => {
    const b = n.getBoundingClientRect();
    return [n.tagName, b.width, b.height, getComputedStyle(n).position];
  });
  const cap = host.querySelector('.pi-caption');
  return {
    rows, srBoxes,
    caption: cap ? vis(cap) : null,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _read(mock_server, pw_browser, body, width=1920, height=920):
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
        page.wait_for_selector("#patch-impact-card .pi-row",
                               state="visible", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#patch-impact-card").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _lines(snap):
    return [ln.strip() for ln in snap.splitlines()]


def _unquote(s):
    return s[1:-1] if len(s) > 1 and s[0] == s[-1] == '"' else s


def test_each_run_speaks_the_play_share(mock_server, pw_browser):
    _, snap, errors = _read(mock_server, pw_browser, _PATCH)
    lines = _lines(snap)
    assert ("- text: Jinx, 81 games, 4% of your games this mode, 65% win "
            "rate, 1 stat change, 1 ability change, 1 build change, 2 item "
            "changes") in lines, snap
    assert ("- listitem: Tristana, 61 games, 3% of your games this mode, "
            "71% win rate, no changes") in lines, snap
    # No play share in the payload: the run leaves it out.
    assert ("- listitem: unknown champion, 1 game, win rate not available, "
            "no changes") in lines, snap
    assert not errors, errors[:3]


def test_a_changed_champion_speaks_every_change(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _PATCH)
    want = [
        "stat: stats attackdamage from 59 to 57",
        "ability: Q cooldown from 0.9 to 0.8",
        "build: balanced from 2 items to 2 items",
        "item: Blade of the Ruined King, gold total changed",
        "item: Infinity Edge, stats crit changed",
    ]
    assert r["rows"][0]["details"] == [
        {"name": "What changed for Jinx", "lines": want}], r["rows"][0]
    lines = _lines(snap)
    at = lines.index('- list "What changed for Jinx":')
    spoken = [_unquote(ln[len("- listitem: "):])
              for ln in lines[at + 1:at + 1 + len(want)]]
    assert spoken == want, snap
    # Words, not the tooltip's notation: no "->", no dotted key, no "1 items".
    flat = " ".join(lines)
    assert "->" not in flat and "attackdamage:" not in flat, snap
    assert "stats.attackdamage" not in flat and "1 items" not in flat, snap
    assert not errors, errors[:3]


def test_an_unchanged_champion_has_no_detail_list(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _PATCH)
    assert [len(x["details"]) for x in r["rows"]] == [1, 0, 0], r["rows"]
    names = [ln for ln in _lines(snap) if ln.startswith('- list "What')]
    assert names == ['- list "What changed for Jinx":'], snap
    assert not errors, errors[:3]


def test_a_long_section_is_capped_like_the_tooltip(mock_server, pw_browser):
    many = [{"field": f"stats.s{i}", "old": i, "new": i + 1}
            for i in range(9)]
    champ = dict(_QUIET, champion_changes=many, change_count=9)
    r, snap, errors = _read(mock_server, pw_browser,
                            dict(_PATCH, champions=[champ]))
    lines = r["rows"][0]["details"][0]["lines"]
    assert lines == [f"stat: stats s{i} from {i} to {i + 1}"
                     for i in range(6)] + ["and 3 more stat changes"], lines
    # The tooltip carries the same cap.
    assert r["rows"][0]["chipTips"][0].endswith("+ 3 more"), r["rows"][0]
    assert '- listitem: and 3 more stat changes' in _lines(snap), snap
    assert not errors, errors[:3]


def test_the_caption_x_is_spoken_crossed_with(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _PATCH)
    assert r["caption"].startswith(
        "Snapshot diff x your own 2044 aram matches."), r["caption"]
    flat = " ".join(_lines(snap))
    assert "Snapshot diff crossed with your own 2044 aram matches." in flat, \
        snap
    assert "diff x your" not in flat, snap
    assert not errors, errors[:3]


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_card_paints_as_before(mock_server, pw_browser, width, height):
    r, _, errors = _read(mock_server, pw_browser, _PATCH,
                         width=width, height=height)
    assert [x["painted"] for x in r["rows"]] == [
        "Jinx81g65%1 stat1 ability1 build2 item",
        "Tristana61g71%-",
        "-1g--",
    ], r["rows"]
    # The mouse path is untouched: the tooltips still carry the detail.
    jinx = r["rows"][0]
    assert jinx["champTip"] == "4% of your games this mode", jinx
    assert "stats.attackdamage: 59 -> 57" in jinx["chipTips"][0], jinx
    # Every hidden box (3 runs, 1 detail list, 1 caption word) is drawn
    # nowhere: 1px, clipped, absolute.
    tags = sorted(t for t, _w, _h, _p in r["srBoxes"])
    assert tags == ["SPAN", "SPAN", "SPAN", "SPAN", "UL"], r["srBoxes"]
    for _t, w, h, pos in r["srBoxes"]:
        assert w <= 1 and h <= 1 and pos == "absolute", r["srBoxes"]
    for x in r["rows"]:
        champ, wr, chips = x["boxes"]
        assert champ[0] < wr[0] < chips[0], x
        assert abs(champ[1] - wr[1]) <= 4, x
    assert r["overflow"] <= 0, r["overflow"]
    assert not errors, errors[:3]
