"""
tests/snapshot_panels/test_perf_curve_mode_loading_s144u694.py
S144-U-694 (s144 uiux): the Build Insights Game Flow tab
(web/js/panels/perf_curve.js renderPerfCurve) paints the mode, or the
metric, the operator picked as soon as it is picked, even before its answer
lands.

Before (the S144-U-638 FUTURE SHOULD-FIX, the S144-U-692 / U-693 fix
carried to Game Flow): renderPerfCurve painted only a cached answer, then
asked the route. A (mode, metric) key with no answer yet painted nothing, so
  (a) a mode pressed while its answer was out kept the LEFT mode's curve
      under the LEFT mode's selected button until the answer landed (up to
      15 s on a hung route) - the curve said ARAM while the operator had
      asked for SR;
  (b) a metric pressed while its answer was out kept the gold curve, and
      its "Average cumulative gold" caption, under the Gold button;
  (c) the first open of the tab was a blank mount for the same wait;
  (d) a mode pressed back while its answer was still out, or while its
      failed answer was being held off (15 s), painted nothing at all, so
      the left mode's curve stayed on screen with no request coming to
      replace it inside the back-off.
Now a key with no answer paints the controls (its mode selected, its
metric pressed) over "Loading <MODE> <gold|CS> game-flow stats..." while
its request is out (the tabpanel aria-busy), and the "unavailable" line
while its failure is held off.

Drive path: /?ui_mock=1#build-insights, the Game Flow tab and its mode /
metric buttons pressed through the real controls; the mock fixture routes
are answered by page.route (a "park" verdict holds the request) and
/api/state is refused. Text-first: hit counts per (mode, metric), the
mount's paint, its text, the selected mode and pressed metric buttons, the
tabpanel's aria-busy / aria-labelledby and the focused control. No pixels.
The good answers are the measured mock payloads (S144-U-566); no game,
match or player id anywhere (RM-906).

S144-Q-524: every step waits for the answers it asked for, not a fixed time;
the failure test also runs with each answer kept back 1500 ms ("held").
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    settle_answers,
)
from tests.snapshot_panels.conftest import _WS_STUB

_HOLD_MS = 1500

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_KEYS = [f"{m}_{k}" for m in ("aram", "sr", "arena") for k in ("gold", "cs")]
_BODY = {
    key: (_MOCK / ("perf_curve.json" if key == "aram_gold"
                   else f"perf_curve_{key}.json")).read_text(encoding="utf-8")
    for key in _KEYS
}

# What the mount shows, in the S144-U-638 vocabulary plus "loading".
_READ = """() => {
  const h = document.getElementById('bi-flow-mount');
  if (!h) return null;
  const sel = h.querySelector('.pf-mode-btn[aria-selected="true"]');
  const met = h.querySelector('.pf-metric-btn[aria-pressed="true"]');
  const panel = h.querySelector('[role="tabpanel"]');
  let paint = 'other';
  if (!h.firstChild) paint = 'blank';
  else if (h.querySelector('.pf-loading')) paint = 'loading';
  else if (/unavailable/.test(h.textContent)) paint = 'degraded';
  else if (h.querySelector('.pf-chart')) paint = 'chart';
  else if (h.querySelector('.pf-empty')) paint = 'empty';
  const ae = document.activeElement;
  let focused = null;
  if (ae && h.contains(ae)) {
    focused = ae.getAttribute('data-pf-mode') ||
      ae.getAttribute('data-pf-metric') || ae.tagName;
  }
  return {
    paint: paint,
    selected: sel ? sel.dataset.pfMode : null,
    metric: met ? met.dataset.pfMetric : null,
    text: panel ? panel.innerText.trim().slice(0, 120) : '',
    busy: panel ? panel.getAttribute('aria-busy') : null,
    labelledby: panel ? panel.getAttribute('aria-labelledby') : null,
    focused: focused,
    caption: !!h.querySelector('.pf-caption'),
  };
}"""

_URL_KEY = re.compile(r"perf_curve_(aram|sr|arena)_(gold|cs)\.json")


def _key_of(url):
    m = _URL_KEY.search(url)
    return f"{m.group(1)}_{m.group(2)}" if m else "aram_gold"


class _Tab:
    """One page on the Game Flow tab. verdicts maps a "<mode>_<metric>" key
    to its answers in ask order ("ok" | "fail" | "park"); past the list
    every ask is answered ok. "park" holds the request for release_ok()."""

    def __init__(self, mock_server, pw_browser, verdicts, wait_first=True,
                 hold_ms=0):
        self.verdicts = verdicts
        self.hold_ms = hold_ms
        self.hits = dict.fromkeys(_KEYS, 0)
        self.parked = {}  # ordinal of the request -> (key, route)
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.add_init_script(WATCH_ANSWERS)
        page.add_init_script(
            "document.addEventListener('rc:champs-ready', () => {"
            " window.__s144u694Ready = true; });")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/data/ui_mock/perf_curve*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("window.__s144u694Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='flow']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='flow']")
        self.settle("aram_gold")
        if wait_first:
            page.wait_for_selector("#bi-flow-mount .pf-chart",
                                   timeout=10_000)

    def _answer(self, route, request):
        key = _key_of(request.url)
        self.hits[key] += 1
        seq = self.verdicts.get(key, ())
        n = self.hits[key]
        verdict = seq[n - 1] if n <= len(seq) else "ok"
        if verdict == "park":
            self.parked[sum(self.hits.values()) - 1] = (key, route)
            return
        if self.hold_ms:
            self.page.wait_for_timeout(self.hold_ms)
        if verdict == "fail":
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "unavailable"}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=_BODY[key])

    def settle(self, key, want=1):
        for _ in range(100):
            if self.hits[key] >= want:
                break
            self.page.wait_for_timeout(50)
        self.answered()

    def answered(self):
        settle_answers(self.page, "/data/ui_mock/perf_curve", self.parked)

    def release_ok(self):
        key, route = self.parked.pop(min(self.parked))
        route.fulfill(status=200, content_type="application/json",
                      body=_BODY[key])
        self.answered()

    def press_mode(self, mode):
        self.page.click(
            f"#bi-flow-mount .pf-mode-btn[data-pf-mode='{mode}']")
        self.answered()

    def press_metric(self, metric):
        self.page.click(
            f"#bi-flow-mount .pf-metric-btn[data-pf-metric='{metric}']")
        self.answered()

    def read(self):
        return self.page.evaluate(_READ)

    def close(self):
        close_watched(self.ctx, self.page,
                      [route for _, route in self.parked.values()])


def test_a_pressed_mode_paints_loading_not_the_left_modes_curve(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr_gold": ("park",)})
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
    assert hits["sr_gold"] == 1, hits
    assert during["paint"] == "loading", (
        f"SR pressed with its answer out kept another paint: {during}")
    assert (during["selected"], during["metric"]) == ("sr", "gold"), during
    assert during["text"] == "Loading SR gold game-flow stats...", during
    assert during["busy"] == "true", during
    assert during["labelledby"] == "bi-flow-tab-sr", during
    # No caption describes a curve that is not drawn.
    assert during["caption"] is False, during
    # The click focused the SR button; the loading swap keeps it there.
    assert during["focused"] == "sr", during
    # SR's answer replaces the loading line with its curve, not busy.
    assert (after["paint"], after["selected"]) == ("chart", "sr"), after
    assert after["busy"] is None, after
    assert after["focused"] == "sr", after


def test_a_pressed_metric_paints_loading_not_the_gold_curve(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"aram_cs": ("park",)})
    try:
        tab.press_metric("cs")
        during = tab.read()
        hits = dict(tab.hits)
        tab.release_ok()
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert hits["aram_cs"] == 1, hits
    assert during["paint"] == "loading", (
        f"CS pressed with its answer out kept another paint: {during}")
    assert (during["selected"], during["metric"]) == ("aram", "cs"), during
    assert during["text"] == "Loading ARAM CS game-flow stats...", during
    assert during["busy"] == "true", during
    assert during["focused"] == "cs", during
    assert (after["paint"], after["metric"]) == ("chart", "cs"), after
    assert after["busy"] is None, after
    assert after["focused"] == "cs", after


def test_the_first_open_paints_loading_not_a_blank_mount(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"aram_gold": ("park",)},
               wait_first=False)
    try:
        during = tab.read()
        hits = dict(tab.hits)
        tab.release_ok()
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert hits["aram_gold"] == 1, hits
    assert (during["paint"], during["selected"], during["metric"]) == (
        "loading", "aram", "gold"), during
    assert during["text"] == "Loading ARAM gold game-flow stats...", during
    assert during["busy"] == "true", during
    assert (after["paint"], after["selected"]) == ("chart", "aram"), after
    assert after["busy"] is None, after


def test_a_mode_pressed_back_while_its_answer_is_out_paints_loading(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr_gold": ("park",)})
    try:
        tab.press_mode("sr")         # SR's answer is held out
        tab.press_mode("aram")       # ARAM's cached curve paints
        back = tab.read()
        tab.press_mode("sr")         # SR again, its answer still out
        again = tab.read()
        hits = dict(tab.hits)
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (back["paint"], back["selected"]) == ("chart", "aram"), back
    assert hits["sr_gold"] == 1, f"the in-flight SR ask was repeated: {hits}"
    assert (again["paint"], again["selected"]) == ("loading", "sr"), (
        f"SR pressed back with its answer out kept the ARAM curve: {again}")
    assert again["text"] == "Loading SR gold game-flow stats...", again


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
def test_a_mode_pressed_back_inside_its_failure_hold_off_says_unavailable(
        mock_server, pw_browser, hold_ms):
    tab = _Tab(mock_server, pw_browser, {"sr_gold": ("fail",)},
               hold_ms=hold_ms)
    try:
        tab.press_mode("sr")         # SR's answer fails: degraded
        failed = tab.read()
        tab.press_mode("aram")       # ARAM's cached curve paints
        tab.press_mode("sr")         # inside the 15 s hold-off: no ask
        again = tab.read()
        hits = dict(tab.hits)
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (failed["paint"], failed["selected"]) == ("degraded", "sr"), (
        failed)
    assert hits["sr_gold"] == 1, f"asked inside the hold-off: {hits}"
    assert (again["paint"], again["selected"]) == ("degraded", "sr"), (
        f"SR pressed back inside its hold-off kept the ARAM curve: {again}")
    assert again["text"] == "Game-flow stats unavailable.", again
    assert again["busy"] is None, again
