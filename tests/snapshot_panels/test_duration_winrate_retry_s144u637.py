"""
tests/snapshot_panels/test_duration_winrate_retry_s144u637.py
S144-U-637 (s144 uiux): the Build Insights Game Length tab
(web/js/panels/duration_winrate.js renderDurationWinrate, GET
/api/duration-winrate?mode=<aram|sr|arena>[&champion=<id>]) recovers from a
failed or hung answer, never paints a left mode's failure over the mode on
screen, and keeps a painted chart through a failed refresh.

Before: the module marked a (mode, champion) key in flight and cleared the
mark only when the request answered, and build_insights.js renders the tab
only when it is activated or a mode button is pressed, so
  (a) a request that never answered pinned its key for the page life: the
      tab stayed blank, and every later activation returned at the mark;
  (b) a failed answer painted "Game-length stats unavailable." and asked
      nobody to render again, so the tab stayed degraded until the operator
      left it and came back;
  (c) a failed answer for a mode the operator had already left (ARAM
      painted, SR pressed while its answer was out, ARAM pressed back)
      painted the degraded line over the ARAM chart it found on screen;
  (d) a failed refresh of a painted chart (its 5 min TTL ran out) swapped
      the chart for the degraded line.
Now the fetch runs through web/js/lib/guarded_fetch.js (S144-U-633), keyed
by (mode, champion): a request settles as failed after 15 s (aborted), the
key is held off for 15 s, then the tab asks again on its own, at most 3
times in a row; a failure paints only for the key on screen and keeps that
key's last answer when it has one (a 5 min old personal-corpus chart beats
an "unavailable" line).

Drive path: /?ui_mock=1#build-insights, the Game Length tab and its mode
buttons pressed through the real controls; the mock fixture routes are
answered by page.route, /api/state is refused and time moves with
Playwright's clock. Text-first: hit counts per mode, the mount's paint and
its selected mode button. No pixels. The good answers are the measured mock
payloads (S144-U-567); no game, match or player id anywhere (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS, settle_answers
from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_BODY = {
    "aram": (_MOCK / "duration_winrate.json").read_text(encoding="utf-8"),
    "sr": (_MOCK / "duration_winrate_sr.json").read_text(encoding="utf-8"),
    "arena": (_MOCK / "duration_winrate_arena.json").read_text(
        encoding="utf-8"),
}

_ROUTE = "/data/ui_mock/duration_winrate"
_HOLD_MS = 1500

# What the mount shows: "blank", "loading" (S144-U-693, its answer is out),
# "degraded" (its "unavailable" line),
# "chart" (a painted chart), "empty" (the "Not enough ... games" state) or
# "other", plus the selected mode button.
_PAINT = """() => {
  const h = document.getElementById('bi-duration-mount');
  if (!h) return ['absent', null];
  const sel = h.querySelector('.dw-mode-btn[aria-selected="true"]');
  let paint = 'other';
  if (!h.firstChild) paint = 'blank';
  else if (h.querySelector('.dw-loading')) paint = 'loading';
  else if (/unavailable/.test(h.textContent)) paint = 'degraded';
  else if (h.querySelector('.dw-chart')) paint = 'chart';
  else if (h.querySelector('.dw-empty')) paint = 'empty';
  return [paint, sel ? sel.dataset.dwMode : null];
}"""


def _mode_of(url):
    return "sr" if "duration_winrate_sr" in url else (
        "arena" if "duration_winrate_arena" in url else "aram")


class _Tab:
    """One page on the Game Length tab. verdicts maps a mode to its answers
    in ask order ("ok" | "fail" | "neterr" | "hang" | "park"); past the list
    every ask is answered ok. "park" holds the request for release_fail()."""

    def __init__(self, mock_server, pw_browser, verdicts, hold_ms=0):
        self.verdicts = verdicts
        self.hold_ms = hold_ms
        self.hits = {"aram": 0, "sr": 0, "arena": 0}
        self.parked = {}  # ordinal of the request -> its route
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(WATCH_ANSWERS)
        page.add_init_script(
            "document.addEventListener('rc:champs-ready', () => {"
            " window.__s144u637Ready = true; });")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/data/ui_mock/duration_winrate*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        # Open the tab only once the champion index has landed, so its
        # "rc:champs-ready" repaint cannot add an ask of its own.
        page.wait_for_function("window.__s144u637Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='duration']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
        self.settle_first()

    def _answer(self, route, request):
        mode = _mode_of(request.url)
        ordinal = sum(self.hits.values())
        self.hits[mode] += 1
        seq = self.verdicts.get(mode, ())
        n = self.hits[mode]
        verdict = seq[n - 1] if n <= len(seq) else "ok"
        if verdict in ("hang", "park"):
            # "hang" is never fulfilled; "park" waits for release_fail().
            self.parked[ordinal] = route
            return
        if self.hold_ms:
            self.page.wait_for_timeout(self.hold_ms)
        if verdict == "neterr":
            route.abort("failed")
            return
        if verdict == "fail":
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "unavailable"}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=_BODY[mode])

    def settle(self, quiet_ms=100):
        # Every answer but a parked one is in, and the page has taken it.
        settle_answers(self.page, _ROUTE, self.parked, quiet_ms)

    def settle_first(self):
        self.page.wait_for_function(
            "(part) => window.__rcAsked(part) >= 1", arg=_ROUTE,
            timeout=15_000)
        self.settle()

    def release_fail(self):
        route = self.parked.pop(min(self.parked))
        route.fulfill(status=503, content_type="application/json",
                      body=json.dumps({"ok": False, "error": "unavailable"}))
        self.settle()

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.settle(quiet_ms=20)
        self.settle()

    def jump(self, ms):
        # Move Date.now past a TTL without running every 1 s slice.
        self.page.clock.fast_forward(ms)
        self.settle()

    def press_mode(self, mode):
        self.page.click(
            f"#bi-duration-mount .dw-mode-btn[data-dw-mode='{mode}']")
        self.settle()

    def reactivate(self):
        self.page.click("#bi-tabs .bi-tab[data-bi-tab='items']")
        self.settle()
        self.page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
        self.settle()

    def read(self):
        paint, sel = self.page.evaluate(_PAINT)
        return dict(self.hits), paint, sel

    def close(self):
        try:
            self.page.unroute_all(behavior="ignoreErrors")
            self.page.close()
        finally:
            self.ctx.close()


# ---- (a) / (b): a failed or hung first answer ----------------------------

_FIRST = ("fail", "neterr", "hang", "fail-held")
_HOLDS = pytest.mark.parametrize("hold_ms", [0, _HOLD_MS],
                                 ids=["at_once", "held"])


@pytest.fixture(scope="module")
def measured():
    return {}


def _first(measured, mock_server, pw_browser, kind):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    if kind not in measured:
        tab = None
        try:
            verdict, _, held = kind.partition("-")
            tab = _Tab(mock_server, pw_browser, {"aram": (verdict,)},
                       hold_ms=_HOLD_MS if held else 0)
            reads = [tab.read()]
            for ms in (5_000, 30_000):
                tab.step(ms)
                reads.append(tab.read())
            # Raised below; an assert here reads as swallowed by the except.
            measured[kind] = AssertionError(tab.errors[:3]) if tab.errors else reads
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[kind] = exc
        finally:
            if tab is not None:
                tab.close()
    if isinstance(measured[kind], Exception):
        raise measured[kind]
    return measured[kind]


@pytest.mark.parametrize("kind", _FIRST)
def test_a_failed_or_hung_first_answer_is_held_off(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    assert reads[0][0]["aram"] == 1, reads
    assert reads[1][0]["aram"] == 1, (
        f"{kind}: asked again inside the 15 s window: {reads}")
    # A failed answer says so at once; a hung one is not yet failed, so its
    # key paints the loading line (S144-U-693; before, a blank mount).
    want = "loading" if kind == "hang" else "degraded"
    assert reads[1][1] == want, (kind, reads)


@pytest.mark.parametrize("kind", _FIRST)
def test_the_tab_asks_again_and_paints_without_a_revisit(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    hits, paint, sel = reads[2]
    assert (hits["aram"], paint, sel) == (2, "chart", "aram"), (
        f"{kind}: expected exactly one re-ask and a painted chart by 35 s: "
        f"{reads}")


@_HOLDS
def test_a_healthy_route_is_asked_once_and_paints(
        mock_server, pw_browser, hold_ms):
    tab = _Tab(mock_server, pw_browser, {}, hold_ms)
    try:
        reads = [tab.read()]
        tab.step(25_000)
        reads.append(tab.read())
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    for hits, paint, sel in reads:
        assert (hits["aram"], paint, sel) == (1, "chart", "aram"), reads


# ---- (c): a left mode's failure ------------------------------------------

def test_a_left_modes_failure_does_not_paint_over_the_mode_on_screen(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr": ("park",)})
    try:
        assert tab.read()[1:] == ("chart", "aram"), tab.read()
        tab.press_mode("sr")         # SR's answer is held out
        assert tab.hits["sr"] == 1, tab.hits
        tab.press_mode("aram")       # back to ARAM: its cached chart paints
        before = tab.read()
        tab.release_fail()           # SR's answer now fails
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert before[1:] == ("chart", "aram"), before
    assert after[1:] == ("chart", "aram"), (
        f"a failed SR answer painted over the ARAM chart: {after}")


def test_the_mode_on_screen_still_says_when_its_own_answer_fails(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr": ("fail",)})
    try:
        tab.press_mode("sr")
        hits, paint, sel = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (hits["sr"], paint, sel) == (1, "degraded", "sr"), (
        hits, paint, sel)


# ---- (d): a failed refresh of a painted chart ----------------------------

@_HOLDS
def test_a_failed_refresh_keeps_the_chart_and_a_later_answer_shows(
        mock_server, pw_browser, hold_ms):
    tab = _Tab(mock_server, pw_browser, {"aram": ("ok", "fail")}, hold_ms)
    try:
        reads = [tab.read()]
        tab.jump(301_000)            # the 5 min TTL runs out
        tab.reactivate()             # the refresh fails
        reads.append(tab.read())
        tab.reactivate()             # asked again by a revisit
        reads.append(tab.read())
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert reads[0][1:] == ("chart", "aram"), reads
    assert reads[1][0]["aram"] == 2, reads
    assert reads[1][1:] == ("chart", "aram"), (
        f"a failed refresh swapped the chart for the degraded line: {reads}")
    assert reads[2][1:] == ("chart", "aram"), (
        f"the chart did not come back after a good answer: {reads}")
