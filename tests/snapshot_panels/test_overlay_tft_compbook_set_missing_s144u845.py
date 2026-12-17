"""
tests/snapshot_panels/test_overlay_tft_compbook_set_missing_s144u845.py
S144-U-845 (s144 uiux): the in-game TFT Comp Book's missing-set line names
the set, "Set 19 data missing", as the dashboard twin does since S144-U-844.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1,
1920x1080 and 2560x1440 with ovscale=1.333, the planner widget reading a
routed web/data/ui_mock/tft_compbook.json body with status "set_not_ingested"
and live_set 19, the shape dashboard/routes_tft.py build_engine_compbook
serves when the live set has no ingested data):
  - web/js/lib/overlay_tft_comps.js compCardModel answered every
    set_not_ingested body with STATUS_TEXT.set_not_ingested, "Set data
    missing for this set", although the route serves the set it means as
    live_set. The status chip read "Set data missing for this set": "this
    set" names nothing a player can act on.
  - The dashboard twin (web/js/panels/tft_comps.js) reads "Set 19 data
    missing" for the same body since S144-U-844, so the two surfaces of
    one book said different things.

THE FIX. compCardModel names a positive integer live_set: "Set <n> data
missing". With no usable live set the generic STATUS_TEXT words stay (the
route only serves set_not_ingested with a live set, but a hand-edited or
stale body must not read "Set null").

WHAT IS MEASURED (headless Chromium, the painted widget, both scales, the
passive HUD and the ACTIVE picker):
  - the painted .ovc-status reads exactly "Set 19 data missing";
  - no painted text says "for this set" or "Set null" / "Set undefined";
  - the status chip is one line, and the widget has no horizontal or
    vertical clip;
  - a body without live_set keeps "Set data missing for this set".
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
_MODES = {"passive": False, "active": True}

# Anchors: the mock is a ready Set 19 book, so the routed variant below is a
# real departure from it, and an empty table would make every check vacuous.
assert _BOOK["status"] == "ready" and _BOOK["live_set"] == 19
assert len(_SCALES) == 2 and len(_MODES) == 2

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const root = w.querySelector('.ovc-root');
  const st = root.querySelector('.ovc-status');
  const painted = (e) => !!e && e.getClientRects().length > 0;
  const texts = [];
  const tw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    const s = n.data.trim();
    if (s && painted(n.parentElement)) texts.push(s);
  }
  const lh = st ? parseFloat(getComputedStyle(st).lineHeight) : 0;
  const pad = st ? parseFloat(getComputedStyle(st).paddingTop)
    + parseFloat(getComputedStyle(st).paddingBottom) : 0;
  return {
    status: painted(st) ? st.textContent : null,
    lines: painted(st) && lh ? Math.round((st.clientHeight - pad) / lh) : 0,
    texts,
    clipX: w.scrollWidth - w.clientWidth, clipY: w.scrollHeight - w.clientHeight,
  };
}"""


def _paint(mock_server, pw_browser, scale, mode, body):
    viewport, extra = _SCALES[scale]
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
                                        body=json.dumps(body)),
        )
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1" + extra,
                  wait_until="domcontentloaded", timeout=15_000)
        if _MODES[mode]:
            page.evaluate("() => document.documentElement.classList.add('rc-shell-active')")
        page.wait_for_function(
            "(sel) => { const w = document.querySelector(sel);"
            " const s = w && !w.hidden && w.querySelector('.ovc-status');"
            " return !!s && !!s.offsetParent && s.textContent.length > 0; }",
            arg=_PLANNER, timeout=10_000)
        page.evaluate("() => document.fonts.ready.then(() => true)")
        page.wait_for_timeout(120)
        got = page.evaluate(_READ, _PLANNER)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


def _missing(live_set):
    body = {k: v for k, v in _BOOK.items() if k != "book"}
    body.update(status="set_not_ingested", set_id=None, book=None,
                set_complete=False, last_match_fit=None)
    if live_set is None:
        body.pop("live_set", None)
    else:
        body["live_set"] = live_set
    return body


@pytest.mark.parametrize("mode", sorted(_MODES))
@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_missing_set_line_names_the_set(mock_server, pw_browser, scale, mode):
    m = _paint(mock_server, pw_browser, scale, mode, _missing(19))
    where = f"[{scale} {mode}]"
    assert m["status"] == "Set 19 data missing", f"{where} status: {m}"
    text = " | ".join(m["texts"])
    assert "for this set" not in text, f"{where} generic words painted: {text}"
    assert "Set null" not in text and "Set undefined" not in text, f"{where} {text}"
    assert m["lines"] == 1, f"{where} the status chip wraps to {m['lines']} lines"
    assert m["clipX"] <= 0 and m["clipY"] <= 0, f"{where} the widget clips: {m['clipX']}, {m['clipY']}"


@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_missing_set_without_live_set_keeps_generic_words(mock_server, pw_browser, scale):
    m = _paint(mock_server, pw_browser, scale, "passive", _missing(None))
    assert m["status"] == "Set data missing for this set", f"[{scale}] status: {m}"
    assert "Set null" not in " | ".join(m["texts"]), m
