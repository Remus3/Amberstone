"""
tests/snapshot_panels/test_champ_benchmarks_retry_s144u636.py
S144-U-636 (s144 uiux): the Build Insights Benchmarks tab
(web/js/panels/champ_benchmarks.js renderChampBenchmarks, GET
/api/champ-benchmarks?mode=<sr|aram|arena>) recovers from a failed or hung
answer, never paints a left mode's failure over the mode on screen, and
keeps a painted table through a failed refresh.

Before: the module marked a mode in flight and cleared the mark only when
the request answered, and build_insights.js renders the tab only when it is
activated or a mode button is pressed, so
  (a) a request that never answered pinned its mode for the page life: the
      tab stayed blank, and every later activation returned at the mark;
  (b) a failed answer painted "Benchmark stats unavailable." and asked
      nobody to render again, so the tab stayed degraded until the operator
      left it and came back;
  (c) a failed answer for a mode the operator had already left (SR painted,
      ARAM pressed while its answer was out, SR pressed back) painted the
      degraded line over the SR table it found on screen;
  (d) a failed refresh of a painted table (its 5 min TTL ran out) swapped
      the table for the degraded line and left the paint signature on the
      table, so the next good answer carrying the same rows was skipped as
      "unchanged" and the degraded line stayed on screen.
Now the fetch runs through web/js/lib/guarded_fetch.js (S144-U-633): a
request settles as failed after 15 s (aborted), the mode is held off for
15 s, then the tab asks again on its own, at most 3 times in a row; a
failure paints only for the mode on screen, keeps that mode's last answer
when it has one (a 5 min old personal-corpus table beats an "unavailable"
line), and the degraded paint clears the signature.

Drive path: /?ui_mock=1#build-insights, the Benchmarks tab and its mode
buttons pressed through the real controls; the mock fixture routes are
answered by page.route, /api/state is refused and time moves with
Playwright's clock. Text-first: hit counts per mode, the mount's paint and
its selected mode button. No pixels. The good answers are the measured mock
payloads (S144-U-570); no game, match or player id anywhere (RM-906).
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
    "sr": (_MOCK / "champ_benchmarks.json").read_text(encoding="utf-8"),
    "aram": (_MOCK / "champ_benchmarks_aram.json").read_text(encoding="utf-8"),
}

_ROUTE = "/data/ui_mock/champ_benchmarks"
_HOLD_MS = 1500

# What the mount shows: "blank", "loading" (S144-U-692, its answer is out),
# "degraded" (its "unavailable" line),
# "table" (a painted table), "empty" (the "No <MODE> benchmark data yet."
# state) or "other", plus the selected mode button.
_PAINT = """() => {
  const h = document.getElementById('bi-bench-mount');
  if (!h) return ['absent', null];
  const sel = h.querySelector('.cb-mode-btn[aria-selected="true"]');
  let paint = 'other';
  if (!h.firstChild) paint = 'blank';
  else if (h.querySelector('.cb-loading')) paint = 'loading';
  else if (/unavailable/.test(h.textContent)) paint = 'degraded';
  else if (h.querySelector('.cb-table')) paint = 'table';
  else if (h.querySelector('.cb-empty')) paint = 'empty';
  return [paint, sel ? sel.dataset.cbMode : null];
}"""


def _mode_of(url):
    return "aram" if "champ_benchmarks_aram" in url else (
        "arena" if "champ_benchmarks_arena" in url else "sr")


class _Tab:
    """One page on the Benchmarks tab. verdicts maps a mode to its answers
    in ask order ("ok" | "fail" | "neterr" | "hang" | "park"); past the list
    every ask is answered ok. "park" holds the request for release_fail()."""

    def __init__(self, mock_server, pw_browser, verdicts, hold_ms=0):
        self.verdicts = verdicts
        self.hold_ms = hold_ms
        self.hits = {"sr": 0, "aram": 0, "arena": 0}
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
            " window.__s144u636Ready = true; });")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/data/ui_mock/champ_benchmarks*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        # Open the tab only once the champion index has landed, so its
        # "rc:champs-ready" repaint cannot add an ask of its own.
        page.wait_for_function("window.__s144u636Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='bench']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='bench']")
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
                      body=_BODY.get(mode, _BODY["aram"]))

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
            f"#bi-bench-mount .cb-mode-btn[data-cb-mode='{mode}']")
        self.settle()

    def reactivate(self):
        self.page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
        self.settle()
        self.page.click("#bi-tabs .bi-tab[data-bi-tab='bench']")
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
            tab = _Tab(mock_server, pw_browser, {"sr": (verdict,)},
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
    assert reads[0][0]["sr"] == 1, reads
    assert reads[1][0]["sr"] == 1, (
        f"{kind}: asked again inside the 15 s window: {reads}")
    # A failed answer says so at once; a hung one is not yet failed, so its
    # mode paints the loading line (S144-U-692; before, a blank mount).
    want = "loading" if kind == "hang" else "degraded"
    assert reads[1][1] == want, (kind, reads)


@pytest.mark.parametrize("kind", _FIRST)
def test_the_tab_asks_again_and_paints_without_a_revisit(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    hits, paint, sel = reads[2]
    assert (hits["sr"], paint, sel) == (2, "table", "sr"), (
        f"{kind}: expected exactly one re-ask and a painted table by 35 s: "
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
        assert (hits["sr"], paint, sel) == (1, "table", "sr"), reads


# ---- (c): a left mode's failure ------------------------------------------

def test_a_left_modes_failure_does_not_paint_over_the_mode_on_screen(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"aram": ("park",)})
    try:
        assert tab.read()[1:] == ("table", "sr"), tab.read()
        tab.press_mode("aram")       # ARAM's answer is held out
        assert tab.hits["aram"] == 1, tab.hits
        tab.press_mode("sr")         # back to SR: its cached table paints
        before = tab.read()
        tab.release_fail()           # ARAM's answer now fails
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert before[1:] == ("table", "sr"), before
    assert after[1:] == ("table", "sr"), (
        f"a failed ARAM answer painted over the SR table: {after}")


def test_the_mode_on_screen_still_says_when_its_own_answer_fails(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"aram": ("fail",)})
    try:
        tab.press_mode("aram")
        hits, paint, _sel = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (hits["aram"], paint) == (1, "degraded"), (hits, paint)


# ---- (d): a failed refresh of a painted table ----------------------------

@_HOLDS
def test_a_failed_refresh_keeps_the_table_and_a_later_answer_shows(
        mock_server, pw_browser, hold_ms):
    tab = _Tab(mock_server, pw_browser, {"sr": ("ok", "fail")}, hold_ms)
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
    assert reads[0][1:] == ("table", "sr"), reads
    assert reads[1][0]["sr"] == 2, reads
    assert reads[1][1:] == ("table", "sr"), (
        f"a failed refresh swapped the table for the degraded line: {reads}")
    assert reads[2][1:] == ("table", "sr"), (
        f"the table did not come back after a good answer: {reads}")
