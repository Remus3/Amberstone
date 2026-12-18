"""S144-U-738: every control in the overlay launcher menu says what it is.

tests/snapshot_panels/test_overlay_launcher_menu_names_s144u738.py

The overlay launcher menu (#ovx-launcher-menu, web/js/lib/overlay_layout.js
_renderMenu) holds one row per overlay panel: a show / hide toggle and two
range sliders (opacity "op", size "sz"), then "Reset all panels" and "Done".
Its controls are keyboard reachable (test_overlay_launcher_menu.py, S144-U-736,
S144-U-737), but before this pin the accessibility tree Chromium built for the
open League menu read:
- 20 sliders named only "OP" or "SZ": ten of each, none naming its panel, so
  a keyboard or screen-reader user tabbing the menu could not tell which
  panel a slider sets, and "SZ" says nothing about what it sets.
- each slider value read as a bare "100", with no unit.
- each panel toggle named "[x] Macro Lead" and exposing no pressed state, so
  whether a panel was shown was carried only by the painted "[x]" / "[ ]".
- the menu itself a bare div: its "PANELS" head was loose text, not the name
  of the group it heads.

The contract pinned here, read from Chromium's own accessibility tree (CDP
Accessibility domain) on the real ?overlay=1 page, League and TFT menus:
- the open menu is one group named by its head ("PANELS" / "TFT PANELS");
- every panel toggle is a button named by its panel label alone, with
  aria-pressed true while the panel is shown and false while it is hidden,
  and the name holds when the state flips (the painted "[x] " / "[ ] " stays,
  one text node with its space, as before);
- every slider has a name no other control in the menu has, which names its
  panel, spells what it sets (opacity / size) and keeps its visible label
  ("op" / "sz") so a voice user can still say what they see;
- every slider value reads with its unit ("<n>%"), and follows a keyboard
  change.

Where the value text is read from: the aria-valuetext attribute of the element
behind each slider node, not the node's CDP "valuetext" property. Measured
2026-12-17 on one static page: up to Chromium 147 that property carried
aria-valuetext; on 156 (Electron 45) and 159 it repeats a range input's raw
value ("100") and is empty for a div role=slider. Only the CDP field changed:
read through Windows UI Automation and MSAA, the slider still says "100%" on
147, 156 and 160, so assistive technology gets the attribute's text.
"""
import pytest

from tests.snapshot_panels.test_overlay_launcher_menu import _MENU_READY, _TAP_LAUNCHER
from tests.snapshot_panels.test_overlay_tft_view import _fixture, _open, _wait_tft
from tests.snapshot_panels.test_overlay_view import _open_overlay

# The panel rows as the DOM paints them, in order: the label is the toggle's
# painted text after its 4-char "[x] " / "[ ] " prefix.
_ROWS = """
() => [...document.querySelectorAll('#ovx-launcher-menu .ovx-menu-prow')].map(r => {
  const t = r.querySelector('.ovx-menu-toggle');
  return {
    target: r.dataset.ovxTarget || '',
    label: t.textContent.slice(4),
    prefix: t.textContent.slice(0, 4),
    on: t.dataset.on,
    nodes: t.childNodes.length,
    op: r.querySelectorAll('input[type=range]')[0].value,
    sz: r.querySelectorAll('input[type=range]')[1].value,
  };
})
"""


def _value_text(cdp, node):
    """The value text a slider node announces: aria-valuetext on the node's own
    element, None when it has none (see the module docstring for why not the
    CDP "valuetext" property)."""
    attrs = cdp.send("DOM.describeNode", {
        "backendNodeId": node["backendDOMNodeId"],
    })["node"].get("attributes", [])
    return dict(zip(attrs[::2], attrs[1::2], strict=True)).get("aria-valuetext")


def _ax(page, cdp, selector, role=None):
    """Chromium's accessibility nodes for `selector` (role=None: the node
    itself) or for every node of `role` inside it, in document order. A slider
    node also carries its "valuetext"; no other role does, because a number
    field ignores aria-valuetext."""
    obj = cdp.send("Runtime.evaluate", {
        "expression": f"document.querySelector({selector!r})",
    })["result"]
    assert obj.get("objectId"), f"{selector} not in the DOM"
    if role is None:
        nodes = cdp.send("Accessibility.getPartialAXTree", {
            "objectId": obj["objectId"], "fetchRelatives": False,
        })["nodes"]
    else:
        nodes = cdp.send("Accessibility.queryAXTree", {
            "objectId": obj["objectId"], "role": role,
        })["nodes"]
    out = []
    for n in nodes:
        if n.get("ignored"):
            continue
        props = {p["name"]: p["value"].get("value") for p in n.get("properties", [])}
        entry = {
            "role": (n.get("role") or {}).get("value"),
            "name": (n.get("name") or {}).get("value"),
            "value": (n.get("value") or {}).get("value"),
            "props": props,
        }
        if entry["role"] == "slider":
            entry["valuetext"] = _value_text(cdp, n)
        out.append(entry)
    return out


