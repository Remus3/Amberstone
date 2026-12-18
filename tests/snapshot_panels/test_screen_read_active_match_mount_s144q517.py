"""The SCREEN READ button and its answer show in the Active Match head.

tests/snapshot_panels/test_screen_read_active_match_mount_s144q517.py
S144-Q-517 (found by the RM-2189 audit). The button sat in the RIGHT NOW
panel, which every view hides, so the one-click Sonnet read of the game
screen could not be started from the dashboard. It now sits in the Active
Match view head, beside the status line.

Pinned, in headless Chromium against the mock server:
  - sr, aram, arena and tft: the button shows, is at least 42 px high and takes
    the pointer; at rest it moves no pane and adds no head height;
  - one click sends one screen_read command, and a 22-word answer (the
    length the prompt asks for) moves neither the button nor a pane at
    1920x920;
  - the longest answer (280 characters) is never cut and never pushes the
    page sideways, from 1920 down to 360 px wide;
  - a read is kept until the next click, so the pill prints how old it is;
  - TFT has both since S144-Q-521 (the read got a TFT prompt);
  - neither shows on the overlay HUD, League or TFT;
  - button and pill text reach 4.5:1 in all six themes.
"""
from __future__ import annotations

import json
import time

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_NOTE = ("Enemy jungler was last seen topside; push this wave now, then recall "
         "before drake spawns and ward the river entrance on your way back.")
_LONG = ("Hold the wave near your tower until support returns. " * 6)[:280]
_STILL = ("*, *::before, *::after { transition: none !important;"
          " animation: none !important; }")

_LAYOUT = """() => {
  const box = (s) => {
    const r = document.querySelector('#view-active-match ' + s)
      .getBoundingClientRect();
    return [r.x, r.y, r.width, r.height].map((v) => Math.round(v * 10) / 10);
  };
  return { head: box('.view-section-head'), call: box('.am-pane-call'),
           build: box('.am-pane-build'), map: box('.am-pane-map') };
}"""

_READ = """() => {
  const view = document.getElementById('view-active-match');
  const one = (id) => {
    const n = document.getElementById(id);
    const r = n.getBoundingClientRect();
    const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    return { shown: n.checkVisibility() && r.width > 0 && r.height > 0,
      inHead: !!n.closest('#view-active-match .view-section-head'),
      box: [r.x, r.y, r.width, r.height].map((v) => Math.round(v * 10) / 10),
      hit: hit === n, text: n.textContent, cls: n.className,
      cut: Math.max(n.scrollHeight - n.clientHeight,
                    n.scrollWidth - n.clientWidth),
      after: getComputedStyle(n, '::after').content,
      afterWrap: getComputedStyle(n, '::after').whiteSpace };
  };
  const v = view.getBoundingClientRect();
  return { btn: one('rn-sr-btn'), pill: one('rn-sr-pill'),
    disabled: document.getElementById('rn-sr-btn').disabled,
    view: [v.left, v.right], side: view.scrollWidth - view.clientWidth };
}"""


def _doc(status, text="", age_s=0.0, error=""):
    now = time.time() - age_s
    return {"status": status, "text": text, "error": error, "ts": now}


class _Page:
    """One Active Match page whose state the test can change while it runs."""

    def __init__(self, mock_server, pw_browser, fixture="sr", size=(1920, 920),
                 doc=None, query=""):
        mock_server.set_fixture(fixture)
        self.store = mock_server._store
        if doc:
            self.land(doc)
        self.errors: list[str] = []
        self.posts: list[dict] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": size[0], "height": size[1]})
        self.page = page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/api/minimap-crop*",
                   lambda r: r.fulfill(status=404, body=""))
        page.route("**/api/command", self._command)
        page.goto(f"{mock_server.url}/{query}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(m) => document.body.dataset.view === 'active-match'"
            " && document.body.dataset.mode === m", arg=fixture,
            timeout=10_000)
        page.add_style_tag(content=_STILL)

    def _command(self, route):
        self.posts.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json",
                      body='{"ok":true}')

    def land(self, doc):
        self.store["data"] = {**self.store["data"], "screen_read": doc}

    def wait_pill(self, cls):
        self.page.wait_for_selector(f"#rn-sr-pill.{cls}", state="attached",
                                    timeout=10_000)

    def read(self):
        return self.page.evaluate(_READ)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if not any(exc):
            assert not self.errors, self.errors[:3]


