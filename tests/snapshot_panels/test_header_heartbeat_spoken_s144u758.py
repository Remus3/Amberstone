"""
tests/snapshot_panels/test_header_heartbeat_spoken_s144u758.py
S144-U-758 (s144 uiux): the dashboard header heartbeat pill says what it is
and the state of the live link in words, not by colour alone.

WHY. #heartbeat (web/index.html, painted "<heart> -", then "<heart> 3:42:10
PM" on every supervisor beat by web/js/main.js) is the only place the
dashboard shows whether its live link to the supervisor is up: setStatus()
paints it --good green when the WebSocket is open and --text-dim at 0.55
opacity otherwise, and puts the bare label ("connected", "closed", "error")
in a hover title. MEASURED headless (Chromium's own accessibility tree, CDP
Accessibility, /?ui_mock=1&mode=tft_round#active-match and mode=sr, 1920x920)
before this slice: the pill was one loose text node, "<heart> -" or
"<heart> 12:00:00 PM", with no name and no state, so a screen reader heard
"black heart suit dash" and a clock with nothing saying what the clock is,
and never heard whether the link was up, lost or retrying (WCAG 1.4.1 /
4.1.2 for that state: colour was its only carrier).

Fix: the painted pill is unchanged (same glyph, same clock, same colours,
same box). The heart is aria-hidden; a visually hidden line before the clock
names the link and its state ("Live link connected, last update" + the
painted clock; "..., no update yet" while the clock is the "-" placeholder,
which is then aria-hidden).

The WebSocket here is a test stand-in the test drives by hand (open, one
beat, close, error), so every state is read on purpose, never on a timer.
"""
import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]

# A WebSocket that never connects on its own; the test drives it.
_DRIVEN_WS = """
(function () {
  window.WebSocket = function DrivenWS(url) {
    this.readyState = 0;
    this.onopen = null; this.onclose = null;
    this.onerror = null; this.onmessage = null;
    window.__rcWs = this;
  };
  window.WebSocket.prototype.send = function () {};
  window.WebSocket.prototype.close = function () {};
  window.WebSocket.CONNECTING = 0;
  window.WebSocket.OPEN = 1;
  window.WebSocket.CLOSING = 2;
  window.WebSocket.CLOSED = 3;
})();
"""

# What a sighted reader sees on the pill: its text minus visually hidden parts.
_PAINT = """() => {
  const hb = document.getElementById('heartbeat');
  const c = hb.cloneNode(true);
  c.querySelectorAll('.hb-sr').forEach((n) => n.remove());
  const sr = hb.querySelector('.hb-sr');
  const sb = sr ? sr.getBoundingClientRect() : null;
  const b = hb.getBoundingClientRect();
  return {
    text: c.textContent.replace(/\\s+/g, ' ').trim(),
    cls: hb.className,
    w: Math.round(b.width), h: Math.round(b.height),
    srBox: sb ? [sb.width, sb.height] : null,
    srPos: sr ? getComputedStyle(sr).position : null,
    color: getComputedStyle(hb).color,
  };
}"""

_CLOCK = re.compile(r"^\d{1,2}:\d{2}:\d{2} (AM|PM)$")
_HEART = "\u2665"


def _spoken(ctx, page) -> str:
    """The text Chromium gives a screen reader inside #heartbeat: every
    non-ignored StaticText under the pill, in order, space-joined."""
    cdp = ctx.new_cdp_session(page)
    try:
        cdp.send("DOM.enable")
        cdp.send("Accessibility.enable")
        root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        node = cdp.send("DOM.querySelector",
                        {"nodeId": root, "selector": "#heartbeat"})["nodeId"]
        backend = cdp.send("DOM.describeNode", {"nodeId": node})["node"]["backendNodeId"]
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    finally:
        cdp.detach()
    by_id = {n["nodeId"]: n for n in nodes}
    start = next((n for n in nodes if n.get("backendDOMNodeId") == backend), None)
    assert start is not None, "the heartbeat pill has no accessibility node"
    out: list[str] = []

    def walk(n):
        if not n.get("ignored") and n.get("role", {}).get("value") == "StaticText":
            out.append(n.get("name", {}).get("value", ""))
            return
        for c in n.get("childIds", []):
            if c in by_id:
                walk(by_id[c])

    walk(start)
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def _fixture(mode: str) -> str:
    return (_ROOT / f"web/data/ui_mock/active_match_{mode}.json").read_text(encoding="utf-8")


