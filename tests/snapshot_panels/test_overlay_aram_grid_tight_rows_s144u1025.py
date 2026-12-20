"""S144-U-1025: an ARAM lobby shows every balance row in the overlay, unscrolled.

tests/snapshot_panels/test_overlay_aram_grid_tight_rows_s144u1025.py

The overlay is click-through, so a row scrolled past the grid's cap is a row
the player never sees. Measured before the fix in this harness's stub font: the
stock 16.12.1 lobby ran past the cap on every field shorter than design
(438 px of rows in 387 px at 1280x720), and the heavy 16.23.1 roster ran past
it at design too (568 in 477). In real Segoe UI both ran past it everywhere. web/js/lib/overlay_layout.js _fitTight now stamps data-ovx-tight while
the full rows run past the cap, and web/css/panels/aram_balance.css paints
compact rows under it. Rows that fit keep the full look, and the dashboard
never takes the compact one.
"""
import json

import pytest

import tests.snapshot_panels.test_overlay_aram_grid_room_s144u822 as room

SHORT = [
    (1280, 720, "&ovscale=0.8"),
    (1366, 768, "&ovscale=0.8"),
    (1920, 920, ""),
]
DESIGN = (1920, 1080, "")
_READ = """() => {
  const p = document.getElementById('aram-balance-panel');
  const b = p.getBoundingClientRect();
  const rows = [...p.querySelectorAll('.ab-row')];
  const px = (e, k) => parseFloat(getComputedStyle(e)[k]);
  const chips = [...p.querySelectorAll('.ab-chip')];
  const near = [];
  for (const d of p.querySelectorAll('.ab-deltas')) {
    const bs = [...d.querySelectorAll('.ab-chip')].map((c) => c.getBoundingClientRect());
    for (let i = 1; i < bs.length; i++)
      if (Math.abs(bs[i].top - bs[i - 1].top) < 1) near.push(bs[i].left - bs[i - 1].right);
  }
  const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
  return {
    tight: p.hasAttribute('data-ovx-tight'),
    hidden: p.scrollHeight - p.clientHeight, spill: p.scrollWidth - p.clientWidth,
    rows: rows.length,
    cut: rows.filter((r) => r.getBoundingClientRect().bottom > b.bottom + 0.5).length,
    rowH: rows.map((r) => r.getBoundingClientRect().height / z),
    border: Math.max(0, ...chips.map((c) => px(c, 'borderTopWidth'))),
    chipGap: near.length ? Math.min(...near) / z : null,
    sizes: [...new Set(['.ab-kind', '.ab-name', '.ab-chip-label', '.ab-chip-val']
      .map((s) => px(p.querySelector(s), 'fontSize')))].sort(),
    cues: p.querySelectorAll('.ab-good, .ab-bad').length,
    text: rows.map((r) => r.textContent),
  };
}"""


def _read(pw_browser, mock_server, size, *, heavy, overlay=True):
    ctx, page = room._open(pw_browser, mock_server, *size, heavy=heavy,
                           overlay=overlay)
    try:
        return page.evaluate(_READ)
    finally:
        ctx.close()


def _sid(size):
    return f"{size[0]}x{size[1]}"


@pytest.mark.parametrize("heavy", [False, True], ids=["stock", "heavy"])
@pytest.mark.parametrize("size", [*SHORT, DESIGN], ids=_sid)
def test_every_row_of_a_lobby_is_on_screen(size, heavy, mock_server, pw_browser):
    got = _read(pw_browser, mock_server, size, heavy=heavy)
    assert got["rows"] == 10, got
    assert (got["hidden"], got["spill"], got["cut"]) == (0, 0, 0), got
    # Only a lobby that needs the compact rows takes them.
    assert got["tight"] is (heavy or size != DESIGN), got


def test_compact_rows_drop_the_box_and_keep_the_words(mock_server, pw_browser):
    full = _read(pw_browser, mock_server, DESIGN, heavy=False)
    tight = _read(pw_browser, mock_server, SHORT[2], heavy=False)
    assert (full["tight"], tight["tight"]) == (False, True)
    assert tight["text"] == full["text"]
    assert tight["cues"] == full["cues"] > 10
    assert tight["sizes"] == full["sizes"]
    assert min(tight["sizes"]) >= 16
    assert (full["border"], tight["border"]) == (1, 0)
    assert max(full["rowH"]) == pytest.approx(40, abs=1)
    assert max(tight["rowH"]) == pytest.approx(22, abs=1)
    # With no box round a chip, the gap is what tells two chips apart.
    assert tight["chipGap"] == pytest.approx(12, abs=0.5)


def test_the_dashboard_grid_never_takes_compact_rows(mock_server, pw_browser):
    got = _read(pw_browser, mock_server, DESIGN, heavy=True, overlay=False)
    assert got["hidden"] > 0, "the dashboard grid scrolls under its own cap"
    assert (got["tight"], got["border"]) == (False, 1), got


def test_rows_follow_the_room_and_the_roster(mock_server, pw_browser):
    ctx, page = room._open(pw_browser, mock_server, *DESIGN, heavy=False)
    try:
        assert page.evaluate(_READ)["tight"] is False
        # A shorter window takes the room away; the design one gives it back.
        page.set_viewport_size({"width": 1920, "height": 920})
        page.wait_for_selector("#aram-balance-panel[data-ovx-tight]", timeout=5_000)
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.wait_for_selector("#aram-balance-panel:not([data-ovx-tight])", timeout=5_000)
        # A repaint that needs more room is compact before the next frame.
        seen = page.evaluate("""() => new Promise((done) => {
          const p = document.getElementById('aram-balance-panel');
          const g = p.querySelector('.ab-grid');
          for (let i = 0; i < 2; i++) g.append(g.children[0].cloneNode(true));
          requestAnimationFrame(() => done(
            [p.hasAttribute('data-ovx-tight'), p.scrollHeight - p.clientHeight]));
        })""")
        assert seen == [True, 0], json.dumps(seen)
    finally:
        ctx.close()
