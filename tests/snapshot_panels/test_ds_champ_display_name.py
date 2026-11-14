"""
tests/snapshot_panels/test_ds_champ_display_name.py
S144-U-431 (s144 uiux): the DS "DPS scaling" sweep card's tooltip /
aria-label and the DS profile card's header name the champion by its DDragon
display name, in real headless Chromium.

WHY. Both cards painted the slug the route echoes ("MonkeyKing", "Nunu"),
while every champ-select card names the display name since S144-U-318
(champDisplayName off champions_index.json nameById). MEASURED red on the
prior modules with this file: the sweep tooltip read "MonkeyKing DPS vs ..."
and the profile header "DS profile MonkeyKing".

Drive path: /?ui_mock=1&mode=sr#active-match (the pane that mounts both
cards), then each card's real entry point (renderDsSweepForChampSelect /
renderDsProfileForChampSelect, the module instances the page loaded) on its
real mount, with the routes answering the slug the real champion index maps
the locked champion id to. The page loads the real champion index, so the
display name comes from the same nameById map the dashboard ships. The same
read covers the 5-phase audit numbers: page overflow, each card's sideways
overflow, computed font sizes, controls.
Synthetic values only: no game, match or player id.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SWEEP = "csv-sugg-ds-sweep"
_PROFILE = "csv-sugg-ds-profile"

_DRIVE = """async ([cid, want]) => {
  const sw = await import('/js/panels/ds_sweep.js');
  const pr = await import('/js/panels/ds_profile.js');
  const cs = {my_champion: cid, their_team: []};
  const sEl = document.getElementById('csv-sugg-ds-sweep');
  const pEl = document.getElementById('csv-sugg-ds-profile');
  const errs = [];
  const aria = () => {
    const s = sEl.querySelector('svg');
    return s ? s.getAttribute('aria-label') : '';
  };
  const sub = () => {
    const n = pEl.querySelector('.dsp-head-sub');
    return n ? n.textContent : '';
  };
  const deadline = Date.now() + 8000;
  for (;;) {
    try {
      sw.renderDsSweepForChampSelect(cs, 'csv-sugg-ds-sweep');
      pr.renderDsProfileForChampSelect(cs, 'csv-sugg-ds-profile');
    } catch (e) { errs.push(String(e)); break; }
    // A hidden card keeps its last innerHTML (the active-match cluster
    // hides it and paints through the same mocked route), so a name match
    // counts only on two visible cards.
    if (!sEl.hidden && !pEl.hidden
        && aria().startsWith(want + ' DPS') && sub() === want) break;
    if (Date.now() > deadline) break;
    await new Promise((r) => setTimeout(r, 100));
  }
  const fs = (root, sel) => {
    const n = root.querySelector(sel);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  const svg = sEl.querySelector('svg');
  const title = sEl.querySelector('svg title');
  const subEl = pEl.querySelector('.dsp-head-sub');
  return {
    errs,
    sweepHidden: sEl.hidden,
    profileHidden: pEl.hidden,
    aria: aria(),
    title: title ? title.textContent : '',
    head: [...pEl.querySelectorAll('.dsp-head span')]
      .map((s) => s.textContent.trim()).filter((t) => t).join(' '),
    subClipped: subEl ? subEl.scrollWidth - subEl.clientWidth : -1,
    sweepSideways: sEl.scrollWidth - sEl.clientWidth,
    profileSideways: pEl.scrollWidth - pEl.clientWidth,
    controls: sEl.querySelectorAll('button, a, input, select, [tabindex]')
      .length + pEl.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
    svgH: svg ? svg.getBoundingClientRect().height : 0,
    fsSweepSub: fs(sEl, '.dsw-head-sub'),
    fsProfileTitle: fs(pEl, '.dsp-head-title'),
    fsProfileSub: fs(pEl, '.dsp-head-sub'),
  };
}"""


def _sweep(slug):
    return {"ok": True, "champion": slug, "axis": "target_armor",
            "points": [{"x": 0, "dps": 812.4}, {"x": 60, "dps": 604.1},
                       {"x": 120, "dps": 486.9}]}


def _profile(slug):
    return {"ok": True, "champion": slug, "mode": "SR",
            "axes": [{"key": "burst", "label": "Burst", "pct": 72,
                      "tier": "HIGH", "detail": "combo"}]}


@pytest.mark.parametrize("cid,slug,name", [
    (62, "MonkeyKing", "Wukong"),
    (20, "Nunu", "Nunu & Willump"),
])
def test_ds_cards_name_the_champion_by_display_name(
        mock_server, pw_browser, cid, slug, name):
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
                                   body=json.dumps(_sweep(slug))))
    page.route("**/api/ds-profile**",
               lambda r: r.fulfill(status=200,
                                   content_type="application/json",
                                   body=json.dumps(_profile(slug))))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(ids) => ids.every((i) => !!document.getElementById(i))",
            arg=[_SWEEP, _PROFILE], timeout=10_000)
        got = page.evaluate(_DRIVE, [cid, name])
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["errs"] == [], got
    assert got["sweepHidden"] is False and got["profileHidden"] is False, got
    tip = f"{name} DPS vs enemy armor 0-120: 812 down to 487"
    assert got["aria"] == tip, got
    assert got["title"] == tip, got
    assert got["head"] == f"DS profile {name}", got
    if slug not in name:  # "Nunu" is a prefix of its own display name
        assert slug not in got["aria"] + got["head"], got
    # 5-phase audit numbers on both painted cards.
    assert got["sweepSideways"] <= 0 and got["profileSideways"] <= 0, got
    assert got["subClipped"] <= 0, got
    assert got["controls"] == 0, got
    assert got["svgH"] > 0, got
    assert got["fsSweepSub"] >= 16, got
    assert got["fsProfileTitle"] >= 16 and got["fsProfileSub"] >= 16, got
    assert overflow <= 0, overflow