@pytest.fixture
def driven(pw_browser, mock_server, request):
    mode = request.param
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_DRIVEN_WS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    body = _fixture(mode)
    page.route(f"**/data/ui_mock/active_match_{mode}.json*",
               lambda route: route.fulfill(status=200, content_type="application/json",
                                           body=body))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("() => !!window.__rcWs", timeout=10_000)
    try:
        yield ctx, page
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


_MODES = ["sr", "tft_round"]


@pytest.mark.parametrize("driven", _MODES, indirect=True)
def test_connecting_says_the_link_and_no_update_yet(driven):
    ctx, page = driven
    p = page.evaluate(_PAINT)
    assert p["text"] == f"{_HEART} -", p
    assert "hb-offline" in p["cls"], p
    assert _spoken(ctx, page) == "Live link connecting, no update yet"


@pytest.mark.parametrize("driven", _MODES, indirect=True)
def test_open_then_a_beat_says_connected_and_names_the_clock(driven):
    ctx, page = driven
    page.evaluate("() => window.__rcWs.onopen({})")
    assert _spoken(ctx, page) == "Live link connected, no update yet"
    page.evaluate(
        "() => window.__rcWs.onmessage({data: JSON.stringify("
        "{type: 'heartbeat', t: Date.now() / 1000})})")
    p = page.evaluate(_PAINT)
    assert p["text"].startswith(f"{_HEART} "), p
    clock = p["text"][2:]
    assert _CLOCK.match(clock), p
    assert "hb-connected" in p["cls"], p
    assert _spoken(ctx, page) == f"Live link connected, last update {clock}"


@pytest.mark.parametrize("driven", _MODES, indirect=True)
def test_a_lost_link_says_so_and_keeps_the_last_update(driven):
    ctx, page = driven
    page.evaluate("() => window.__rcWs.onopen({})")
    page.evaluate(
        "() => window.__rcWs.onmessage({data: JSON.stringify("
        "{type: 'heartbeat', t: Date.now() / 1000})})")
    clock = page.evaluate(_PAINT)["text"][2:]
    # Read in the same task as the close: the reconnect timer has not run.
    page.evaluate("() => { const ws = window.__rcWs; ws.onerror({}); }")
    assert _spoken(ctx, page) == f"Live link error, reconnecting, last update {clock}"
    # The reconnect timer waits at least 500 ms (main.js nextBackoff), so the
    # reads below see the lost state before the retry starts.
    page.evaluate(
        "() => { window.__rcOld = window.__rcWs; window.__rcWs.onclose({code: 1006}); }")
    p = page.evaluate(_PAINT)
    assert p["text"] == f"{_HEART} {clock}", p
    assert "hb-offline" in p["cls"], p
    assert _spoken(ctx, page) == f"Live link lost, reconnecting, last update {clock}"
    # The reconnect attempt opens a new socket and says it is connecting.
    page.wait_for_function("() => window.__rcWs !== window.__rcOld", timeout=15_000)
    assert _spoken(ctx, page) == f"Live link connecting, last update {clock}"


@pytest.mark.parametrize("driven", ["sr"], indirect=True)
def test_the_spoken_line_is_visually_hidden_and_the_pill_keeps_its_box(driven):
    ctx, page = driven
    page.evaluate("() => window.__rcWs.onopen({})")
    page.evaluate(
        "() => window.__rcWs.onmessage({data: JSON.stringify("
        "{type: 'heartbeat', t: Date.now() / 1000})})")
    p = page.evaluate(_PAINT)
    assert p["srPos"] == "absolute", p
    assert p["srBox"] is not None and p["srBox"][0] <= 1 and p["srBox"][1] <= 1, p
    # header.css .hb: 147 px wide at the desktop baseline, one line.
    assert p["w"] == 147, p
    assert p["h"] <= 50, p


def test_the_page_paints_the_heart_only_in_markup_not_in_the_clock_write():
    """The clock write sets only the clock: the heart stays in the markup,
    so a beat can never repaint the pill into one loose text node again."""
    src = (_ROOT / "web/js/main.js").read_text(encoding="utf-8")
    assert "hbEl.textContent" not in src
    html = (_ROOT / "web/index.html").read_text(encoding="utf-8")
    # The heart is the &#9829; entity (7-bit source); it renders as _HEART,
    # which the painted-text reads above assert.
    assert '<span class="hb-glyph" aria-hidden="true">&#9829;</span>' in html
