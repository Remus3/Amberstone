"""
tests/snapshot_panels/test_every_control_named_s144u791.py
S144-U-791 (s144 lane uiux, cycle 738): every control the dashboard renders
from its ?ui_mock=1 fixtures computes a non-empty accessible name, and none
is named by its placeholder alone.

Why: earlier cycles fixed unnamed controls one at a time (S144-U-730 the PGR
rank select and the Replay scrubber, S144-U-790 three placeholder-named text
inputs) and pinned each by id. Nothing pinned the WHOLE surface, so a new
JS-built control with no name (a bare icon button, a select with no label)
passed every existing test. The static sweep in S144-U-790 reads only
web/index.html and cannot see a control a panel builds at runtime.

MEASURED this cycle (headless Chromium, CDP Accessibility.getFullAXTree,
1920x920, the parent tree 1598b77b94): over the 34 URLs below, plus 108
further states reached by clicking every visible tab, collapsed expander,
<summary> and popup trigger on them (142 states), ZERO focusable or control
nodes had an empty name or a placeholder-sourced name. This guard pins the
34 first-render states (the click walk took 4 minutes, too slow for a
per-push guard; it is recorded in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md).

Contract per URL:
  - every non-ignored AX node whose role is a control role, or which is
    focusable, has a non-empty name, and that name is not sourced from the
    placeholder attribute (table rows and grid cells that are not focusable
    are exempt: a data row needs no name of its own);
  - the page rendered its controls: the named-control count reaches a floor
    set at about half the count measured this cycle, so a page that never
    painted cannot pass vacuously;
  - no page error was raised.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_CONTROL_ROLES = frozenset({
    "button", "link", "textbox", "searchbox", "combobox", "listbox",
    "checkbox", "radio", "switch", "slider", "spinbutton", "tab",
    "menuitem", "menuitemcheckbox", "menuitemradio", "option", "treeitem",
    "gridcell", "row",
})
_EXEMPT_UNFOCUSED = frozenset({"row", "gridcell"})

# (url suffix, floor of named controls). Each floor is half (rounded down,
# at least 1) of the named-control count measured on the parent tree this
# cycle. The TFT views are control-light by design: their panels are read,
# not operated, so their floor is the header (or the overlay launcher).
_URLS = [
    ("/?ui_mock=1#home", 9),
    ("/?ui_mock=1#lobby", 10),
    ("/?ui_mock=1#champ-select", 5),
    ("/?ui_mock=1#session", 4),
    ("/?ui_mock=1#history", 18),
    ("/?ui_mock=1#replay", 4),
    ("/?ui_mock=1#user-builds", 7),
    ("/?ui_mock=1#build-insights", 8),
    ("/?ui_mock=1#settings", 24),
    ("/?ui_mock=1&mode=sr#active-match", 15),
    ("/?ui_mock=1&mode=aram#active-match", 15),
    ("/?ui_mock=1&mode=arena#active-match", 14),
    ("/?ui_mock=1&mode=arena_live#active-match", 12),
    ("/?ui_mock=1&mode=brawl#active-match", 12),
    ("/?ui_mock=1&mode=tft#active-match", 1),
    ("/?ui_mock=1&mode=tft_live#active-match", 1),
    ("/?ui_mock=1&mode=tft_round#active-match", 1),
    ("/?ui_mock=1&mode=mayhem#active-match", 14),
    ("/?ui_mock=1&mode=complete#active-match", 12),
    ("/?ui_mock=1&mode=sr#last-match", 10),
    ("/?ui_mock=1&mode=aram#last-match", 10),
    ("/?ui_mock=1&mode=arena#last-match", 10),
    ("/?ui_mock=1&mode=tft#last-match", 1),
    ("/?ui_mock=1&mode=tft_merged#last-match", 1),
    ("/?ui_mock=1&mode=brawl#last-match", 10),
    ("/?ui_mock=1&mode=sr#champ-select", 5),
    ("/?ui_mock=1&mode=aram#champ-select", 9),
    ("/?ui_mock=1&mode=arena#champ-select", 4),
    ("/?ui_mock=1&overlay=1&mode=sr#active-match", 25),
    ("/?ui_mock=1&overlay=1&mode=aram#active-match", 25),
    ("/?ui_mock=1&overlay=1&mode=arena_live#active-match", 22),
    ("/?ui_mock=1&overlay=1&mode=mayhem#active-match", 24),
    ("/?ui_mock=1&overlay=1&mode=tft_round#active-match", 1),
    ("/?ui_mock=1&overlay=1&mode=tft_live#active-match", 1),
]

# Settle: the ui_mock fetches resolve from local fixtures, then panels paint
# on the next frames. Poll the named-control count until two reads 300 ms
# apart agree, capped at 6 s.
_STABLE_READS = 2
_POLL_MS = 300
_CAP_MS = 6000

_DESCRIBE = (
    "function(){const e=this; if(!e||!e.tagName) return String(e&&e.nodeName);"
    "return e.tagName.toLowerCase()+(e.id?'#'+e.id:'')"
    "+(typeof e.className==='string'&&e.className.trim()?"
    "'.'+e.className.trim().split(/\\s+/).join('.'):'');}"
)


def _name_source(name: dict) -> str:
    src = ""
    for s in name.get("sources") or []:
        if s.get("value") and not s.get("superseded"):
            src = f"{s.get('type', '')}:{s.get('attribute', '')}"
    return src


def _audit(ctx, page):
    """Return (named control count, [offending node descriptions])."""
    cdp = ctx.new_cdp_session(page)
    try:
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
        named, bad = 0, []
        for n in nodes:
            if n.get("ignored"):
                continue
            role = (n.get("role") or {}).get("value", "")
            props = {p["name"]: (p.get("value") or {}).get("value")
                     for p in n.get("properties", [])}
            focusable = bool(props.get("focusable"))
            if role not in _CONTROL_ROLES and not focusable:
                continue
            if role in _EXEMPT_UNFOCUSED and not focusable:
                continue
            nm = n.get("name") or {}
            text = (nm.get("value") or "").strip()
            src = _name_source(nm)
            if text and "placeholder" not in src:
                named += 1
                continue
            desc = "?"
            bid = n.get("backendDOMNodeId")
            if bid:
                obj = cdp.send("DOM.resolveNode", {"backendNodeId": bid})
                r = cdp.send("Runtime.callFunctionOn", {
                    "objectId": obj["object"]["objectId"],
                    "functionDeclaration": _DESCRIBE,
                    "returnByValue": True})
                desc = r["result"].get("value", "?")
            bad.append(f"{role} {desc} name={text!r} src={src or '-'}")
        return named, bad
    finally:
        cdp.detach()


@pytest.mark.parametrize(("url", "floor"), _URLS, ids=[u for u, _ in _URLS])
def test_every_rendered_control_has_a_real_name(url, floor, mock_server,
                                                pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + url, wait_until="load", timeout=15_000)
        last, same, waited = -1, 0, 0
        named, bad = 0, []
        while waited < _CAP_MS:
            page.wait_for_timeout(_POLL_MS)
            waited += _POLL_MS
            named, bad = _audit(ctx, page)
            same = same + 1 if named == last else 0
            last = named
            if same >= _STABLE_READS - 1 and waited >= 900:
                break
        assert bad == [], f"{url}: unnamed or placeholder-named: {bad}"
        assert named >= floor, f"{url}: only {named} named controls"
        assert errors == [], errors
    finally:
        ctx.close()
