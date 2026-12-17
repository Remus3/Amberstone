"""
tests/snapshot_panels/test_op_score_mode_loading_s144u953.py
S144-U-953 (s144 uiux): the Build Insights OP Score tab
(web/js/panels/op_score.js renderOpScore) paints the mode the operator
picked as soon as it is picked, even before its answer lands - the
S144-U-693 Game Length step carried to OP Score (the cycle-889 FUTURE).

Before: renderOpScore painted only an answer inside its 5 min TTL, then
asked the route. A mode with no answer yet painted nothing, so
  (a) a mode pressed while its answer was out kept the LEFT mode's chart,
      caption and n under the LEFT mode's selected tab until the answer
      landed (up to the 20 s fetch timeout): the chart said ARAM while the
      operator had asked for SR;
  (b) the first open of the tab was a blank mount for the same wait;
  (c) a mode pressed back while its answer was still out painted nothing,
      so the left mode's chart stayed on screen.
Now a mode with no answer paints the strip (its tab selected, focus kept on
it) over "Loading <MODE> OP-Score stats..." in the aria-busy tabpanel, and
the answer or the "unavailable" line replaces it.

Drive path: /?ui_mock=1#build-insights, the OP Score tab, its mode tabs
driven through the real controls; the op_score mock fixture routes are
answered by page.route (a "park" verdict holds the request) and /api/state
is refused. Text-first: hit counts per mode, the mount's paint, its text,
the selected tab, the tabpanel's aria-busy / aria-labelledby, the focused
control and the loading line's computed font size. No pixels. The good
answers are the measured mock payloads (S144-U-568); no game, match or
player id anywhere (RM-906).
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_BODY = {
    "aram": (_MOCK / "op_score.json").read_text(encoding="utf-8"),
    "sr": (_MOCK / "op_score_sr.json").read_text(encoding="utf-8"),
    "arena": (_MOCK / "op_score_arena.json").read_text(encoding="utf-8"),
}

_READ = """() => {
  const h = document.getElementById('bi-opscore-mount');
  if (!h) return null;
  const sel = h.querySelector('.op-mode-btn[aria-selected="true"]');
  const panel = h.querySelector('[role="tabpanel"]');
  const load = h.querySelector('.op-loading');
  let paint = 'other';
  if (!h.firstChild) paint = 'blank';
  else if (load) paint = 'loading';
  else if (/unavailable/.test(h.textContent)) paint = 'degraded';
  else if (h.querySelector('.op-chart')) paint = 'chart';
  else if (h.querySelector('.op-empty')) paint = 'empty';
  const ae = document.activeElement;
  let focused = null;
  if (ae && h.contains(ae)) focused = ae.getAttribute('data-op-mode') || ae.tagName;
  const r = load ? load.getBoundingClientRect() : null;
  return {
    paint: paint,
    selected: sel ? sel.getAttribute('data-op-mode') : null,
    text: panel ? panel.innerText.trim().slice(0, 120) : '',
    busy: panel ? panel.getAttribute('aria-busy') : null,
    labelledby: panel ? panel.getAttribute('aria-labelledby') : null,
    npanels: h.querySelectorAll('[role="tabpanel"]').length,
    focused: focused,
    chips: h.querySelectorAll('.op-arc-chip').length,
    loadPx: load ? parseFloat(getComputedStyle(load).fontSize) : null,
    loadBottom: r ? r.bottom : null,
    overflowX: document.documentElement.scrollWidth > window.innerWidth,
  };
}"""


def _mode_of(url):
    if "op_score_sr" in url:
        return "sr"
    return "arena" if "op_score_arena" in url else "aram"


class _Tab:
    """One page on the OP Score tab. verdicts maps a mode to its answers in
    ask order ("ok" | "fail" | "park"); past the list every ask is answered
    ok. "park" holds the request for release_ok()."""

    def __init__(self, mock_server, pw_browser, verdicts, wait_first=True):
        self.verdicts = verdicts
        self.hits = {"aram": 0, "sr": 0, "arena": 0}
        self.parked = []
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/data/ui_mock/op_score*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='opscore']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='opscore']")
        self.settle("aram")
        if wait_first:
            page.wait_for_selector("#bi-opscore-mount .op-chart",
                                   timeout=10_000)

    def _answer(self, route, request):
        mode = _mode_of(request.url)
        self.hits[mode] += 1
        seq = self.verdicts.get(mode, ())
        n = self.hits[mode]
        verdict = seq[n - 1] if n <= len(seq) else "ok"
        if verdict == "park":
            self.parked.append((mode, route))
            return
        if verdict == "fail":
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "unavailable"}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=_BODY[mode])

    def settle(self, mode, want=1):
        for _ in range(100):
            if self.hits[mode] >= want:
                break
            self.page.wait_for_timeout(50)
        self.page.wait_for_timeout(300)

    def release_ok(self):
        mode, route = self.parked.pop(0)
        route.fulfill(status=200, content_type="application/json",
                      body=_BODY[mode])
        self.page.wait_for_timeout(400)

    def release_fail(self):
        _mode, route = self.parked.pop(0)
        route.fulfill(status=503, content_type="application/json",
                      body=json.dumps({"ok": False, "error": "unavailable"}))
        self.page.wait_for_timeout(400)

    def press_mode(self, mode):
        self.page.click(f"#bi-opscore-mount .op-mode-btn[data-op-mode='{mode}']")
        self.page.wait_for_timeout(300)

    def key_select(self, key):
        self.page.keyboard.press(key)
        self.page.wait_for_timeout(100)

    def read(self):
        return self.page.evaluate(_READ)

    def close(self):
        try:
            self.page.close()
        finally:
            self.ctx.close()


def test_a_pressed_mode_paints_loading_not_the_left_modes_chart(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr": ("park",)})
    try:
        before = tab.read()
        tab.press_mode("sr")
        during = tab.read()
        hits = dict(tab.hits)
        tab.release_ok()
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (before["paint"], before["selected"]) == ("chart", "aram"), before
    assert hits["sr"] == 1, hits
    assert during["paint"] == "loading", (
        f"SR pressed with its answer out kept another paint: {during}")
    assert during["selected"] == "sr", during
    assert during["text"] == "Loading SR OP-Score stats...", during
    assert during["busy"] == "true", during
    assert during["labelledby"] == "bi-opscore-tab-sr", during
    assert during["npanels"] == 1, during
    # No ARAM shape tag sits over a chart that is not drawn.
    assert during["chips"] == 0, during
    # The click focused the SR tab; the loading swap keeps it there.
    assert during["focused"] == "sr", during
    # Typography + hierarchy: the loading line reads at --fs-sm, above the
    # fold, with no sideways overflow.
    assert during["loadPx"] >= 16, during
    assert during["loadBottom"] <= 920, during
    assert during["overflowX"] is False, during
    # SR's answer replaces the loading line with its chart, not busy.
    assert (after["paint"], after["selected"]) == ("chart", "sr"), after
    assert after["busy"] is None, after
    assert after["focused"] == "sr", after


def test_a_keyboard_selected_mode_paints_loading_and_keeps_focus(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"arena": ("park",)})
    try:
        tab.page.focus("#bi-opscore-mount .op-mode-btn[data-op-mode='aram']")
        tab.key_select("End")
        tab.key_select("Enter")
        tab.settle("arena")
        during = tab.read()
        tab.release_ok()
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (during["paint"], during["selected"]) == ("loading", "arena"), (
        during)
    assert during["text"] == "Loading ARENA OP-Score stats...", during
    assert during["focused"] == "arena", (
        f"the loading swap dropped keyboard focus: {during}")
    assert (after["paint"], after["selected"]) == ("chart", "arena"), after
    assert after["focused"] == "arena", after


def test_the_first_open_paints_loading_not_a_blank_mount(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"aram": ("park",)},
               wait_first=False)
    try:
        during = tab.read()
        hits = dict(tab.hits)
        tab.release_ok()
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert hits["aram"] == 1, hits
    assert (during["paint"], during["selected"]) == ("loading", "aram"), (
        during)
    assert during["text"] == "Loading ARAM OP-Score stats...", during
    assert during["busy"] == "true", during
    assert (after["paint"], after["selected"]) == ("chart", "aram"), after
    assert after["busy"] is None, after


def test_a_mode_pressed_back_while_its_answer_is_out_paints_loading(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr": ("park",)})
    try:
        tab.press_mode("sr")         # SR's answer is held out
        tab.press_mode("aram")       # ARAM's cached chart paints
        back = tab.read()
        tab.press_mode("sr")         # SR again, its answer still out
        again = tab.read()
        hits = dict(tab.hits)
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (back["paint"], back["selected"]) == ("chart", "aram"), back
    assert hits["sr"] == 1, f"the in-flight SR ask was repeated: {hits}"
    assert (again["paint"], again["selected"]) == ("loading", "sr"), (
        f"SR pressed back with its answer out kept the ARAM chart: {again}")
    assert again["text"] == "Loading SR OP-Score stats...", again
    assert again["busy"] == "true", again


def test_a_failed_answer_replaces_the_loading_line_with_unavailable(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr": ("park",)})
    try:
        tab.press_mode("sr")
        during = tab.read()
        tab.release_fail()
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert during["paint"] == "loading", during
    assert (after["paint"], after["selected"]) == ("degraded", "sr"), after
    assert after["text"] == "OP-Score stats unavailable.", after
    assert after["busy"] is None, after
    assert after["focused"] == "sr", after
