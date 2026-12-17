"""
tests/snapshot_panels/test_overlay_tft_compbook_head_s144u836.py
S144-U-836 (s144 uiux): the in-game TFT Comp Book's in-card title head
really hides on the pick card and the passive brief, and the hotkey hint
keeps a lane of its own above the card.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1,
1920x1080 and 2560x1440 with ovscale=1.333, the planner widget reading
web/data/ui_mock/tft_compbook.json):
  - web/js/lib/overlay_tft_comps.js _paint sets the .ovt-head row hidden on
    the pick card and the brief (s182 C5 N5: the card and the brief carry
    their own heading), but the injected rule ".ovc-root .ovt-head
    { display: flex }" ties ".ovc-root [hidden] { display: none }" on
    specificity and comes later, so the head painted anyway: hidden=true,
    computed display flex, an 18 px row (design px) at y 843-861.
  - So the brief read "COMP BOOK" over "Comp Book - 7 comps" (one title,
    twice), and the pick card spent that row on a title the design dropped.
  - The node shim pin (overlay_tft_comps.test.mjs, head.hidden === true)
    passes without a browser, so nothing caught it.
  - The head was load-bearing by accident: the planner's hotkey hint
    (Ctrl+Shift+A, overlay_layout _makeHotkeyHint, absolute at top 6 px,
    right 30 px) sat over its empty right side.

THE FIX. ".ovc-root > .ovt-head[hidden]" wins (display none), and a card or
brief that follows the hidden head starts below the hint's lane (the hint
is one --fs-ov-sigil line at the widget's 6 px top pad, so the lane is
--fs-ov-sigil plus a 2 px gap). The brief now shows one title, the card
leads with the comp label, and both start 6 design px higher than before.

WHAT IS MEASURED (headless Chromium, the painted widget, both scales):
  - every node marked hidden inside the card root paints nothing;
  - the pick card paints no title row; the brief paints exactly one
    "Comp Book" title; the ACTIVE picker keeps its head;
  - the hotkey hint and the drag handle cover no painted text in the card
    root, and the first content block starts within 0-4 design px under
    the hint;
  - the widget has no horizontal or vertical clip.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_PLANNER = ".ovx-widget[data-ovx-id='w-tft-planner']"

_SCALES = {
    "1080p": ({"width": 1920, "height": 1080}, ""),
    "1440p": ({"width": 2560, "height": 1440}, "&ovscale=1.333"),
}
# state -> (selected_comp_id, ACTIVE flip)
_STATES = {
    "card-pinned": ("op-ahri-line", False),
    "card-own-inferred": ("c-5d21e8a0b4", False),
    "brief": (None, False),
    "active": (None, True),
}

# Anchors: an empty table would make every check below vacuous.
assert len(_SCALES) == 2 and len(_STATES) == 4
assert {c["comp_id"] for c in _BOOK["book"]["comps"]} >= {
    p for p, _ in _STATES.values() if p}
assert len(_BOOK["book"]["comps"]) >= 3

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const root = w.querySelector('.ovc-root');
  const R = (q) => ({l: q.left, t: q.top, r: q.right, b: q.bottom});
  const k = w.getBoundingClientRect().width / w.offsetWidth;
  const painted = (e) => e.getClientRects().length > 0;
  const hiddenPainted = [...root.querySelectorAll('[hidden]')]
    .filter(painted).map(e => e.className || e.tagName);
  const texts = [];
  const tw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    if (!n.data.trim()) continue;
    const g = document.createRange(); g.selectNodeContents(n);
    for (const q of g.getClientRects()) {
      if (q.width > 0 && q.height > 0) texts.push({s: n.data.trim().slice(0, 30), ...R(q)});
    }
  }
  const hint = w.querySelector(':scope > .ovx-hotkey-hint');
  const handle = w.querySelector(':scope > .ovx-handle');
  const blocks = [...root.children].filter(e => painted(e) && !e.classList.contains('ovt-head'));
  return {
    k, hiddenPainted, texts,
    head: painted(root.querySelector(':scope > .ovt-head')),
    titles: [...root.querySelectorAll('.ovt-title, .ovc-brief-head')]
      .filter(painted).map(e => e.textContent),
    hint: hint && painted(hint) ? {s: hint.textContent, ...R(hint.getBoundingClientRect())} : null,
    handle: handle && painted(handle) ? R(handle.getBoundingClientRect()) : null,
    first: blocks.length ? {cls: blocks[0].className, ...R(blocks[0].getBoundingClientRect())} : null,
    clipX: w.scrollWidth - w.clientWidth, clipY: w.scrollHeight - w.clientHeight,
  };
}"""