def _open_league(pw_browser, mock_server):
    ctx, page, errors = _open_overlay(pw_browser, mock_server)
    assert page.evaluate(_TAP_LAUNCHER) is True, "launcher tap dispatched"
    page.wait_for_function(_MENU_READY, timeout=5_000)
    return ctx, page, errors, "PANELS"


def _open_tft(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, _fixture("tft_overlay_live"))
    _wait_tft(page)
    assert page.evaluate(_TAP_LAUNCHER) is True, "launcher tap dispatched"
    page.wait_for_function(_MENU_READY, timeout=5_000)
    return ctx, page, errors, "TFT PANELS"


_OPENERS = {"league": _open_league, "tft": _open_tft}


def _assert_menu_named(page, cdp, head):
    rows = page.evaluate(_ROWS)
    assert rows, "the open menu painted no panel rows"
    labels = [r["label"] for r in rows]
    assert len(set(labels)) == len(labels), f"two panel rows share a label: {labels}"

    group = _ax(page, cdp, "#ovx-launcher-menu")
    assert len(group) == 1, group
    assert group[0]["role"] == "group" and group[0]["name"] == head, (
        f"the open menu must be one group named {head!r}, got {group[0]}"
    )

    buttons = _ax(page, cdp, "#ovx-launcher-menu", role="button")
    toggles = buttons[:len(rows)]
    assert [b["name"] for b in buttons[len(rows):]] == [
        "Reset all panels", "Done (back to play)",
    ], buttons
    for row, b in zip(rows, toggles, strict=True):
        # One text node: the row is a flex box, so a separate box span would be
        # its own flex item and lose its trailing space ("[x]Macro Lead").
        assert row["nodes"] == 1, (
            f"toggle {row['label']!r} must paint its box and label as one text "
            f"node, got {row['nodes']} child nodes"
        )
        assert b["name"] == row["label"], (
            f"a panel toggle must be named by its panel alone, got {b['name']!r} "
            f"for {row['label']!r}"
        )
        want = "true" if row["on"] == "1" else "false"
        assert b["props"].get("pressed") == want, (
            f"toggle {row['label']!r} must say it is {'shown' if want == 'true' else 'hidden'} "
            f"(aria-pressed {want}), got {b['props']}"
        )

    sliders = _ax(page, cdp, "#ovx-launcher-menu", role="slider")
    assert len(sliders) == 2 * len(rows), sliders
    names = [s["name"] for s in sliders]
    assert len(set(names)) == len(names), (
        f"two menu sliders share one name, so neither says which panel it sets: {names}"
    )
    for i, row in enumerate(rows):
        for s, word, vis, val in (
            (sliders[2 * i], "opacity", "op", row["op"]),
            (sliders[2 * i + 1], "size", "sz", row["sz"]),
        ):
            name = s["name"] or ""
            assert row["label"] in name, f"slider {name!r} must name its panel {row['label']!r}"
            assert word in name, f"slider {name!r} must say it sets {word}"
            assert vis in name.split(" ") or f"({vis})" in name, (
                f"slider {name!r} must keep its visible label {vis!r}"
            )
            assert s["value"] == int(val), (
                f"slider {name!r} must expose its live value {val}, got {s['value']!r}"
            )
            assert s["valuetext"] == f"{val}%", (
                f"slider {name!r} must read its value with a unit ({val}%), "
                f"got {s['valuetext']!r}"
            )
    return rows


@pytest.mark.parametrize("game", ["league", "tft"])
def test_every_launcher_menu_control_is_named(mock_server, pw_browser, game):
    ctx, page, errors, head = _OPENERS[game](pw_browser, mock_server)
    try:
        cdp = ctx.new_cdp_session(page)
        _assert_menu_named(page, cdp, head)
        assert errors == [], errors
    finally:
        ctx.close()


def test_toggle_pressed_state_and_slider_value_text_follow_the_keyboard(
    mock_server, pw_browser,
):
    ctx, page, errors, head = _open_league(pw_browser, mock_server)
    try:
        cdp = ctx.new_cdp_session(page)
        before = _assert_menu_named(page, cdp, head)
        first = before[0]
        assert first["on"] == "1" and first["prefix"] == "[x] ", first

        # Hide the first panel from the keyboard: the toggle keeps its name and
        # now says it is not pressed; the painted prefix still flips.
        page.locator("#ovx-launcher-menu .ovx-menu-toggle").first.press("Enter")
        page.wait_for_timeout(120)
        after = _assert_menu_named(page, cdp, head)
        assert after[0]["on"] == "0" and after[0]["prefix"] == "[ ] ", after[0]
        assert after[0]["label"] == first["label"], after[0]

        # Step the first row's opacity down from the keyboard: the value text
        # follows the new value (step 5, so 100 -> 95).
        page.locator(
            f'#ovx-launcher-menu .ovx-menu-prow[data-ovx-target="{first["target"]}"]'
            " input[type=range]"
        ).first.press("ArrowLeft")
        page.wait_for_timeout(120)
        stepped = _assert_menu_named(page, cdp, head)
        assert stepped[0]["op"] == "95", stepped[0]
        assert errors == [], errors
    finally:
        ctx.close()


