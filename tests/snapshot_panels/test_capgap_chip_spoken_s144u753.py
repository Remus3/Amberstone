"""S144-U-753: the capability-gap (GAP) chip says what it is, as one group.

tests/snapshot_panels/test_capgap_chip_spoken_s144u753.py

The GAP chip has two mounts and two renderers that emit the same markup:
#am-sugg-capability-gap on Active Match (the overlay w-build widget and the
dashboard; web/js/panels/active_match.js renderCapabilityGapChip) and
#csv-sugg-capability-gap in the champ-select Suggestions card
(web/js/panels/champ_select.js _csvRenderCapabilityGapBlock). Before this
pin Chromium's accessibility tree for the chip (CDP Accessibility, real
?ui_mock=1 pages) was an unnamed generic of three loose texts: "GAP", then
the axis word, then the verdict. Nothing tied "GAP" to the axis or the
verdict to either, and the CSS upper case on the head was all a reader got
to tell the badge from the axis.

A second defect rode along: the champ-select renderer mapped only the three
item-633 axes, so the same /api/ds-preview answer with top_gap
"zone_control" (or "objective_damage", item 634) painted "ZONE CONTROL" in
champ select and "ANTI-ZONE" on Active Match.

The contract pinned here, on all three surfaces:
- the chip is one group named "Capability gap: <axis label>", the label's
  DOM words ("Anti-zone", never the CSS upper case);
- the painted head (badge + axis) is not read a second time; the verdict
  is the group's only text;
- both renderers map every backend axis to the same label;
- what paints is unchanged: the badge reads GAP, the axis its label, the
  verdict its text, all shown.

Payloads are synthetic (RM-906); the fixture files are the repo's own
web/data/ui_mock/ files, re-served with the capability_gap block swapped.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_UI_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

_AXES = {
    "anti_tank": "Anti-tank",
    "sustain": "Anti-heal",
    "poke": "Anti-poke",
    "zone_control": "Anti-zone",
    "objective_damage": "Anti-siege",
}

_SURFACES = {
    # id: (fixture file, query, hash, chip selector)
    "overlay": ("active_match_sr.json", "?ui_mock=1&mode=sr&overlay=1", "",
                "#am-sugg-capability-gap"),
    "dashboard": ("active_match_sr.json", "?ui_mock=1&mode=sr",
                  "#active-match", "#am-sugg-capability-gap"),
    "champ-select": ("champ_select_sr.json", "?ui_mock=1&mode=sr",
                     "#champ-select", "#csv-sugg-capability-gap"),
}

_PAINTED = """
(sel) => {
  const c = document.querySelector(sel);
  const t = (q) => { const e = c.querySelector(q); return e ? e.textContent : null; };
  const vis = (e) => !!e && e.getClientRects().length > 0
    && getComputedStyle(e).visibility !== 'hidden';
  return {
    badge: t('.capability-gap-badge'),
    axis: t('.capability-gap-axis'),
    verdict: t('.capability-gap-verdict'),
    shown: ['.capability-gap-badge', '.capability-gap-axis',
            '.capability-gap-verdict'].map((q) => vis(c.querySelector(q))),
  };
}
"""


def _read(pw_browser, mock_server, surface, axis):
    from tests.snapshot_panels.conftest import _WS_STUB

    fixture, query, hash_, chip = _SURFACES[surface]
    verdict = f"Synthetic verdict for {axis}."
    fx = json.loads((_UI_MOCK / fixture).read_text(encoding="utf-8"))
    fx["capability_gap"] = {"applies": True, "top_gap": axis,
                            "verdict": verdict, "gaps": []}
    body = json.dumps(fx)
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    ctx.route(f"**/data/ui_mock/{fixture}",
              lambda route: route.fulfill(
                  status=200, content_type="application/json", body=body))
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/" + query + hash_,
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(s) => { const c = document.querySelector(s);"
            " return !!c && !c.hidden && !c.hasAttribute('aria-busy')"
            " && !!c.querySelector('.capability-gap-verdict'); }",
            arg=chip, timeout=10_000)
        page.wait_for_timeout(300)
        # The overlay fit may drop the chip under a grown build (U-377);
        # un-drop it so its accessibility is read where it would show.
        page.evaluate(
            "(s) => { const c = document.querySelector(s);"
            " c.style.setProperty('display', 'flex', 'important'); }", chip)
        painted = page.evaluate(_PAINTED, chip)
        cdp = ctx.new_cdp_session(page)
        node = _ax(page, cdp, chip)
        texts = [t["name"] for t in _ax(page, cdp, chip, role="StaticText")]
    finally:
        ctx.close()
    return verdict, painted, node, texts, errors


@pytest.mark.parametrize("surface", list(_SURFACES))
@pytest.mark.parametrize("axis", ["zone_control", "anti_tank"])
def test_capgap_chip_is_one_named_group(mock_server, pw_browser, surface, axis):
    verdict, painted, node, texts, errors = _read(
        pw_browser, mock_server, surface, axis)
    label = _AXES[axis]

    # What paints is unchanged.
    assert painted["badge"] == "GAP", painted
    assert painted["axis"] == label, (
        f"{surface} paints a different axis label than the other mount: {painted}"
    )
    assert painted["verdict"] == verdict, painted
    assert painted["shown"] == [True, True, True], painted

    assert node and node[0]["role"] == "group", (
        f"{surface}: the chip is not a group: {node}"
    )
    assert node[0]["name"] == f"Capability gap: {label}", (
        f"{surface}: the chip is not named by its axis: {node}"
    )
    assert texts == [verdict], (
        f"{surface}: the badge / axis is read beside the group name that "
        f"already says it: {texts}"
    )
    assert errors == [], errors


@pytest.mark.parametrize("axis", list(_AXES))
def test_champ_select_maps_every_axis_like_active_match(
        mock_server, pw_browser, axis):
    """Both renderers name every backend axis the same way."""
    _verdict, painted, node, _texts, errors = _read(
        pw_browser, mock_server, "champ-select", axis)
    assert painted["axis"] == _AXES[axis], painted
    assert node[0]["name"] == f"Capability gap: {_AXES[axis]}", node
    assert errors == [], errors