def _paint(mock_server, pw_browser, scale, state):
    viewport, extra = _SCALES[scale]
    pick, active = _STATES[state]
    book = json.loads(json.dumps(_BOOK))
    book["book"]["selected_comp_id"] = pick
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=viewport)
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route(
            "**/data/ui_mock/tft_compbook.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(book)),
        )
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1" + extra,
                  wait_until="domcontentloaded", timeout=15_000)
        if active:
            page.evaluate("() => document.documentElement.classList.add('rc-shell-active')")
        want = ".ovc-row" if active else (".ovc-card" if pick else ".ovc-brief")
        page.wait_for_function(
            "([sel, want]) => { const w = document.querySelector(sel);"
            " const n = w && !w.hidden && w.querySelector(want);"
            " const h = w && w.querySelector(':scope > .ovx-hotkey-hint');"
            " return !!n && !!n.offsetParent && !!h; }",
            arg=[_PLANNER, want], timeout=10_000)
        page.evaluate("() => document.fonts.ready.then(() => true)")
        page.wait_for_timeout(120)
        got = page.evaluate(_READ, _PLANNER)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


def _overlaps(a, b):
    return min(a["r"], b["r"]) - max(a["l"], b["l"]) > 0.5 and \
        min(a["b"], b["b"]) - max(a["t"], b["t"]) > 0.5


@pytest.mark.parametrize("state", sorted(_STATES))
@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_compbook_head_hides_and_hint_keeps_its_lane(mock_server, pw_browser, scale, state):
    m = _paint(mock_server, pw_browser, scale, state)
    where = f"[{scale} {state}]"
    assert m["texts"], f"{where} no painted text read: {m}"
    assert m["hint"] and m["hint"]["s"], f"{where} the planner hint is not painted: {m}"
    assert m["first"], f"{where} no content block painted: {m}"

    # a node marked hidden paints nothing
    assert m["hiddenPainted"] == [], f"{where} hidden yet painted: {m['hiddenPainted']}"

    # one title at most, and the right one per state
    if state.startswith("card"):
        assert not m["head"] and m["titles"] == [], f"{where} the pick card paints a title: {m['titles']}"
    elif state == "brief":
        assert not m["head"] and m["titles"] == ["Comp Book - 7 comps"], \
            f"{where} the brief titles: {m['titles']}"
    else:
        assert m["head"] and m["titles"] == ["Comp Book"], f"{where} the picker head: {m['titles']}"

    # the hint and the drag handle cover no painted text
    for name in ("hint", "handle"):
        box = m[name]
        if not box:
            continue
        hits = [t["s"] for t in m["texts"] if _overlaps(box, t)]
        assert hits == [], f"{where} the {name} covers text {hits}"

    # the hidden head's row is not spent: content starts just under the hint
    if state != "active":
        gap = (m["first"]["t"] - m["hint"]["b"]) / m["k"]
        assert 0 <= gap <= 4, f"{where} {m['first']['cls']} starts {gap:.2f} design px under the hint"

    assert m["clipX"] <= 0 and m["clipY"] <= 0, f"{where} the widget clips: {m['clipX']}, {m['clipY']}"