_REPAINT = """
([ctl, phase]) => {
  window.__oldCtl = document.querySelector(ctl);
  document.body.setAttribute('data-ovx-phase', phase);
}
"""
_REPAINTED = "() => !window.__oldCtl.isConnected"
_FOCUSED = "ctl => document.activeElement === document.querySelector(ctl)"


def _ctl(kind, target):
    return f'#ovx-launcher-menu [data-ovx-ctl="{kind}:{target}"]'


def test_field_reset_repaints_the_open_menu_at_once(mock_server, pw_browser):
    """Alt+Shift+R (the __rcOverlayReset hook) with the menu open: the focused
    slider is back on the reset value in the same task, number and text
    agreeing, focus still on it, and a later repaint does not bring the old
    value back."""
    ctx, page, errors, head = _open_league(pw_browser, mock_server)
    try:
        cdp = ctx.new_cdp_session(page)
        target = _assert_menu_named(page, cdp, head)[0]["target"]
        for kind, key, moved in (("op", "ArrowLeft", "95"), ("sz", "ArrowRight", "110")):
            ctl = _ctl(kind, target)
            page.locator(ctl).press(key)
            assert page.locator(ctl).input_value() == moved
            got = page.evaluate(
                """ctl => {
                  window.__rcOverlayReset();
                  const e = document.querySelector(ctl);
                  return [e.value, e.getAttribute('aria-valuetext'),
                          document.activeElement === e];
                }""", ctl,
            )
            assert got == ["100", "100%", True], (ctl, got)
            page.evaluate(_REPAINT, [ctl, f"repaint-{kind}"])
            page.wait_for_function(_REPAINTED, timeout=5_000)
            assert page.evaluate(_FOCUSED, ctl), f"the repaint dropped focus from {ctl}"
            rows = _assert_menu_named(page, cdp, head)
            assert rows[0][kind] == "100", (ctl, rows[0])
        assert errors == [], errors
    finally:
        ctx.close()


def test_field_reset_leaves_a_closed_menu_closed(mock_server, pw_browser):
    ctx, page, errors, _head = _open_league(pw_browser, mock_server)
    try:
        page.evaluate(_TAP_LAUNCHER)
        page.evaluate("() => window.__rcOverlayReset()")
        assert page.evaluate(
            "() => document.querySelector('#ovx-launcher-menu.ovx-menu-open')"
        ) is None
        assert errors == [], errors
    finally:
        ctx.close()


def test_a_held_arrow_key_keeps_its_value_across_a_repaint(mock_server, pw_browser):
    ctx, page, errors, _head = _open_league(pw_browser, mock_server)
    try:
        ctl = _ctl("op", page.evaluate(_ROWS)[0]["target"])
        page.locator(ctl).focus()
        page.keyboard.down("ArrowLeft")
        page.keyboard.down("ArrowLeft")  # auto-repeat: 100 -> 95 -> 90
        assert page.locator(ctl).input_value() == "90"
        page.evaluate(_REPAINT, [ctl, "repaint-held"])
        page.wait_for_function(_REPAINTED, timeout=5_000)
        assert page.locator(ctl).input_value() == "90", "the repaint lost the chosen value"
        page.keyboard.down("ArrowLeft")  # still held: the new node takes it
        page.keyboard.up("ArrowLeft")
        assert page.locator(ctl).input_value() == "85"
        assert page.locator(ctl).get_attribute("aria-valuetext") == "85%"
        assert errors == [], errors
    finally:
        ctx.close()


def test_a_pointer_drag_keeps_its_value_across_a_repaint(mock_server, pw_browser):
    ctx, page, errors, _head = _open_league(pw_browser, mock_server)
    try:
        ctl = _ctl("op", page.evaluate(_ROWS)[0]["target"])
        box = page.locator(ctl).bounding_box()
        y = box["y"] + box["height"] / 2
        page.mouse.move(box["x"] + box["width"] * 0.8, y)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] * 0.5, y, steps=4)
        mid = page.locator(ctl).input_value()
        assert 30 < int(mid) < 100, mid
        # The observer runs before the next task, so this repaint is decided by
        # the time the second evaluate looks: the dragged node must survive it.
        page.evaluate(_REPAINT, [ctl, "repaint-drag"])
        assert page.evaluate("() => window.__oldCtl.isConnected"), (
            "the repaint destroyed the slider under the pointer"
        )
        assert page.locator(ctl).input_value() == mid
        page.mouse.move(box["x"] + box["width"] * 0.3, y, steps=4)
        page.mouse.up()
        end = page.locator(ctl).input_value()
        assert int(end) < int(mid), ("the drag stopped following", mid, end)
        page.evaluate(_REPAINT, [ctl, "repaint-after-drag"])
        page.wait_for_function(_REPAINTED, timeout=5_000)
        assert page.locator(ctl).input_value() == end, "the repaint lost the dragged value"
        assert page.locator(ctl).get_attribute("aria-valuetext") == f"{end}%"
        assert errors == [], errors
    finally:
        ctx.close()
