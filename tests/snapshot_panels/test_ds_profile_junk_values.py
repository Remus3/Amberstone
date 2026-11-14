"""
tests/snapshot_panels/test_ds_profile_junk_values.py
S144-U-432 (s144 uiux): the DS profile card paints only what its
/api/ds-profile payload honestly says, in real headless Chromium.

WHY. renderDsProfile coerced every axis with `+pct` and String(): a null
axis threw out of the render (active_match.js _amRenderDsCluster reaches it
unguarded), a null / "abc" pct painted a real "0" bar, a pct of 150 painted
a clamped "100", a non-text label / detail / champion painted
"[object Object]", and a truthy non-true flag (ranged_shove: "false")
painted its marker word. MEASURED red on the prior module with
web/js/panels/ds_profile.test.mjs. Every value now goes through the
exported reader dsProfileView().

Drive path: /?ui_mock=1&mode=sr#active-match (the pane that mounts the
card), then the card's real entry point renderDsProfileForChampSelect (the
module instance the page loaded) on its real mount, with /api/ds-profile
routed to a junk-laden payload. The same read covers the 5-phase audit
numbers: page overflow, the card's own sideways overflow, computed font
sizes, fill widths, controls.
Synthetic values only: no game, match or player id.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-sugg-ds-profile"

# Route-shaped, with junk mixed in: a null axis, a scalar, a null pct, a
# string pct, an out-of-range pct, an object label, an object detail, a
# truthy non-true flag and a non-text trajectory. The champion stays text so
# the header is pinned too (the non-text champion case is in the node test).
_JUNK = {
    "ok": True, "champion": "Jinx", "mode": "SR",
    "axes": [
        None, 7,
        {"key": "mobility", "label": "Mobility", "pct": None,
         "tier": "LOW", "detail": "none"},
        {"key": "sustain", "label": "Sustain", "pct": "abc",
         "tier": "LOW", "detail": "none"},
        {"key": "range", "label": "Range", "pct": 150,
         "tier": "HIGH", "detail": "far"},
        {"key": "zone", "label": {"x": 1}, "pct": 40,
         "tier": "MED", "detail": "zone"},
        {"key": "scaling", "label": "Scaling", "pct": 90, "tier": "HIGH",
         "detail": "late", "trajectory": {"x": 1}},
        {"key": "waveclear", "label": "Waveclear", "pct": "40",
         "tier": "MED", "detail": {"x": 1}, "ranged_shove": "false"},
        {"key": "threatrange", "label": "Range", "pct": 70,
         "tier": "HIGH", "detail": "rockets", "is_artillery": True},
    ],
}

_DRIVE = """async (id) => {
  const pr = await import('/js/panels/ds_profile.js');
  const cs = {my_champion: 222, their_team: []};
  const el = document.getElementById(id);
  const errs = [];
  const deadline = Date.now() + 8000;
  for (;;) {
    try { pr.renderDsProfileForChampSelect(cs, id); }
    catch (e) { errs.push(String(e)); break; }
    if (!el.hidden && el.innerHTML.trim().length > 0) break;
    if (Date.now() > deadline) break;
    await new Promise((r) => setTimeout(r, 100));
  }
  const fs = (sel) => {
    const n = el.querySelector(sel);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  return {
    errs,
    hidden: el.hidden,
    rows: [...el.querySelectorAll('.dsp-row')].map((r) => {
      const d = r.querySelector('.dsp-detail');
      const own = d ? [...d.childNodes].filter((n) => n.nodeType === 3)
        .map((n) => n.textContent).join('').trim() : '';
      const mk = d ? d.querySelector('span') : null;
      return [r.querySelector('.dsp-label').textContent,
              r.querySelector('.dsp-val').textContent, own,
              mk ? mk.textContent : '']
        .filter((t) => t !== '').join(' ');
    }),
    head: [...el.querySelectorAll('.dsp-head span')]
      .map((s) => s.textContent.trim()).filter((t) => t).join(' '),
    fills: [...el.querySelectorAll('.dsp-fill')].map((f) => {
      const t = f.parentElement.getBoundingClientRect().width;
      return t ? Math.round(f.getBoundingClientRect().width / t * 100) : -1;
    }),
    sideways: el.scrollWidth - el.clientWidth,
    controls: el.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
    fsTitle: fs('.dsp-head-title'),
    fsSub: fs('.dsp-head-sub'),
    fsLabel: fs('.dsp-label'),
    fsVal: fs('.dsp-val'),
    fsDetail: fs('.dsp-detail'),
  };
}"""


def test_ds_profile_card_paints_only_the_honest_axes(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/ds-profile**",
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
    assert got["head"] == "DS profile Jinx", got
    # Only the three honest axes, in route order; the junk scaling
    # trajectory paints no word and the "false" shove flag no marker.
    assert got["rows"] == [
        "Scaling 90 late",
        "Waveclear 40",
        "Range 70 rockets artillery",
    ], got
    assert got["fills"] == [90, 40, 70], got
    for row in got["rows"]:
        for word in ("object", "NaN", "flat", "ranged", "100"):
            assert word not in row, (word, got)
    # 5-phase audit numbers on the painted card.
    assert got["sideways"] <= 0, got
    assert got["controls"] == 0, got
    for key in ("fsTitle", "fsSub", "fsLabel", "fsVal", "fsDetail"):
        assert got[key] >= 16, (key, got)
    assert overflow <= 0, overflow
