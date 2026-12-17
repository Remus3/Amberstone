"""
tests/snapshot_panels/test_lobby_top8_control_boxes_own_their_pixels_s144u806.py
Every pixel of a MY TOP 8 row control's own visible box belongs to that
control, at every window width (session 144, lane uiux, S144-U-806).

Each row control widens its click target with a transparent ::before band.
A band that reaches past the gap into a neighbour's VISIBLE box takes
clicks the operator aims at the neighbour: elementFromPoint there returns
the wrong button, and a later sibling in DOM order always wins the tie.
The existing pins (test_lobby_top8_card_width_reflow_s144u804.py,
test_lobby_mains_top8_narrow_reflow.py) check only that each control owns
its own CENTRE, so an overlap at a box's edge passes them.

MEASURED at the lane tip before the fix (headless Chromium,
/?ui_mock=1#lobby, the lobby.json fixture's 7 MY TOP 8 rows), at 840,
640, 480, 360 and 320 wide and in every row; 842 and wider were clean:
- 12 of the 169 sampled points of each invite box hit the up / down
  chevron bands: those bands were 44px wide on 26px boxes, 9px past each
  side across an 8px gap, so the invite's right 1px column was "move";
- 8 of the 91 sampled points of each up chevron hit `down`: the 16px
  glyph's text box is taller than the 12px content box it is centred in,
  so the down glyph spilled 3px up across the 1px seam and took the up
  chevron's bottom border row (the "rounding artefact" the RM-338 seam
  test in test_lobby_hit_targets.py insets 3px to step around).

Rule pinned here, by layout value (a grep sees none):
- the enumeration is anchored: 7 filled rows, each with an invite, up,
  down and remove control, so an empty list cannot pass;
- every sampled point inside each control's visible border box (inset
  1 px, a 2 px grid) hits that control or a descendant, never a sibling's
  band, at every width from the 1920x920 baseline down to 320;
- each control's band still reaches at least 4px past its visible box
  on the left and right (half the 8px gap; no fix by shrinking a band to
  its box), and covers its own box vertically.
Synthetic Riot IDs only (RM-906).
"""
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VPS = [(1920, 920), (1600, 900), (1440, 900), (1366, 768), (1280, 720),
        (1100, 800), (842, 900), (840, 900), (640, 900), (480, 800),
        (360, 740), (320, 640)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_FIXTURE = pathlib.Path(__file__).resolve().parents[2] / "web" / "data" \
    / "ui_mock" / "lobby.json"
_CONTROLS = ("invite", "up", "down", "remove")

_SETTLE = (
    "document.fonts.ready.then(() => new Promise((ok) =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok))))"
)

_READ_JS = r"""
() => {
  const label = (el) => {
    if (!el) return "none";
    const b = el.closest("button, [data-action]");
    if (!b) return el.className || el.tagName;
    return (b.dataset.action || b.className) + "@" +
      Array.from(document.querySelectorAll("#lv-top8-list .lv-top8-row"))
        .indexOf(b.closest(".lv-top8-row"));
  };
  const list = document.getElementById("lv-top8-list");
  const rows = [];
  list.querySelectorAll(".lv-top8-row:not(.is-placeholder)").forEach((li) => {
    li.scrollIntoView({block: "center", inline: "nearest"});
    const ctl = {
      invite: li.querySelector('.lv-member-action[data-action="invite"]'),
      up: li.querySelector('.lv-top8-reorder-btn[data-action="up"]'),
      down: li.querySelector('.lv-top8-reorder-btn[data-action="down"]'),
      remove: li.querySelector('.lv-member-action[data-action="remove"]'),
    };
    const out = {};
    for (const [k, el] of Object.entries(ctl)) {
      if (!el) { out[k] = null; continue; }
      const r = el.getBoundingClientRect();
      let n = 0;
      const foreign = {};
      for (let x = r.left + 1; x <= r.right - 1; x += 2) {
        for (let y = r.top + 1; y <= r.bottom - 1; y += 2) {
          n += 1;
          const h = document.elementFromPoint(x, y);
          if (!(h && (h === el || el.contains(h)))) {
            const who = label(h);
            foreign[who] = (foreign[who] || 0) + 1;
          }
        }
      }
      // band reach on the centre lines, walked out 1 px at a time
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const reach = (dx, dy) => {
        let d = 0;
        for (let s = 1; s < 80; s++) {
          const h = document.elementFromPoint(cx + dx * s, cy + dy * s);
          if (!(h && (h === el || el.contains(h)))) break;
          d = s;
        }
        return d;
      };
      out[k] = {l: r.left, r: r.right, t: r.top, b: r.bottom,
                w: r.width, h: r.height, n, foreign,
                left: reach(-1, 0), right: reach(1, 0),
                up: reach(0, -1), down: reach(0, 1)};
    }
    rows.push(out);
  });
  return {listW: list.getBoundingClientRect().width, rows};
}
"""


def _read(pw_browser, url, size):
    body = _FIXTURE.read_text(encoding="utf-8")
    json.loads(body)
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": size[0], "height": size[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/data/ui_mock/lobby.json", lambda r: r.fulfill(
        status=200, content_type="application/json", body=body))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(url + "/?ui_mock=1#lobby", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.view === 'lobby' && document"
            ".querySelectorAll('#lv-top8-list"
            " .lv-top8-row:not(.is-placeholder)').length >= 7",
            timeout=10_000,
        )
        page.evaluate(_SETTLE)
        got = page.evaluate(_READ_JS)
    finally:
        ctx.close()
    assert not errors, f"page errors at {size}: {errors[:3]}"
    return got


@pytest.fixture(scope="module")
def shots(mock_server, pw_browser):
    mock_server._store["data"] = {}
    return {s: _read(pw_browser, mock_server.url, s) for s in _VPS}


_SIZES = pytest.mark.parametrize("size", _VPS, ids=_IDS)


@_SIZES
def test_rows_and_controls_are_present(shots, size):
    rows = shots[size]["rows"]
    assert len(rows) == 7, rows
    for r in rows:
        for k in _CONTROLS:
            assert r[k] is not None, (size, k, r)
            assert r[k]["n"] >= 20, (size, k, r[k])


@_SIZES
def test_every_control_owns_its_whole_visible_box(shots, size):
    bad = []
    for i, r in enumerate(shots[size]["rows"]):
        for k in _CONTROLS:
            c = r[k]
            if c["foreign"]:
                bad.append((i, k, c["n"], c["foreign"]))
    assert bad == [], (size, bad)


@_SIZES
def test_every_band_still_reaches_past_its_box(shots, size):
    bad = []
    for i, r in enumerate(shots[size]["rows"]):
        for k in _CONTROLS:
            c = r[k]
            half_w, half_h = c["w"] / 2, c["h"] / 2
            if c["left"] < half_w + 3 or c["right"] < half_w + 3:
                bad.append((i, k, "x", c["left"], c["right"], c["w"]))
            if c["up"] < half_h - 1 or c["down"] < half_h - 1:
                bad.append((i, k, "y", c["up"], c["down"], c["h"]))
    assert bad == [], (size, bad)
