"""
tests/snapshot_panels/test_champ_benchmarks_mode_loading_s144u692.py
S144-U-692 (s144 uiux): the Build Insights Benchmarks tab
(web/js/panels/champ_benchmarks.js renderChampBenchmarks) paints the mode
the operator picked as soon as it is picked, even before its answer lands.

Before (the S144-U-636 FUTURE SHOULD-FIX): renderChampBenchmarks painted
only a cached answer, then asked the route. A mode with no answer yet
painted nothing, so
  (a) a mode pressed while its answer was out kept the LEFT mode's table
      under the LEFT mode's selected button until the answer landed (up to
      15 s on a hung route) - the table said SR while the operator had
      asked for ARAM;
  (b) the first open of the tab was a blank mount for the same wait;
  (c) a mode pressed back while its answer was still out, or while its
      failed answer was being held off (15 s), painted nothing at all, so
      the left mode's table stayed on screen with no request coming to
      replace it inside the back-off.
Now a mode with no answer paints its own mode bar (its button selected)
over "Loading <MODE> benchmarks..." while its request is out (the tabpanel
aria-busy), and the "unavailable" line while its failure is held off.

Drive path: /?ui_mock=1#build-insights, the Benchmarks tab and its mode
buttons pressed through the real controls; the mock fixture routes are
answered by page.route (a "park" verdict holds the request) and /api/state
is refused. Text-first: hit counts per mode, the mount's paint, its text,
the selected mode button, the tabpanel's aria-busy / aria-labelledby and
the focused control. No pixels. The good answers are the measured mock
payloads (S144-U-570); no game, match or player id anywhere (RM-906).

S144-Q-524: every step waits for the answers it asked for, not a fixed time;
the failure test also runs with each answer kept back 1500 ms ("held").
"""
import json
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
_BODY = {
    "sr": (_MOCK / "champ_benchmarks.json").read_text(encoding="utf-8"),
    "aram": (_MOCK / "champ_benchmarks_aram.json").read_text(encoding="utf-8"),
    "arena": (_MOCK / "champ_benchmarks_arena.json").read_text(encoding="utf-8"),
}

# What the mount shows, in the S144-U-636 vocabulary plus "loading".
_READ = """() => {
  const h = document.getElementById('bi-bench-mount');
  if (!h) return null;
  const sel = h.querySelector('.cb-mode-btn[aria-selected="true"]');
  const panel = h.querySelector('[role="tabpanel"]');
  let paint = 'other';
  if (!h.firstChild) paint = 'blank';
  else if (h.querySelector('.cb-loading')) paint = 'loading';
  else if (/unavailable/.test(h.textContent)) paint = 'degraded';
  else if (h.querySelector('.cb-table')) paint = 'table';
  else if (h.querySelector('.cb-empty')) paint = 'empty';
  const ae = document.activeElement;
  return {
    paint: paint,
    selected: sel ? sel.dataset.cbMode : null,
    text: panel ? panel.innerText.trim().slice(0, 120) : '',
    busy: panel ? panel.getAttribute('aria-busy') : null,
    labelledby: panel ? panel.getAttribute('aria-labelledby') : null,
    focused: (ae && ae.dataset) ? (ae.dataset.cbMode || null) : null,
  };
}"""


def _mode_of(url):
    return "aram" if "champ_benchmarks_aram" in url else (
        "arena" if "champ_benchmarks_arena" in url else "sr")


