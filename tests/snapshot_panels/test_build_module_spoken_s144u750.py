"""S144-U-750: the BUILD widget says what it is, and what each build row is.

tests/snapshot_panels/test_build_module_spoken_s144u750.py

The Active Match BUILD pane (.am-pane-build; on the overlay the w-build
widget) holds the build module web/js/panels/active_match.js paints into
#am-build-body: three named build rows ("Daemon Slayer", "Meta Build",
"Ultimate Build"; _bmRow + _bmComposeRows) and the SHAPER strip
(web/js/panels/ds_shaper.js renderShaperStrip). Before this pin Chromium's
accessibility tree for it (CDP Accessibility, real ?overlay=1 page) was an
unnamed generic of loose texts: "DAEMON SLAYER", then five item buttons each
followed by its own "+142" / "+98" ... delta (the button's name already says
"+142 dps"), "META BUILD", "ULTIMATE BUILD", then "-", "0", "+", "DMG" three
times. Nothing said the item buttons were the Daemon Slayer row's, every
delta was read twice, and the "0" level was tied to no axis; "DMG" / "SURV"
/ "UTIL" were spelled letter by letter.

The contract pinned here, read from Chromium's own accessibility tree on the
overlay AND the dashboard (the module is one renderer for both):
- the pane is one group named "Build" (its painted head, where it paints,
  is the same word and is not read twice);
- each build row is a group named by its row label, the label's DOM words
  ("Daemon Slayer", never the CSS upper case), and the painted label is not
  read a second time;
- a wired Daemon Slayer item button keeps its full name and exposes nothing
  else: the painted delta / icon inside it are already in that name;
- the SHAPER strip is a group "Build shaper"; each axis is a group named by
  its axis word ("Damage", "Survivability", "Utility", the words the step
  status already speaks), holding its two named buttons and its level; the
  abbreviated caption is not read;
- what paints is unchanged: the row labels, the deltas, the captions, the
  pane head on the dashboard.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_overlay_call_lines_spoken_s144u744 import _open
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_PANE = "#view-active-match .am-pane-build"
_MODULE = "#am-build-body .bm-module"

_GROUPS = [
    "Daemon Slayer", "Meta Build", "Ultimate Build",
    "Build shaper", "Damage", "Survivability", "Utility",
]
_BUTTONS = [
    "Infinity Edge, +142 dps, next buy, build order options",
    "Phantom Dancer, +98 dps, build order options",
    "Lord Dominik's Regards, +76 dps, build order options",
    "Bloodthirster, +64 dps, build order options",
    "Rapid Firecannon, +51 dps, build order options",
    "Decrease damage", "Increase damage",
    "Decrease survivability", "Increase survivability",
    "Decrease utility", "Increase utility",
]
# Every text Chromium exposes inside the module: the "No items" of the empty
# Meta and Ultimate rows (S144-U-756; the ui_mock page answers no order), the
# native stepper glyphs (inside their named buttons), each axis level, and the
# preview note.
_TEXTS = ["No items"] * 2 + ["-", "0", "+"] * 3 + ["shaper preview unavailable"]

_PAINTED = """
() => {
  const vis = (el) => !!el && el.getClientRects().length > 0
    && getComputedStyle(el).visibility !== 'hidden';
  const pick = (sel) => Array.from(document.querySelectorAll(sel))
    .map((e) => ({text: e.textContent, shown: vis(e)}));
  const head = document.querySelector('#view-active-match .am-pane-build > .am-pane-head');
  return {
    labels: pick('#am-build-body .bm-module > .bm-row > .bm-row-label'),
    deltas: pick('#am-build-body .bm-live .bm-delta'),
    captions: pick('#am-build-body .bm-shaper-label'),
    head: head ? {text: head.textContent, shown: vis(head)} : null,
  };
}
"""


def _read(pw_browser, mock_server, overlay):
    ctx, page, errors = _open(pw_browser, mock_server, {}, overlay=overlay)
    try:
        page.wait_for_selector(
            "#am-build-body .bm-live [role='button']", timeout=10_000)
        painted = page.evaluate(_PAINTED)
        cdp = ctx.new_cdp_session(page)
        pane = _ax(page, cdp, _PANE)
        groups = [g["name"] for g in _ax(page, cdp, _MODULE, role="group")]
        buttons = [b["name"] for b in _ax(page, cdp, _MODULE, role="button")]
        texts = [t["name"] for t in _ax(page, cdp, _MODULE, role="StaticText")]
        # Per wired icon: everything it exposes beside its own node.
        n = page.locator("#am-build-body .bm-live [role='button']").count()
        inside = []
        for i in range(n):
            page.evaluate(
                "(i) => { document.querySelectorAll("
                "'#am-build-body .bm-live [role=\"button\"]')"
                ".forEach((b, j) => { if (j === i) b.id = '__u750_probe';"
                " else if (b.id === '__u750_probe') b.removeAttribute('id'); }); }",
                i)
            sub = []
            for role in ("StaticText", "image"):
                sub += _ax(page, cdp, "#__u750_probe", role=role)
            inside.append([s["name"] for s in sub])
    finally:
        ctx.close()
    return painted, pane, groups, buttons, texts, inside, errors


@pytest.mark.parametrize("overlay", [True, False], ids=["overlay", "dashboard"])
def test_build_module_says_what_each_row_is(mock_server, pw_browser, overlay):
    painted, pane, groups, buttons, texts, inside, errors = _read(
        pw_browser, mock_server, overlay)

    # What paints is unchanged.
    assert [p["text"] for p in painted["labels"]] == [
        "Daemon Slayer", "Meta Build", "Ultimate Build"], painted
    assert all(p["shown"] for p in painted["labels"]), painted
    assert [p["text"] for p in painted["deltas"]] == [
        "+142", "+98", "+76", "+64", "+51"], painted
    assert all(p["shown"] for p in painted["deltas"]), painted
    assert [p["text"] for p in painted["captions"]] == [
        "DMG", "SURV", "UTIL"], painted
    assert all(p["shown"] for p in painted["captions"]), painted
    assert painted["head"]["text"] == "BUILD", painted
    # The dashboard paints its pane head; the overlay strips it (data-ink).
    assert painted["head"]["shown"] is (not overlay), painted

    assert pane and pane[0]["role"] == "group", f"the pane is not a group: {pane}"
    assert pane[0]["name"] == "Build", f"the pane is unnamed: {pane}"
    assert groups == _GROUPS, f"rows / axes are not named groups: {groups}"
    assert buttons == _BUTTONS, buttons
    assert texts == _TEXTS, (
        "a row label, delta or caption is read beside the name that already "
        f"says it: {texts}"
    )
    assert inside and all(s == [] for s in inside), (
        f"a wired item button exposes painted parts its name already says: {inside}"
    )
    assert errors == [], errors
