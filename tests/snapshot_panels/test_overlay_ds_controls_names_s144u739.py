"""S144-U-739: the overlay DS controls pane names its groups, its fields and its units.

tests/snapshot_panels/test_overlay_ds_controls_names_s144u739.py

The overlay DS controls pane (w-ovds, #am-pane-ovds, web/js/panels/
overlay_ds_controls.js) holds the OVERLAY settings strip (#ovset: two
selects, five checkboxes, an opacity slider, an auto-passive seconds field,
the Coach / Build / Threat set and four action buttons) and, once a champion
resolves, the fight-model knob strip (.ovds-strip: enemy armor, enemy MR,
gold cap, fight length). Before this pin the accessibility tree Chromium
built for it (CDP Accessibility, real ?overlay=1 page, a resolved Jinx) read:
- the settings strip a bare div: its "OVERLAY" caption loose text, not the
  name of the group it heads;
- the knob strip a bare div, so its four fields had no group naming them as
  the fight model's;
- the slider named "Opacity" alone (the launcher menu beside it carries ten
  per-panel opacity sliders since S144-U-738), its value a bare "100";
- the auto-passive field named "Auto-passive (s)", its unit only the letter;
- the knob fields named by their CSS-upper-cased captions: "ENEMY ARMOR",
  "ENEMY MR", "GOLD CAP", "FIGHT LEN (S)".

Measured while fixing it: Chromium ignores aria-valuetext on a native
number field (its value text is its own edit text), while a range slider
honours it. So the slider's unit goes in its value text and a number
field's unit goes in its name.

The contract pinned here:
- #ovset is one group named by its caption ("OVERLAY");
- .ovds-strip is one group named "Fight model", its fields named
  "Enemy armor", "Enemy MR", "Gold cap", "Fight len (seconds)", each
  keeping its visible caption's words;
- the slider is named "Overlay opacity" (keeps its visible "Opacity") and
  reads "<n>%", following a keyboard change;
- the auto-passive field is named "Auto-passive (seconds)";
- the knob strip rebuilt for a new envelope keeps every name.
"""
from __future__ import annotations

from tests.snapshot_panels.test_overlay_ds_controls_labels_fit_s144u697 import _open
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_KNOB_NAMES = ["Enemy armor", "Enemy MR", "Gold cap", "Fight len (seconds)"]

_CAPTIONS = """
() => [...document.querySelectorAll('.ovds-strip .ovds-knob > span')]
  .map(s => s.textContent)
"""

_VALUES = """
() => ({
  opacity: document.querySelector('#ovset-opacity').value,
  revert: document.querySelector('#ovset-revert').value,
  budget: document.querySelector('#ovds-budget').value,
  flen: document.querySelector('#ovds-flen').value,
})
"""


def _one(page, cdp, selector, role):
    nodes = _ax(page, cdp, selector, role=role)
    assert len(nodes) == 1, f"{selector} must hold one {role}, got {nodes}"
    return nodes[0]


