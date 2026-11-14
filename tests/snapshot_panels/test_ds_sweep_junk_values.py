"""
tests/snapshot_panels/test_ds_sweep_junk_values.py
S144-U-430 (s144 uiux): the DS "DPS scaling" sweep card paints only what
its /api/ds-sweep payload honestly says, in real headless Chromium.

WHY. renderDsSweep coerced every point with `+p.x || 0`: a null point threw
out of the render (active_match.js _amRenderDsCluster calls it unguarded), a
junk x / dps was drawn as a real point at 0 so one good point plus one junk
point painted "812 down to 0", Infinity and a negative dps reached the SVG
and the headline, and a rising curve read "down to". MEASURED red on the
prior module with this file. Every value now goes through the exported
reader dsSweepView().

Drive path: /?ui_mock=1&mode=sr#active-match (the pane that mounts the
card), then the card's real entry point renderDsSweepForChampSelect (the
module instance the page loaded) on its real mount, with /api/ds-sweep
routed to a junk-laden payload. The same read covers the 5-phase audit
numbers: page overflow, the card's own sideways overflow, computed font
sizes, the plotted coordinates, controls.
Synthetic values only: no game, match or player id.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-sugg-ds-sweep"

# Route-shaped, with junk mixed in: a null point, a scalar, a null x, a
# string dps, an Infinity dps, a negative dps, and the good points out of
# order.
_JUNK = {
    "ok": True, "champion": "Jinx", "axis": "target_armor",
    "points": [
        None, 7, {"x": None, "dps": 300}, {"x": 30, "dps": "fast"},
        {"x": 90, "dps": "Infinity"}, {"x": 150, "dps": -50},
        {"x": 120, "dps": 486.9}, {"x": 0, "dps": 812.4},
        {"x": 60, "dps": 604.1},
    ],
}

_DRIVE = """async (id) => {
  const sw = await import('/js/panels/ds_sweep.js');
  const cs = {my_champion: 222, their_team: []};
  const el = document.getElementById(id);
  const errs = [];
  const deadline = Date.now() + 8000;
  for (;;) {
    try { sw.renderDsSweepForChampSelect(cs, id); }
    catch (e) { errs.push(String(e)); break; }
    if (!el.hidden && el.innerHTML.trim().length > 0) break;
    if (Date.now() > deadline) break;
    await new Promise((r) => setTimeout(r, 100));
  }
  const poly = el.querySelector('polyline');
  const nums = poly ? poly.getAttribute('points').split(/[ ,]/)
    .filter((s) => s !== '').map(Number) : [];
  const svg = el.querySelector('svg');
  const fs = (sel) => {
    const n = el.querySelector(sel);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  const visible = el.cloneNode(true);
  visible.querySelectorAll('svg').forEach((s) => s.remove());
  return {
    errs,
    hidden: el.hidden,
    text: [...visible.querySelectorAll('span')]
      .map((s) => s.textContent.replace(/\\s+/g, ' ').trim()).join(' '),
    aria: svg ? svg.getAttribute('aria-label') : null,
    nums,
    svgH: svg ? svg.getBoundingClientRect().height : 0,
    sideways: el.scrollWidth - el.clientWidth,
    controls: el.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
    fsTitle: fs('.dsw-head-title'),
    fsSub: fs('.dsw-head-sub'),
    fsFoot: fs('.dsw-foot-lo'),
  };
}"""


def test_ds_sweep_card_paints_only_the_honest_points(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/ds-sweep**",
               lambda r: r.fulfill(status=200,
                                   content_type="application/json",
                                   body=json.dumps(_JUNK)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => !!document.getElementById(id)", arg=_MOUNT,
            timeout=10_000)
        got = page.evaluate(_DRIVE, _MOUNT)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["errs"] == [], got
    assert got["hidden"] is False, got
    # The three honest points, ordered by x: falling 812 -> 487 over 0-120.
    assert got["text"] == (
        "DPS scaling vs enemy armor 0-120 812 enemy armor 487"), got
    assert got["aria"] == (
        "Jinx DPS vs enemy armor 0-120: 812 down to 487"), got
    assert len(got["nums"]) == 6, got
    xs = got["nums"][0::2]
    ys = got["nums"][1::2]
    assert xs == sorted(xs), got
    for y in ys:
        assert 0 <= y <= 44, got
    for word in ("NaN", "Infinity", "-50", "object", "down to 0"):
        assert word not in got["text"] + (got["aria"] or ""), (word, got)
    # 5-phase audit numbers on the painted card.
    assert got["sideways"] <= 0, got
    assert got["svgH"] > 0, got
    assert got["controls"] == 0, got
    assert got["fsTitle"] >= 16 and got["fsSub"] >= 16, got
    assert got["fsFoot"] >= 16, got
    assert overflow <= 0, overflow
