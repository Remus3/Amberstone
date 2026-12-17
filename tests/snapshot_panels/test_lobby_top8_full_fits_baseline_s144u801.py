"""
tests/snapshot_panels/test_lobby_top8_full_fits_baseline_s144u801.py
A FULL My Top 8 (eight filled rows) fits the Pre-Game Lobby at the 1920x920
baseline without a scroll, and every row control keeps a non-overlapping
hit band (session 144, lane uiux, S144-U-801).

MEASURED at HEAD in headless Chromium, /?ui_mock=1#lobby at 1920x920 with
the /api/top8 store seeded (lobby.json served without top8, S144-U-800):
- a filled .lv-top8-row is 39 px tall (the up / down chevrons stack 2 x 14
  + 1 = 29 px inside 4 px padding and a 1 px border); an empty slot is the
  30 px min-height. Every filled row costs 9 px;
- #view-lobby scrolls 25 px with 3 filled rows, 61 px with 7 and 70 px
  with 8 (.lv-top8-search bottom 938 against a 920 viewport);
- with 0 filled rows the view scrolls 0 px, and every Lobby card (QUEUE,
  PARTY, YOUR MAINS, MY TOP 8) measures 0 px between its last in-flow
  child and its content box. There is no slack to borrow anywhere else:
  the rows themselves have to come back to 30 px.

Geometry ruling (S144-U-801, docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md). Eight
rows at a 30 px height and a 4 px gap are a 34 px pitch. A 42 px TALL band
per row cannot exist at a 34 px pitch without covering the neighbouring
row's control (a click on the bottom of one row's tag would edit the next
row's tag). So in a stacked list each row control's band is the FULL row
pitch tall and at least --hit-min WIDE, the bands of one row tile without
a gap or an overlap, and the bands of two rows abut at the middle of the
list gap. Before: invite / remove 30x43, up 41x21, down 41x22. After: all
four 42x34, so the chevrons gain in both axes.

Rule pinned here, by layout value and real hit testing (a grep sees none):
- a filled row and an empty slot are the same height (<= 30 px);
- with 8 filled rows neither #view-lobby nor the document scrolls
  vertically, and the search row ends inside the viewport;
- every invite, up, down and remove control, and every tag, owns its own
  centre, reaches at least the resolved --hit-min across and at least the
  row pitch less 1 px down, and owns every pixel of its own visible box
  (no neighbour's band reaches into it);
- no rank, games or role value is cut at the narrower fr tracks.
Synthetic Riot IDs only (RM-906).
"""
import json

import pytest

from tests.snapshot_panels._route_match import on_path
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_lobby_hit_targets import _EFFECTIVE_EXTENT_JS
from tests.snapshot_panels.test_lobby_party_mains_ui_mock_fixture_s144u798 import (
    route_mock_lobby_without_top8,
)

_NAMES = ("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf",
          "Hotel")
_RANKS = (
    {"tier": "GRANDMASTER", "division": "", "lp": 412},
    {"tier": "DIAMOND", "division": "II", "lp": 67},
    None,
    {"tier": "PLATINUM", "division": "IV", "lp": 0},
    {"tier": "EMERALD", "division": "III", "lp": 99},
    None,
    {"tier": "GOLD", "division": "I", "lp": 100},
    {"tier": "SILVER", "division": "IV", "lp": 5},
)
_ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY", "TOP", "MIDDLE",
          "UTILITY")


def _entries(n):
    out = []
    for i in range(n):
        name = _NAMES[i]
        out.append({
            "riot_id": f"{name}#{name[0] * 3}", "summoner_name": name,
            "games_with_me": 100 + 11 * i, "preferred_role": _ROLES[i],
            "is_online": i % 2 == 0, "rank": _RANKS[i],
            "summoner_level": 300 + i,
            "user_tag": "duo main" if i % 3 == 0 else "",
        })
    return out


_READ_JS = r"""
() => {
  const v = document.getElementById("view-lobby");
  const rows = [...document.querySelectorAll("#lv-top8-list .lv-top8-row")];
  const s = document.querySelector("#lv-top8-search");
  const cut = [];
  rows.forEach((row, i) => {
    row.querySelectorAll(".lv-top8-games, .lv-top8-role, .lv-top8-rank")
      .forEach((c) => {
        if (c.scrollWidth > c.clientWidth + 1) {
          cut.push([i, c.className, c.scrollWidth, c.clientWidth]);
        }
      });
  });
  return {
    rows: rows.map((r) => ({
      cls: r.className,
      top: r.getBoundingClientRect().top,
      h: r.getBoundingClientRect().height,
    })),
    cut,
    viewScroll: v.scrollHeight - v.clientHeight,
    docScroll: document.documentElement.scrollHeight - window.innerHeight,
    searchBottom: s.getBoundingClientRect().bottom,
    innerHeight: window.innerHeight,
  };
}
"""