@pytest.mark.parametrize("fixture", ["sr", "aram", "arena", "tft"])
def test_the_button_shows_and_moves_nothing_at_rest(
        mock_server, pw_browser, fixture):
    with _Page(mock_server, pw_browser, fixture) as p:
        got = p.read()
        # Both layouts in one script, so no page timer runs between them.
        with_btn, without = p.page.evaluate(
            "() => { const m = " + _LAYOUT + "; const a = m();"
            " const b = document.getElementById('rn-sr-btn');"
            " b.style.display = 'none'; const c = m();"
            " b.style.display = ''; return [a, c]; }")
    assert got["btn"]["shown"] and got["btn"]["inHead"], got["btn"]
    assert got["btn"]["hit"], got["btn"]
    assert got["btn"]["box"][3] >= 42, got["btn"]
    assert not got["pill"]["shown"] and got["pill"]["inHead"], got["pill"]
    assert with_btn == without


@pytest.mark.parametrize("fixture", ["sr", "tft"])
def test_one_click_reads_once_and_the_answer_moves_nothing(
        mock_server, pw_browser, fixture):
    with _Page(mock_server, pw_browser, fixture) as p:
        before, panes = p.read(), p.page.evaluate(_LAYOUT)
        p.page.click("#rn-sr-btn")
        p.wait_pill("is-pending")
        pending = p.read()
        p.land(_doc("ok", _NOTE))
        p.wait_pill("is-ok")
        after = p.read()
        assert p.posts == [{"command": "screen_read"}]
        assert p.page.evaluate(_LAYOUT) == panes
    assert pending["pill"]["shown"] and pending["disabled"], pending
    assert after["pill"]["shown"] and after["pill"]["text"] == _NOTE
    assert after["pill"]["cut"] <= 0, after["pill"]
    assert not after["disabled"]
    assert before["btn"]["box"] == pending["btn"]["box"] == after["btn"]["box"]


def test_the_keyboard_reaches_the_button_with_a_drawn_ring(
        mock_server, pw_browser):
    with _Page(mock_server, pw_browser) as p:
        p.page.evaluate("() => { const t = document.getElementById("
                        "'am-view-title'); t.tabIndex = -1; t.focus(); }")
        p.page.keyboard.press("Tab")
        got = p.page.evaluate(
            "() => { const n = document.activeElement;"
            " const s = getComputedStyle(n);"
            " const r = n.getBoundingClientRect();"
            " const v = n.closest('.view-section').getBoundingClientRect();"
            " const out = parseFloat(s.outlineWidth)"
            "   + parseFloat(s.outlineOffset);"
            " return [n.id, s.outlineStyle, s.outlineWidth,"
            "   r.top - out >= v.top]; }")
        p.page.keyboard.press("Enter")
        p.wait_pill("is-pending")
        assert len(p.posts) == 1, p.posts
    # The last item: the view scrolls, so it would cut a ring that left it.
    assert got == ["rn-sr-btn", "solid", "2px", True]


@pytest.mark.parametrize(("fixture", "size"), [
    ("sr", (1920, 920)), ("sr", (1280, 720)), ("sr", (1199, 720)),
    ("sr", (923, 1280)), ("sr", (721, 900)), ("sr", (640, 460)),
    ("sr", (360, 740)), ("tft", (1920, 920)), ("tft", (923, 1280)),
    ("tft", (360, 740))])
