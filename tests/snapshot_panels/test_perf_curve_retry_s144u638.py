"""
tests/snapshot_panels/test_perf_curve_retry_s144u638.py
S144-U-638 (s144 uiux): the Build Insights Game Flow tab
(web/js/panels/perf_curve.js renderPerfCurve, GET
/api/perf-curve?mode=<aram|sr|arena>&metric=<gold|cs>) recovers from a
failed or hung answer, never paints a left mode's or metric's failure over
the curve on screen, and keeps a painted curve through a failed refresh.

Before: the module marked a (mode, metric) key in flight and cleared the
mark only when the request answered, and build_insights.js renders the tab
only when it is activated or a mode / metric button is pressed, so
  (a) a request that never answered pinned its key for the page life: the
      tab stayed blank, and every later activation returned at the mark;
  (b) a failed answer painted "Game-flow stats unavailable." and asked
      nobody to render again, so the tab stayed degraded until the operator
      left it and came back;
  (c) a failed answer for a mode or metric the operator had already left
      (ARAM gold painted, SR or CS pressed while its answer was out, ARAM
      gold pressed back) painted the degraded line over the ARAM gold curve
      it found on screen;
  (d) a failed refresh of a painted curve (its 5 min TTL ran out) swapped
      the curve for the degraded line, and the degraded paint left the
      signature on the curve, so a later good answer with the same rows was
      skipped as unchanged and the degraded line stayed.
Now the fetch runs through web/js/lib/guarded_fetch.js (S144-U-633), keyed
by (mode, metric): a request settles as failed after 15 s (aborted), the
key is held off for 15 s, then the tab asks again on its own, at most 3
times in a row; a failure paints only for the key on screen and keeps that
key's last answer when it has one; the degraded paint clears the signature.

Drive path: /?ui_mock=1#build-insights, the Game Flow tab and its mode /
metric buttons pressed through the real controls; the mock fixture routes
are answered by page.route, /api/state is refused and time moves with
Playwright's clock. Text-first: hit counts per (mode, metric), the mount's
paint and its selected mode and metric buttons. No pixels. The good answers
are the measured mock payloads (S144-U-566); no game, match or player id
anywhere (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS, settle_answers
from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_KEYS = [f"{m}_{k}" for m in ("aram", "sr", "arena") for k in ("gold", "cs")]
_BODY = {
    key: (_MOCK / ("perf_curve.json" if key == "aram_gold"
                   else f"perf_curve_{key}.json")).read_text(encoding="utf-8")
    for key in _KEYS
}

_ROUTE = "/data/ui_mock/perf_curve"
_HOLD_MS = 1500

# What the mount shows: "blank", "loading" (S144-U-694, its answer is out),
# "degraded" (its "unavailable" line),
# "chart" (a painted curve), "empty" (a "Not enough ..." / "No curve" line)
# or "other", plus the selected mode and pressed metric buttons.
_PAINT = """() => {
  const h = document.getElementById('bi-flow-mount');
  if (!h) return ['absent', null, null];
  const sel = h.querySelector('.pf-mode-btn[aria-selected="true"]');
  const met = h.querySelector('.pf-metric-btn[aria-pressed="true"]');
  let paint = 'other';
  if (!h.firstChild) paint = 'blank';
  else if (h.querySelector('.pf-loading')) paint = 'loading';
  else if (/unavailable/.test(h.textContent)) paint = 'degraded';
  else if (h.querySelector('.pf-chart')) paint = 'chart';
  else if (h.querySelector('.pf-empty')) paint = 'empty';
  return [paint, sel ? sel.dataset.pfMode : null,
          met ? met.dataset.pfMetric : null];
}"""

_URL_KEY = re.compile(r"perf_curve_(aram|sr|arena)_(gold|cs)\.json")


def _key_of(url):
    m = _URL_KEY.search(url)
    return f"{m.group(1)}_{m.group(2)}" if m else "aram_gold"


class _Tab:
    """One page on the Game Flow tab. verdicts maps a "<mode>_<metric>" key
    to its answers in ask order ("ok" | "fail" | "neterr" | "hang" |
    "park"); past the list every ask is answered ok. "park" holds the
    request for release_fail()."""

    def __init__(self, mock_server, pw_browser, verdicts, hold_ms=0):
        self.verdicts = verdicts
        self.hold_ms = hold_ms
        self.hits = dict.fromkeys(_KEYS, 0)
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
            " window.__s144u638Ready = true; });")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/data/ui_mock/perf_curve*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        # Open the tab once the page has settled its first hydration.
        page.wait_for_function("window.__s144u638Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='flow']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='flow']")
        self.settle_first()

    def _answer(self, route, request):
        key = _key_of(request.url)
        ordinal = sum(self.hits.values())
        self.hits[key] += 1
        seq = self.verdicts.get(key, ())
        n = self.hits[key]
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
                      body=_BODY[key])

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
            f"#bi-flow-mount .pf-mode-btn[data-pf-mode='{mode}']")
        self.settle()

    def press_metric(self, metric):
        self.page.click(
            f"#bi-flow-mount .pf-metric-btn[data-pf-metric='{metric}']")
        self.settle()

    def reactivate(self):
        self.page.click("#bi-tabs .bi-tab[data-bi-tab='items']")
        self.settle()
        self.page.click("#bi-tabs .bi-tab[data-bi-tab='flow']")
        self.settle()

    def read(self):
        paint, sel, met = self.page.evaluate(_PAINT)
        return dict(self.hits), paint, sel, met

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
            tab = _Tab(mock_server, pw_browser, {"aram_gold": (verdict,)},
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
    assert reads[0][0]["aram_gold"] == 1, reads
    assert reads[1][0]["aram_gold"] == 1, (
        f"{kind}: asked again inside the 15 s window: {reads}")
    # A failed answer says so at once; a hung one is not yet failed, so its
    # key paints the loading line (S144-U-694; before, a blank mount).
    want = "loading" if kind == "hang" else "degraded"
    assert reads[1][1] == want, (kind, reads)


@pytest.mark.parametrize("kind", _FIRST)
def test_the_tab_asks_again_and_paints_without_a_revisit(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    hits, paint, sel, met = reads[2]
    assert (hits["aram_gold"], paint, sel, met) == (
        2, "chart", "aram", "gold"), (
        f"{kind}: expected exactly one re-ask and a painted curve by 35 s: "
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
    for hits, paint, sel, met in reads:
        assert (hits["aram_gold"], paint, sel, met) == (
            1, "chart", "aram", "gold"), reads
        assert sum(hits.values()) == 1, reads


# ---- (c): a left mode's or metric's failure ------------------------------

@pytest.mark.parametrize(("press", "back", "parked"), [
    ("press_mode:sr", "press_mode:aram", "sr_gold"),
    ("press_metric:cs", "press_metric:gold", "aram_cs"),
])
def test_a_left_keys_failure_does_not_paint_over_the_curve_on_screen(
        mock_server, pw_browser, press, back, parked):
    tab = _Tab(mock_server, pw_browser, {parked: ("park",)})
    try:
        assert tab.read()[1:] == ("chart", "aram", "gold"), tab.read()
        fn, arg = press.split(":")
        getattr(tab, fn)(arg)        # the pressed key's answer is held out
        assert tab.hits[parked] == 1, tab.hits
        fn, arg = back.split(":")
        getattr(tab, fn)(arg)        # back: ARAM gold's cached curve paints
        before = tab.read()
        tab.release_fail()           # the left key's answer now fails
        after = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert before[1:] == ("chart", "aram", "gold"), before
    assert after[1:] == ("chart", "aram", "gold"), (
        f"a failed {parked} answer painted over the ARAM gold curve: {after}")


def test_the_key_on_screen_still_says_when_its_own_answer_fails(
        mock_server, pw_browser):
    tab = _Tab(mock_server, pw_browser, {"sr_gold": ("fail",)})
    try:
        tab.press_mode("sr")
        hits, paint, sel, met = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert (hits["sr_gold"], paint, sel, met) == (
        1, "degraded", "sr", "gold"), (hits, paint, sel, met)


# ---- (d): a failed refresh of a painted curve ----------------------------

@pytest.fixture(scope="module", params=[0, _HOLD_MS], ids=["at_once", "held"])
def refresh(request, mock_server, pw_browser):
    # One page load per case for both (d) tests.
    tab = _Tab(mock_server, pw_browser, {"aram_gold": ("ok", "fail")},
               hold_ms=request.param)
    try:
        reads = [tab.read()]
        tab.jump(301_000)            # the 5 min TTL runs out
        tab.reactivate()             # the refresh fails
        reads.append(tab.read())
        tab.step(16_000)             # back-off out; the nudge asks again
        reads.append(tab.read())
        errors = list(tab.errors)
    finally:
        tab.close()
    return reads, errors


def test_a_failed_refresh_keeps_the_curve(refresh):
    reads, errors = refresh
    assert not errors, errors[:3]
    assert reads[0][1:] == ("chart", "aram", "gold"), reads
    assert reads[1][0]["aram_gold"] == 2, reads
    assert reads[1][1:] == ("chart", "aram", "gold"), (
        f"a failed refresh swapped the curve for the degraded line: {reads}")


def test_a_good_answer_after_a_failed_refresh_shows_the_curve(refresh):
    # Measured on the parent (third answer asked by a revisit): the degraded
    # paint left the signature on the curve, so the good answer with the
    # same rows was skipped as unchanged and the degraded line stayed. Here
    # the third answer is the back-off's own re-ask.
    reads, errors = refresh
    assert not errors, errors[:3]
    assert reads[2][0]["aram_gold"] == 3, reads
    assert reads[2][1:] == ("chart", "aram", "gold"), (
        f"the curve did not come back after a good answer: {reads}")


def test_a_pressed_keys_failure_is_retried_without_a_revisit(
        mock_server, pw_browser):
    # A key reached by a mode press (not the tab's first key) is nudged
    # too: SR fails, its back-off passes, the tab asks SR again on its own
    # and paints SR's curve over the degraded line.
    tab = _Tab(mock_server, pw_browser, {"sr_gold": ("fail",)})
    try:
        tab.press_mode("sr")
        first = tab.read()
        tab.step(16_000)             # back-off out; the nudge re-asks SR
        second = tab.read()
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert first[1:] == ("degraded", "sr", "gold"), first
    assert (second[0]["sr_gold"], second[1], second[2]) == (
        2, "chart", "sr"), second