# Every pixel of each control's own visible box (rounded inward) must hit
# that control; returns the controls where some pixel belongs to another.
_OWNS_OWN_BOX_JS = r"""
(sel) => {
  const bad = [];
  document.querySelectorAll(sel).forEach((el, k) => {
    const r = el.getBoundingClientRect();
    for (let y = Math.ceil(r.top); y < Math.floor(r.bottom); y++) {
      for (let x = Math.ceil(r.left); x < Math.floor(r.right); x++) {
        const h = document.elementFromPoint(x + 0.5, y + 0.5);
        if (!(h && (h === el || el.contains(h)))) {
          bad.push([k, el.dataset.action || el.className, x, y,
                    h ? h.tagName + "." + String(h.className) : "null"]);
          return;
        }
      }
    }
  });
  return bad;
}
"""

_HIT_MIN_JS = r"""
() => {
  const d = document.createElement("span");
  d.style.cssText = "display:block;position:absolute;height:var(--hit-min)";
  document.body.appendChild(d);
  const v = parseFloat(getComputedStyle(d).height);
  d.remove();
  return v;
}
"""

_CONTROLS = (
    '#lv-top8-list .lv-member-action[data-action="invite"]',
    '#lv-top8-list .lv-top8-reorder-btn[data-action="up"]',
    '#lv-top8-list .lv-top8-reorder-btn[data-action="down"]',
    '#lv-top8-list .lv-member-action[data-action="remove"]',
    '#lv-top8-list .lv-top8-tag[data-action="edit-tag"]',
)


def _open(mock_server, pw_browser, n):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    body = json.dumps({"ok": True, "entries": _entries(n)})
    ctx.route(on_path("/api/top8"), lambda route, req: route.fulfill(
        status=200, content_type="application/json", body=body))
    # S144-U-800: lobby.json without top8, so MY TOP 8 reads this store
    route_mock_lobby_without_top8(ctx)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#lobby",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const q = document.querySelector('#lv-queue-name');"
        " const t = q ? q.textContent.trim() : '';"
        " return t !== '' && t !== '-'; })()",
        timeout=10_000,
    )
    page.wait_for_function(
        "document.querySelectorAll('#lv-top8-list"
        f" .lv-top8-row:not(.is-placeholder)').length === {n}",
        timeout=10_000,
    )
    # Same settle as test_lobby_card_containment.py: fonts plus two frames.
    page.evaluate(
        "document.fonts.ready.then(() => new Promise((ok) =>"
        " requestAnimationFrame(() => requestAnimationFrame(ok))))"
    )
    return ctx, page, errors


@pytest.fixture(scope="module")
def full_top8(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, 8)
    try:
        yield page, page.evaluate(_READ_JS), errors
    finally:
        page.close()
        ctx.close()


def test_filled_row_is_no_taller_than_an_empty_slot(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, 7)
    try:
        r = page.evaluate(_READ_JS)
    finally:
        page.close()
        ctx.close()
    filled = [x["h"] for x in r["rows"] if "is-placeholder" not in x["cls"]]
    empty = [x["h"] for x in r["rows"] if "is-placeholder" in x["cls"]]
    assert len(filled) == 7 and len(empty) == 1, r["rows"]
    assert max(filled) <= 30 + 0.5, r["rows"]
    assert abs(max(filled) - empty[0]) < 0.5 and \
        abs(min(filled) - empty[0]) < 0.5, r["rows"]
    assert errors == []


def test_full_top8_fits_the_baseline_without_vertical_scroll(full_top8):
    _, r, errors = full_top8
    assert len(r["rows"]) == 8, r["rows"]
    assert not any("is-placeholder" in x["cls"] for x in r["rows"]), r["rows"]
    assert r["viewScroll"] <= 0, r
    assert r["docScroll"] <= 0, r
    assert r["searchBottom"] <= r["innerHeight"], r
    assert errors == []


def test_full_top8_cuts_no_games_role_or_rank_value(full_top8):
    _, r, _ = full_top8
    assert r["cut"] == [], r["cut"]


@pytest.mark.parametrize("sel", _CONTROLS,
                         ids=["invite", "up", "down", "remove", "tag"])
def test_every_row_control_keeps_a_full_pitch_hit_band(full_top8, sel):
    page, r, _ = full_top8
    tops = [x["top"] for x in r["rows"]]
    pitch = min(b - a for a, b in zip(tops, tops[1:]))
    hit_min = page.evaluate(_HIT_MIN_JS)
    assert hit_min >= 42, hit_min
    n = page.evaluate("(s) => document.querySelectorAll(s).length", sel)
    assert n == 8, (sel, n)
    for i in range(n):
        ext = page.evaluate(
            "([s, i]) => { const all = document.querySelectorAll(s);"
            " all.forEach((e, k) => e.toggleAttribute('data-u801', k === i));"
            " return true; }", [sel, i])
        ext = page.evaluate(_EFFECTIVE_EXTENT_JS, sel + "[data-u801]")
        assert ext and ext.get("ownsCentre"), (sel, i, ext)
        assert ext["width"] >= hit_min, (sel, i, ext, hit_min)
        assert ext["height"] >= pitch - 1, (sel, i, ext, pitch)
    page.evaluate(
        "(s) => document.querySelectorAll(s).forEach("
        "(e) => e.removeAttribute('data-u801'))", sel)


def test_no_row_control_band_reaches_into_another_control(full_top8):
    page, _, _ = full_top8
    for sel in _CONTROLS:
        bad = page.evaluate(_OWNS_OWN_BOX_JS, sel)
        assert bad == [], (sel, bad[:4])
