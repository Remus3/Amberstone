"""
tests/snapshot_panels/test_header_row1_pills_spoken_s144u759.py
S144-U-759 (s144 uiux): the dashboard header's row-1 pills say what they are
and their value in words; a "-" placeholder says "no data", never a dash.

WHY. MEASURED headless (Chromium's own accessibility tree, CDP
Accessibility, the SSE-fed fixtures sr / aram / arena / tft /
adv_null_fields at /#active-match, 1920x920) before this slice: every pill
was an unnamed generic with its paint as its only text. A screen reader
heard "5:30" (no name: a clock of what?), "-" for vision and zone (no name,
a lone dash), "58% WIN", "- WIN" and "CS -". Their `title` attributes do not
name a generic span, so hover text was the only place the pill said what it
was.

FIX. The painted pills are unchanged (same text, same boxes). Each holds a
visually hidden .pill-sr line (header.css) and its painted parts are
aria-hidden (web/index.html); web/js/lib/header_pill_say.js writes the line
from the painted value ("Win chance 58 percent", "Game clock 5:30",
"Vision score, no data", ...) through a MutationObserver on the value node,
so every writer (main.js renderHeader, map_state.js zone calls) is covered.
The clock's painted text moved into #game-time-val so the pill can hold the
spoken line; #game-time keeps its id, class and box.

Synthetic values only (RM-906).
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_PILLS = ("win-pill", "zone-pill", "game-time", "cs-pill", "vis-pill")
# S144-U-760: CS and vision are operator-hidden in every state (header.css),
# so a reader hears them nowhere; their .pill-sr line is still written, so a
# CSS un-hide brings the spoken value back with the paint.
_SHOWN = ("win-pill", "zone-pill", "game-time")
_SR_LINE = "(id) => document.querySelector('#' + id + ' .pill-sr').textContent"
# header.css desktop widths (the static-pill slot map).
_DESKTOP_W = {"win-pill": 125, "zone-pill": 142, "game-time": 107,
              "cs-pill": 185, "vis-pill": 72}

# Per pill: painted text (visually hidden parts removed), box, and the
# position of its .pill-sr line, if any.
_PAINT = """(id) => {
  const p = document.getElementById(id);
  if (!p) return null;
  const c = p.cloneNode(true);
  c.querySelectorAll('.pill-sr').forEach((n) => n.remove());
  const sr = p.querySelector('.pill-sr');
  const sb = sr ? sr.getBoundingClientRect() : null;
  const b = p.getBoundingClientRect();
  return {
    text: c.textContent.replace(/\\s+/g, ' ').trim(),
    w: Math.round(b.width), h: Math.round(b.height),
    shown: p.checkVisibility(),
    srBox: sb ? [sb.width, sb.height] : null,
    srPos: sr ? getComputedStyle(sr).position : null,
  };
}"""


def _spoken(ctx, page, pill_id: str):
    """Text Chromium gives a screen reader inside the pill: every non-ignored
    StaticText under it, space-joined. None when the pill has no node in
    the accessibility tree (not rendered)."""
    cdp = ctx.new_cdp_session(page)
    try:
        cdp.send("DOM.enable")
        cdp.send("Accessibility.enable")
        root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        node = cdp.send("DOM.querySelector",
                        {"nodeId": root, "selector": f"#{pill_id}"})["nodeId"]
        backend = cdp.send("DOM.describeNode", {"nodeId": node})["node"]["backendNodeId"]
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    finally:
        cdp.detach()
    by_id = {n["nodeId"]: n for n in nodes}
    start = next((n for n in nodes if n.get("backendDOMNodeId") == backend), None)
    if start is None or start.get("ignored"):
        return None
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


def _data(name: str):
    return json.loads((_FIX / f"{name}.json").read_text(encoding="utf-8"))


class _Open:
    def __init__(self, mock_server, pw_browser, env, mode):
        mock_server._store["data"] = env
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            f"document.body.dataset.mode === '{mode}'"
            " && document.body.dataset.view === 'active-match'",
            timeout=15_000)
        page.wait_for_timeout(600)

    def say(self, pill_id):
        return _spoken(self.ctx, self.page, pill_id)

    def paint(self, pill_id):
        return self.page.evaluate(_PAINT, pill_id)

    def close(self):
        try:
            self.page.close()
        finally:
            self.ctx.close()


@pytest.fixture
def open_page(mock_server, pw_browser):
    made: list[_Open] = []

    def _make(env, mode):
        pg = _Open(mock_server, pw_browser, env, mode)
        made.append(pg)
        return pg

    yield _make
    for pg in made:
        errors = pg.errors
        pg.close()
        assert not errors, errors[:3]


def test_sr_pills_say_their_name_and_value(open_page):
    pg = open_page(_data("sr"), "sr")
    assert pg.say("win-pill") == "Win chance 58 percent"
    assert pg.say("game-time") == "Game clock 5:30"
    assert pg.say("vis-pill") is None
    assert pg.say("zone-pill") == "Map zone, no data"
    # The painted pills are what they were: same text, same desktop boxes.
    assert pg.paint("win-pill")["text"] == "58%WIN"
    assert pg.paint("game-time")["text"] == "5:30"
    assert not pg.paint("vis-pill")["shown"]
    assert pg.paint("zone-pill")["text"] == "-"
    for pid in _SHOWN:
        p = pg.paint(pid)
        assert p["w"] == _DESKTOP_W[pid], (pid, p)
        assert p["h"] == 43, (pid, p)


def test_placeholders_say_no_data_never_a_dash(open_page):
    pg = open_page(_data("aram"), "aram")
    assert pg.say("win-pill") == "Win chance, no data"
    assert pg.say("zone-pill") == "Map zone, no data"
    assert pg.say("cs-pill") is None
    assert pg.say("vis-pill") is None
    assert pg.page.evaluate(_SR_LINE, "cs-pill") == "Creep score, no data"
    assert pg.page.evaluate(_SR_LINE, "vis-pill") == "Vision score, no data"
    assert pg.say("game-time") == "Game clock 8:12"
    # The painted placeholders of shown pills stay on screen (static-pill
    # rule); the operator-hidden CS and vision placeholders do not.
    assert pg.paint("win-pill")["text"] == "-WIN"
    assert not pg.paint("cs-pill")["shown"]
    assert not pg.paint("vis-pill")["shown"]
    for pid in _SHOWN:
        p = pg.paint(pid)
        assert p["shown"], (pid, p)
        assert p["w"] == _DESKTOP_W[pid], (pid, p)


def test_a_null_clock_says_no_data(open_page):
    pg = open_page(_data("adv_null_fields"), "sr")
    assert pg.paint("game-time")["text"] == "-"
    assert pg.say("game-time") == "Game clock, no data"


def test_arena_and_tft(open_page):
    pg = open_page(_data("arena"), "arena")
    assert pg.say("win-pill") == "Win chance 42 percent"
    assert pg.say("game-time") == "Game clock 12:45"
    tft = open_page(_data("tft"), "tft")
    assert tft.say("game-time") == "Game clock 18:06"
    # TFT collapses the SR-only pills (header.css): nothing to speak there.
    for pid in ("win-pill", "zone-pill", "cs-pill", "vis-pill"):
        assert tft.say(pid) is None, pid


def test_the_spoken_line_follows_every_writer(open_page):
    """The zone call comes from map_state.js and the CS value from main.js:
    the line follows each write and returns to no data on a reset."""
    pg = open_page(_data("aram"), "aram")
    out = pg.page.evaluate("""async () => {
      const url = performance.getEntriesByType('resource')
        .map((e) => e.name).find((n) => n.includes('/panels/map_state.js'));
      const m = await import(url);
      m.renderZonePill({
        champion: 'Ahri', my_team: 'blue', game_time_s: 900,
        positions: {
          allies: {Ahri: {x: 0.80, y: 0.20}},
          enemies: {Zed: {x: 0.80, y: 0.20}, Lux: {x: 0.80, y: 0.21},
                    Jinx: {x: 0.81, y: 0.20}},
        },
      });
      // Written straight to the value nodes. The CS / vision pills are
      // operator-hidden in every state (S144-U-760): the reader hears
      // nothing, but the spoken line still follows for a future un-hide.
      document.getElementById('cs-val').textContent = '72 \\u00b7 13.1/m';
      document.getElementById('vis-val').textContent = '18';
      return document.getElementById('zone-label').textContent;
    }""")
    assert out == "\u26d4 DEEP ENEMY"
    pg.page.wait_for_timeout(50)
    assert pg.say("zone-pill") == "Map zone deep enemy"
    assert pg.page.evaluate(_SR_LINE, "cs-pill") == "Creep score 72, 13.1 per minute"
    assert pg.page.evaluate(_SR_LINE, "vis-pill") == "Vision score 18"
    assert pg.say("cs-pill") is None
    assert pg.say("vis-pill") is None
    pg.page.evaluate("""async () => {
      const url = performance.getEntriesByType('resource')
        .map((e) => e.name).find((n) => n.includes('/panels/map_state.js'));
      const m = await import(url);
      m.renderZonePill({champion: 'Ahri', my_team: 'blue',
                        game_time_s: 900, positions: null});
    }""")
    pg.page.wait_for_timeout(50)
    assert pg.say("zone-pill") == "Map zone, no data"


def test_the_spoken_line_is_visually_hidden(open_page):
    pg = open_page(_data("aram"), "aram")
    for pid in _PILLS:
        p = pg.paint(pid)
        assert p["srPos"] == "absolute", (pid, p)
        assert p["srBox"] is not None, (pid, p)
        assert p["srBox"][0] <= 1 and p["srBox"][1] <= 1, (pid, p)


def test_the_zone_live_region_speaks_the_line_not_the_glyph():
    """#zone-pill is an aria-live atomic region: its painted call is
    aria-hidden so a change is announced as the spoken line."""
    html = (Path(__file__).resolve().parents[2] / "web/index.html").read_text(
        encoding="utf-8")
    assert '<b id="zone-label" aria-hidden="true">-</b>' in html
    assert '<span class="pill-sr">Map zone, no data</span>' in html