def _assert_named(page, cdp):
    vals = page.evaluate(_VALUES)

    strip = _ax(page, cdp, "#ovset")
    assert len(strip) == 1, strip
    assert strip[0]["role"] == "group" and strip[0]["name"] == "OVERLAY", (
        f"the settings strip must be one group named by its caption, got {strip[0]}"
    )
    knobs = _ax(page, cdp, ".ovds-strip")
    assert len(knobs) == 1, knobs
    assert knobs[0]["role"] == "group" and knobs[0]["name"] == "Fight model", (
        f"the knob strip must be one group named 'Fight model', got {knobs[0]}"
    )
    spins = _ax(page, cdp, ".ovds-strip", role="spinbutton")
    assert len(spins) == 4, spins

    op = _one(page, cdp, "#ovset", "slider")
    assert op["name"] == "Overlay opacity", (
        f"the overlay opacity slider must say what it sets, got {op['name']!r}"
    )
    assert op["value"] == int(vals["opacity"]), (
        f"the opacity slider must expose its live value {vals['opacity']}, "
        f"got {op['value']!r}"
    )
    # The element's own text, not the CDP property: see _value_text in S144-U-738.
    assert op["valuetext"] == f"{vals['opacity']}%", (
        f"the opacity slider must read its value with a unit "
        f"({vals['opacity']}%), got {op['valuetext']!r}"
    )

    rev = _ax(page, cdp, "#ovset", role="spinbutton")
    assert len(rev) == 1, rev
    assert rev[0]["name"] == "Auto-passive (seconds)", (
        f"the auto-passive field must spell its unit, got {rev[0]['name']!r}"
    )

    names = [s["name"] for s in spins]
    assert names == _KNOB_NAMES, (
        f"the knob fields must be named in their own words with the unit "
        f"spelled out, got {names}"
    )
    painted = page.evaluate(_CAPTIONS)
    for name, cap in zip(names, painted, strict=True):
        # Label in name: every word of the painted caption, "(s)" aside, is
        # in the name, so a voice user can still say what they see.
        for word in cap.lower().replace("(s)", "").split():
            assert word in name.lower(), (name, cap)
    return vals


def test_ds_controls_groups_and_fields_are_named(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "sr", 1920, 1080, None)
    try:
        cdp = ctx.new_cdp_session(page)
        vals = _assert_named(page, cdp)
        assert vals["budget"] == "" and vals["flen"] == "", vals
        assert errors == [], errors
    finally:
        ctx.close()


def test_names_and_opacity_value_text_hold_through_keyboard_edits(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "sr", 1920, 1080, None)
    try:
        cdp = ctx.new_cdp_session(page)
        before = _assert_named(page, cdp)

        # Opacity: step 5, so one ArrowLeft from 100 reads 95%.
        assert before["opacity"] == "100", before
        page.locator("#ovset-opacity").press("ArrowLeft")
        # Auto-passive: step 1, so one ArrowUp from 20 makes 21.
        assert before["revert"] == "20", before
        page.locator("#ovset-revert").press("ArrowUp")
        # Gold cap and fight length typed from empty.
        page.locator("#ovds-budget").fill("3000")
        page.locator("#ovds-flen").fill("4.5")
        page.wait_for_timeout(120)
        after = _assert_named(page, cdp)
        assert after == {"opacity": "95", "revert": "21",
                         "budget": "3000", "flen": "4.5"}, after

        # A cleared field keeps its name.
        page.locator("#ovds-budget").fill("")
        page.wait_for_timeout(120)
        cleared = _assert_named(page, cdp)
        assert cleared["budget"] == "", cleared
        assert errors == [], errors
    finally:
        ctx.close()


def test_rebuilt_knob_strip_keeps_names(mock_server, pw_browser):
    """The knob strip is rebuilt from the stored overrides when the champion
    changes back (data-ovds-champ guard); the rebuilt markup itself must
    carry the group and field names."""
    ctx, page, errors = _open(pw_browser, mock_server, "sr", 1920, 1080, None)
    try:
        cdp = ctx.new_cdp_session(page)
        page.locator("#ovds-flen").fill("6")
        page.wait_for_timeout(120)
        rebuilt = page.evaluate(
            "() => { const b = document.querySelector('#ovds-body');"
            " b.removeAttribute('data-ovds-champ');"
            " const k = document.querySelector('#ovds-knobwrap');"
            " k.innerHTML = ''; return true; }")
        assert rebuilt is True
        page.wait_for_selector("#ovds-flen", state="attached", timeout=10_000)
        page.wait_for_function(
            "() => (document.querySelector('#ovds-flen') || {}).value === '6'",
            timeout=10_000)
        vals = _assert_named(page, cdp)
        assert vals["flen"] == "6", vals
        assert errors == [], errors
    finally:
        ctx.close()
