"""
tests/snapshot_panels/test_lobby_party_controls_own_their_pixels_s144u807.py
Every pixel of a PARTY row action's own visible box, and of the MY TOP 8
search row's input and add button, belongs to that control at every
window width (session 144, lane uiux, S144-U-807).

S144-U-806 pinned the MY TOP 8 row controls this way. The PARTY roster
(copy / promote / kick per member) and the Top 8 search row (input +
add) carry the same transparent ::before click bands and were not
sampled: the existing pins (test_lobby_hit_targets.py,
test_lobby_reflow_line_fit.py) check each control's CENTRE, so an
overlap at a box's edge passes them.

MEASURED at the lane tip (headless Chromium, /?ui_mock=1#lobby, the
lobby.json fixture's 3 members): clean at all 12 window sizes, so this
file is a regression pin, not a fix. It goes red on either mutation of
the shared .lv-member-action::before band: 30 -> 44px wide (the crown's
band takes the self row's copy box, promote takes copy, kick takes
promote; 24 of 36 red) or 30 -> 26px (no reach past the box; 12 of 36).

Rule pinned here, by layout value (a grep sees none):
- the enumeration is anchored: the lobby.json fixture's 3 party members
  (self + leader: copy only; the two others: copy, promote and kick), so
  7 party buttons, plus the search input and the add button; an empty
  list cannot pass;
- every sampled point inside each control's visible border box (inset
  1 px, a 2 px grid) hits that control or a descendant, never a sibling
  control's band and never the row behind it, at every width from the
  1920x920 baseline down to 320;
- each party / add button's band still reaches at least 2px past its
  visible box on the left and right (half the 4px action gap) and covers
  its own box vertically.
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

_SETTLE = (
    "document.fonts.ready.then(() => new Promise((ok) =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok))))"
)

_READ_JS = r"""
() => {
  const label = (el) => {
    if (!el) return "none";
    const b = el.closest("button, input, [data-action]");
    if (b) return (b.dataset.action || b.id || b.className);
    if (el.closest(".lv-member-leader-crown")) return "crown";
    const row = el.closest(".lobby-member-row, .lv-top8-row, .lv-top8-search");
    if (row) return "row:" + (row.id || row.className);
    return el.className || el.tagName;
  };
  const sample = (el) => {
    el.scrollIntoView({block: "center", inline: "nearest"});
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
    return {w: r.width, h: r.height, n, foreign,
            left: reach(-1, 0), right: reach(1, 0),
            up: reach(0, -1), down: reach(0, 1)};
  };
  const party = [];
  document.querySelectorAll(
    "#lv-members-list .lobby-member-row:not(.is-placeholder)"
  ).forEach((li, i) => {
    li.querySelectorAll("button.lv-member-action").forEach((b) => {
      party.push(Object.assign({row: i, action: b.dataset.action},
                               sample(b)));
    });
  });
  const input = document.getElementById("lv-top8-search-input");
  const add = document.getElementById("lv-top8-search-add");
  return {
    party,
    input: input ? sample(input) : null,
    add: add ? sample(add) : null,
  };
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
            ".querySelectorAll('#lv-members-list"
            " .lobby-member-row:not(.is-placeholder)').length >= 3",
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


def _controls(shot):
    out = [(f"party{c['row']}:{c['action']}", c) for c in shot["party"]]
    out.append(("search-input", shot["input"]))
    out.append(("search-add", shot["add"]))
    return out


@_SIZES
def test_controls_are_present(shots, size):
    shot = shots[size]
    acts = sorted(c["action"] for c in shot["party"])
    assert acts == ["copy", "copy", "copy", "kick", "kick",
                    "promote", "promote"], (size, acts)
    assert shot["input"] is not None and shot["add"] is not None, size
    for name, c in _controls(shot):
        assert c["n"] >= 20, (size, name, c)


@_SIZES
def test_every_control_owns_its_whole_visible_box(shots, size):
    bad = [(name, c["n"], c["foreign"])
           for name, c in _controls(shots[size]) if c["foreign"]]
    assert bad == [], (size, bad)


@_SIZES
def test_every_button_band_still_reaches_past_its_box(shots, size):
    shot = shots[size]
    bad = []
    buttons = [(n, c) for n, c in _controls(shot) if n != "search-input"]
    for name, c in buttons:
        half_w, half_h = c["w"] / 2, c["h"] / 2
        # reach counts 1px steps from the box centre, and the step that
        # lands on the box edge coordinate is already the first column
        # outside the box: on a 26px box a reach of 14 = columns 26 and
        # 27, i.e. 2px past (the S144-U-806 pin's half_w + 3 is 4px).
        if c["left"] < half_w + 1 or c["right"] < half_w + 1:
            bad.append((name, "x", c["left"], c["right"], c["w"]))
        if c["up"] < half_h - 1 or c["down"] < half_h - 1:
            bad.append((name, "y", c["up"], c["down"], c["h"]))
    assert bad == [], (size, bad)
