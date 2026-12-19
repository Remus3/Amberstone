"""
tests/snapshot_panels/test_duration_winrate_mode_loading_s144u693.py
S144-U-693 (s144 uiux): the Build Insights Game Length tab
(web/js/panels/duration_winrate.js renderDurationWinrate) paints the mode,
or the champion filter, the operator picked as soon as it is picked, even
before its answer lands.

Before (the S144-U-637 FUTURE SHOULD-FIX, the S144-U-692 Benchmarks fix
carried to Game Length): renderDurationWinrate painted only a cached answer,
then asked the route. A (mode, champion) key with no answer yet painted
nothing, so
  (a) a mode pressed while its answer was out kept the LEFT mode's chart
      under the LEFT mode's selected button until the answer landed (up to
      15 s on a hung route) - the chart said ARAM while the operator had
      asked for SR;
  (b) the first open of the tab was a blank mount for the same wait;
  (c) a mode pressed back while its answer was still out, or while its
      failed answer was being held off (15 s), painted nothing at all, so
      the left mode's chart stayed on screen with no request coming to
      replace it inside the back-off;
  (d) a champion typed into the filter kept the all-champion chart, and
      its "(n=2044)" caption, under the filtered picker until the filtered
      answer landed.
Now a key with no answer paints the head (its mode button selected, the
champion picker as filtered) over "Loading <champion> <MODE> game-length
stats..." while its request is out (the tabpanel aria-busy), and the
"unavailable" line while its failure is held off.

Drive path: /?ui_mock=1#build-insights, the Game Length tab, its mode
buttons and champion filter driven through the real controls; the mock
fixture routes are answered by page.route (a "park" verdict holds the
request) and /api/state is refused. Text-first: hit counts per mode, the
mount's paint, its text, the selected mode button, the tabpanel's
aria-busy / aria-labelledby and the focused control. No pixels. The good
answers are the measured mock payloads (S144-U-567); no game, match or
player id anywhere (RM-906).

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
    "aram": (_MOCK / "duration_winrate.json").read_text(encoding="utf-8"),
    "sr": (_MOCK / "duration_winrate_sr.json").read_text(encoding="utf-8"),
    "arena": (_MOCK / "duration_winrate_arena.json").read_text(
        encoding="utf-8"),
}

# What the mount shows, in the S144-U-637 vocabulary plus "loading".
_READ = """() => {
  const h = document.getElementById('bi-duration-mount');
  if (!h) return null;
  const sel = h.querySelector('.dw-mode-btn[aria-selected="true"]');
  const panel = h.querySelector('[role="tabpanel"]');
  const box = h.querySelector('.dw-champ');
  const inp = h.querySelector('.dw-champ-input');
  let paint = 'other';
  if (!h.firstChild) paint = 'blank';
  else if (h.querySelector('.dw-loading')) paint = 'loading';
  else if (/unavailable/.test(h.textContent)) paint = 'degraded';
  else if (h.querySelector('.dw-chart')) paint = 'chart';
  else if (h.querySelector('.dw-empty')) paint = 'empty';
  const ae = document.activeElement;
  let focused = null;
  if (ae && h.contains(ae)) {
    focused = ae.getAttribute('data-dw-mode') ||
      (ae.classList.contains('dw-champ-input') ? 'INPUT' : ae.tagName);
  }
  return {
    paint: paint,
    selected: sel ? sel.dataset.dwMode : null,
    text: panel ? panel.innerText.trim().slice(0, 120) : '',
    busy: panel ? panel.getAttribute('aria-busy') : null,
    labelledby: panel ? panel.getAttribute('aria-labelledby') : null,
    focused: focused,
    value: inp ? inp.value : null,
    filtered: !!(box && box.classList.contains('is-filtered')),
    chip: !!h.querySelector('.dw-chip'),
  };
}"""


def _mode_of(url):
    return "sr" if "duration_winrate_sr" in url else (
        "arena" if "duration_winrate_arena" in url else "aram")


class _Tab:
    """One page on the Game Length tab. verdicts maps a mode to its answers
    in ask order ("ok" | "fail" | "park"); past the list every ask is
    answered ok. "park" holds the request for release_ok()."""

    def __init__(self, mock_server, pw_browser, verdicts, wait_first=True,
                 hold_ms=0):
        self.verdicts = verdicts
        self.hold_ms = hold_ms
        self.hits = {"aram": 0, "sr": 0, "arena": 0}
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
            " window.__s144u693Ready = true; });")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/data/ui_mock/duration_winrate*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        # Open the tab only once the champion index has landed, so its
        # "rc:champs-ready" repaint cannot add a paint of its own.
        page.wait_for_function("window.__s144u693Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='duration']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
        self.settle("aram")
        if wait_first:
            page.wait_for_selector("#bi-duration-mount .dw-chart",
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
        settle_answers(self.page, "/data/ui_mock/duration_winrate", self.parked)

    def release_ok(self):
        mode, route = self.parked.pop(min(self.parked))
        route.fulfill(status=200, content_type="application/json",
                      body=_BODY[mode])
        self.answered()

    def press_mode(self, mode):
        self.page.click(
            f"#bi-duration-mount .dw-mode-btn[data-dw-mode='{mode}']")
        self.answered()

    def type_champion(self, name):
        self.page.focus("#bi-duration-mount .dw-champ-input")
        self.page.keyboard.type(name)
        self.page.keyboard.press("Enter")
        self.answered()

    def read(self):
        return self.page.evaluate(_READ)

    def close(self):
        close_watched(self.ctx, self.page,
                      [route for _, route in self.parked.values()])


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
    assert during["text"] == "Loading SR game-length stats...", during
    assert during["busy"] == "true", during
    assert during["labelledby"] == "bi-duration-tab-sr", during
    # No tendency chip leans over a chart that is not drawn.
    assert during["chip"] is False, during
    # The click focused the SR button; the loading swap keeps it there.
    assert during["focused"] == "sr", during
    # SR's answer replaces the loading line with its chart, not busy.
    assert (after["paint"], after["selected"]) == ("chart", "sr"), after
    assert after["busy"] is None, after
    assert after["focused"] == "sr", after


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
    assert during["text"] == "Loading ARAM game-length stats...", during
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
    assert again["text"] == "Loading SR game-length stats...", again


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
def test_a_mode_pressed_back_inside_its_failure_hold_off_says_unavailable(
        mock_server, pw_browser, hold_ms):
    tab = _Tab(mock_server, pw_browser, {"sr": ("fail",)},
               hold_ms=hold_ms)
    try:
        tab.press_mode("sr")         # SR's answer fails: degraded
        failed = tab.read()
        tab.press_mode("aram")       # ARAM's cached chart paints
        tab.press_mode("sr")         # inside the 15 s hold-off: no ask
        again = tab.read()
        hits = dict(tab.hits)
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (failed["paint"], failed["selected"]) == ("degraded", "sr"), (
        failed)
    assert hits["sr"] == 1, f"asked inside the hold-off: {hits}"
    assert (again["paint"], again["selected"]) == ("degraded", "sr"), (
        f"SR pressed back inside its hold-off kept the ARAM chart: {again}")
    assert again["text"] == "Game-length stats unavailable.", again
    assert again["busy"] is None, again


def test_a_typed_champion_paints_loading_not_the_all_champion_chart(
        mock_server, pw_browser):
    # ARAM's first answer (ALL) is ok; its second ask is the Ahri filter's.
    tab = _Tab(mock_server, pw_browser, {"aram": ("ok", "park")})
    try:
        tab.page.wait_for_function(
            "document.querySelectorAll('#dw-champ-list option').length > 0",
            timeout=10_000)
        tab.type_champion("Ahri")
        during = tab.read()
        hits = dict(tab.hits)
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert hits["aram"] == 2, hits
    assert during["paint"] == "loading", (
        f"the Ahri filter with its answer out kept another paint: {during}")
    assert (during["value"], during["filtered"]) == ("Ahri", True), during
    assert during["selected"] == "aram", during
    assert during["text"] == "Loading Ahri ARAM game-length stats...", during
    assert during["busy"] == "true", during
    # Enter in the input applied the filter; the input keeps focus.
    assert during["focused"] == "INPUT", during