class _Tab:
    """One page on the Benchmarks tab. verdicts maps a mode to its answers
    in ask order ("ok" | "fail" | "park"); past the list every ask is
    answered ok. "park" holds the request for release()."""

    def __init__(self, mock_server, pw_browser, verdicts, wait_first=True,
                 hold_ms=0):
        self.verdicts = verdicts
        self.hold_ms = hold_ms
        self.hits = {"sr": 0, "aram": 0, "arena": 0}
        self.parked = {}  # ordinal of the request -> (mode, route)
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.add_init_script(WATCH_ANSWERS)
        page.add_init_script(
            "document.addEventListener('rc:champs-ready', () => {"
            " window.__s144u692Ready = true; });")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/data/ui_mock/champ_benchmarks*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        # Open the tab only once the champion index has landed, so its
        # "rc:champs-ready" repaint cannot add a paint of its own.
        page.wait_for_function("window.__s144u692Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='bench']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='bench']")
        self.settle("sr")
        if wait_first:
            page.wait_for_selector("#bi-bench-mount .cb-table",
                                   timeout=10_000)

    def _answer(self, route, request):
        mode = _mode_of(request.url)
        self.hits[mode] += 1
        seq = self.verdicts.get(mode, ())
        n = self.hits[mode]
        verdict = seq[n - 1] if n <= len(seq) else "ok"
        if verdict == "park":
            self.parked[sum(self.hits.values()) - 1] = (mode, route)
            return
        if self.hold_ms:
            self.page.wait_for_timeout(self.hold_ms)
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
        self.answered()

    def answered(self):
        settle_answers(self.page, "/data/ui_mock/champ_benchmarks", self.parked)

    def release_ok(self):
        mode, route = self.parked.pop(min(self.parked))
        route.fulfill(status=200, content_type="application/json",
                      body=_BODY[mode])
        self.answered()

    def press_mode(self, mode):
        self.page.click(
            f"#bi-bench-mount .cb-mode-btn[data-cb-mode='{mode}']")
        self.answered()

    def read(self):
        return self.page.evaluate(_READ)

    def close(self):
        close_watched(self.ctx, self.page,
                      [route for _, route in self.parked.values()])


def test_a_pressed_mode_paints_loading_not_the_left_modes_table(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"aram": ("park",)})
    try:
        before = tab.read()
        tab.press_mode("aram")
        during = tab.read()
        hits = dict(tab.hits)
        tab.release_ok()
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (before["paint"], before["selected"]) == ("table", "sr"), before
    assert hits["aram"] == 1, hits
    assert during["paint"] == "loading", (
        f"ARAM pressed with its answer out kept another paint: {during}")
    assert during["selected"] == "aram", during
    assert during["text"] == "Loading ARAM benchmarks...", during
    assert during["busy"] == "true", during
    assert during["labelledby"] == "bi-bench-tab-aram", during
    # The click focused the ARAM button; the loading swap keeps it there.
    assert during["focused"] == "aram", during
    # The measured ARAM payload is empty: its answer replaces the loading
    # line with the empty state and the panel is no longer busy.
    assert after["paint"] == "empty", after
    assert after["selected"] == "aram", after
    assert after["text"] == "No ARAM benchmark data yet.", after
    assert after["busy"] is None, after


def test_the_first_open_paints_loading_not_a_blank_mount(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr": ("park",)}, wait_first=False)
    try:
        during = tab.read()
        hits = dict(tab.hits)
        tab.release_ok()
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert hits["sr"] == 1, hits
    assert (during["paint"], during["selected"]) == ("loading", "sr"), during
    assert during["text"] == "Loading SR benchmarks...", during
    assert during["busy"] == "true", during
    assert (after["paint"], after["selected"]) == ("table", "sr"), after
    assert after["busy"] is None, after


def test_a_mode_pressed_back_while_its_answer_is_out_paints_loading(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"aram": ("park",)})
    try:
        tab.press_mode("aram")       # ARAM's answer is held out
        tab.press_mode("sr")         # SR's cached table paints
        back = tab.read()
        tab.press_mode("aram")       # ARAM again, its answer still out
        again = tab.read()
        hits = dict(tab.hits)
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (back["paint"], back["selected"]) == ("table", "sr"), back
    assert hits["aram"] == 1, f"the in-flight ARAM ask was repeated: {hits}"
    assert (again["paint"], again["selected"]) == ("loading", "aram"), (
        f"ARAM pressed back with its answer out kept the SR table: {again}")
    assert again["text"] == "Loading ARAM benchmarks...", again


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
def test_a_mode_pressed_back_inside_its_failure_hold_off_says_unavailable(
        mock_server, pw_browser, hold_ms):
    tab = _Tab(mock_server, pw_browser, {"aram": ("fail",)},
               hold_ms=hold_ms)
    try:
        tab.press_mode("aram")       # ARAM's answer fails: degraded
        failed = tab.read()
        tab.press_mode("sr")         # SR's cached table paints
        tab.press_mode("aram")       # inside the 15 s hold-off: no ask
        again = tab.read()
        hits = dict(tab.hits)
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (failed["paint"], failed["selected"]) == ("degraded", "aram"), (
        failed)
    assert hits["aram"] == 1, f"asked inside the hold-off: {hits}"
    assert (again["paint"], again["selected"]) == ("degraded", "aram"), (
        f"ARAM pressed back inside its hold-off kept the SR table: {again}")
    assert again["text"] == "Benchmark stats unavailable.", again
    assert again["busy"] is None, again