def test_the_longest_answer_is_whole_at_every_width(
        mock_server, pw_browser, fixture, size):
    with _Page(mock_server, pw_browser, fixture, size=size,
               doc=_doc("ok", _LONG)) as p:
        p.wait_pill("is-ok")
        got = p.read()
        # The same page with no answer, in one script: no timer in between.
        moved = p.page.evaluate("""() => {
          const pill = document.getElementById('rn-sr-pill');
          const x = () => { const r = document.getElementById('rn-sr-btn')
            .getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; };
          const a = x(); pill.hidden = true; const b = x();
          pill.hidden = false;
          return a.some((v, i) => Math.abs(v - b[i]) > 0.5) ? [a, b] : null;
        }""")
    assert moved is None, ("the answer moved the button", moved)
    left, right = got["view"]
    for part in ("btn", "pill"):
        x, _, w, h = got[part]["box"]
        assert got[part]["shown"] and h > 0, (part, got[part])
        assert x >= left and x + w <= right + 0.5, (part, got[part], right)
    assert got["pill"]["text"] == _LONG.strip()
    assert got["pill"]["cut"] <= 0, got["pill"]
    assert got["pill"]["box"][2] >= 240, got["pill"]
    assert got["side"] <= 0, got["side"]
    bx, by, bw, bh = got["btn"]["box"]
    px, py, pw, ph = got["pill"]["box"]
    assert (bx + bw <= px or px + pw <= bx
            or by + bh <= py or py + ph <= by), ("overlap", got)


@pytest.mark.parametrize(("status", "cls"), [("ok", "is-ok"), ("error", "is-error")])
def test_an_old_read_prints_its_age(mock_server, pw_browser, status, cls):
    doc = _doc(status, _NOTE if status == "ok" else "", 3 * 86400 + 60,
               "" if status == "ok" else "no_fresh_frame")
    with _Page(mock_server, pw_browser, doc=doc) as p:
        p.wait_pill(cls)
        got = p.read()
        assert "3d ago" in got["pill"]["after"], got["pill"]
        assert got["pill"]["afterWrap"] == "nowrap", got["pill"]
        # A click replaces it: the new state carries no old age.
        p.page.click("#rn-sr-btn")
        p.wait_pill("is-pending")
        assert "ago" not in p.read()["pill"]["after"]


@pytest.mark.parametrize("fixture", ["sr", "tft"])
def test_the_overlay_shows_neither(mock_server, pw_browser, fixture):
    with _Page(mock_server, pw_browser, fixture, doc=_doc("ok", _NOTE),
               query="?overlay=1") as p:
        p.wait_pill("is-ok")
        assert p.page.evaluate("document.body.dataset.shell") == "overlay"
        hud = p.read()
    assert not hud["btn"]["shown"], hud["btn"]
    assert not hud["pill"]["shown"], hud["pill"]


@pytest.mark.parametrize("theme", _THEMES)
def test_button_and_pill_text_reach_aa(mock_server, pw_browser, theme):
    with _Page(mock_server, pw_browser, doc=_doc("ok", _NOTE),
               query=f"?theme={theme}") as p:
        p.wait_pill("is-ok")
        got = p.page.evaluate("() => {" + _HELPERS + """
          const out = {};
          const grab = (k, n) => { const s = surface(n);
            out[k] = [over(rgba(getComputedStyle(n).color), s), s]; };
          const pill = document.getElementById('rn-sr-pill');
          grab('button', document.getElementById('rn-sr-btn'));
          const was = pill.className;
          for (const c of ['is-pending', 'is-ok', 'is-error']) {
            pill.className = 'rn-sr-pill ' + c; grab(c, pill);
          }
          pill.className = was;
          return [document.documentElement.dataset.theme || 'hextech', out];
        }""")
    assert got[0] == theme
    assert len(got[1]) == 4
    low = {k: round(_ratio(fg, bg), 2) for k, (fg, bg) in got[1].items()
           if _ratio(fg, bg) < 4.5}
    assert not low, (theme, low)
