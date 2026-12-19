"""
tests/snapshot_panels/test_op_score_retry_s144u1072.py
The Build Insights OP Score tab keeps its chart through a failed refresh and
asks again on its own (s144 lane uiux, S144-U-1072).

web/js/panels/op_score.js was the last Build Insights tab with its own fetch:
  - an answer lives 5 min. Opening the tab after that paints the old chart and
    asks again; when that ask failed, "OP-Score stats unavailable." replaced
    the chart;
  - nothing asked again after a failure, so the tab stayed on that line until
    the operator left it and came back.

Contract, the one the Game Length and Game Flow tabs keep (S144-U-637 / 638):
a failed mode is held off 15 s and then asked again without a press, a painted
chart stays while it has no newer answer, and a mode pressed inside its hold-off
says it is unavailable, never that it is loading.

The mock fixture routes are answered by page.route, /api/state is refused and
time moves with Playwright's clock. The answers are the measured mock payloads
(S144-U-568).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_FILE = {"aram": "op_score.json", "sr": "op_score_sr.json",
         "arena": "op_score_arena.json"}
_BODY = {m: json.loads((_MOCK / f).read_text(encoding="utf-8"))
         for m, f in _FILE.items()}

_READ = """() => {
  const h = document.getElementById('bi-opscore-mount');
  const sel = h.querySelector('.op-mode-btn[aria-selected="true"]');
  const ae = document.activeElement;
  let paint = 'other';
  if (!h.firstChild) paint = 'blank';
  else if (h.querySelector('.op-loading')) paint = 'loading';
  else if (/unavailable/.test(h.textContent)) paint = 'degraded';
  else if (h.querySelector('.op-chart')) paint = 'chart';
  const n = /\\(n=(\\d+)\\)/.exec(h.textContent);
  return {paint: paint, mode: sel ? sel.dataset.opMode : null,
          n: n ? Number(n[1]) : null,
          focus: h.contains(ae) ? (ae.dataset.opMode || ae.tagName) : null};
}"""


def _mode_of(url):
    return next((m for m in ("sr", "arena") if f"op_score_{m}" in url), "aram")


class _Tab:
    """One page on the OP Score tab. verdicts maps a mode to its answers in ask
    order: "ok", "fail" (503), "neterr", "hang" (never answered) or a number, a
    good answer that counts that many games. Past the list every ask is "ok"."""

    def __init__(self, mock_server, pw_browser, verdicts):
        self.verdicts = verdicts
        self.hits = dict.fromkeys(_FILE, 0)
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/data/ui_mock/op_score*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='opscore']",
                               timeout=10_000)
        self.show("opscore")
        hung = verdicts.get("aram", ("ok",))[0] == "hang"
        self.until("loading" if hung else None)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_rest):
        self.ctx.close()
        if exc_type is None:
            assert not self.errors, self.errors[:3]

    def _answer(self, route, request):
        mode = _mode_of(request.url)
        seq = self.verdicts.get(mode, ())
        verdict = seq[self.hits[mode]] if self.hits[mode] < len(seq) else "ok"
        self.hits[mode] += 1
        if verdict == "hang":
            return
        if verdict == "neterr":
            route.abort("failed")
        elif verdict == "fail":
            route.fulfill(status=503, json={"ok": False, "error": "unavailable"})
        else:
            extra = {} if verdict == "ok" else {"n_games": verdict}
            route.fulfill(status=200, json={**_BODY[mode], **extra})

    def until(self, paint=None):
        """Wait for a paint; with none given, for any settled one."""
        want = [paint] if paint else ["chart", "degraded"]
        self.page.wait_for_function(
            f"(want) => want.includes(({_READ})().paint)", arg=want,
            timeout=10_000)

    def step(self, seconds):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(seconds):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(20)
        self.page.wait_for_timeout(300)

    def show(self, name):
        self.page.click(f"#bi-tabs .bi-tab[data-bi-tab='{name}']")
        self.page.wait_for_timeout(200)

    def refresh_after_ttl(self):
        """Leave the tab, let its 5 min answer age out, and come back."""
        self.show("items")
        self.page.clock.fast_forward(301_000)
        self.show("opscore")
        self.page.wait_for_timeout(300)

    def press(self, mode):
        self.page.click(f"#bi-opscore-mount .op-mode-btn[data-op-mode='{mode}']")
        self.page.wait_for_timeout(300)

    def read(self):
        return self.page.evaluate(_READ)


@pytest.mark.parametrize(("kind", "wait_s"),
                         [("fail", 13), ("neterr", 13), ("hang", 33)])
def test_a_failed_first_answer_is_asked_again_without_a_press(
        mock_server, pw_browser, kind, wait_s):
    # A hung ask fails at 20 s, so its 15 s hold-off ends 20 s later.
    with _Tab(mock_server, pw_browser, {"aram": (kind,)}) as tab:
        first = tab.read()
        tab.step(wait_s)
        held = (tab.hits["aram"], tab.read()["paint"])
        tab.step(5)
        asked = (tab.hits["aram"], tab.read())
    assert first["paint"] == ("loading" if kind == "hang" else "degraded"), first
    assert held == (1, "degraded"), held
    assert asked[0] == 2, asked
    assert (asked[1]["paint"], asked[1]["mode"]) == ("chart", "aram"), asked


def test_a_failed_refresh_keeps_the_chart_and_the_next_answer_shows(
        mock_server, pw_browser):
    n = _BODY["aram"]["n_games"]
    with _Tab(mock_server, pw_browser, {"aram": ("ok", "fail", n + 1)}) as tab:
        first = tab.read()
        tab.refresh_after_ttl()
        failed = (tab.hits["aram"], tab.read())
        tab.step(17)
        later = (tab.hits["aram"], tab.read())
    assert (first["paint"], first["n"]) == ("chart", n), first
    assert failed[0] == 2, failed
    assert (failed[1]["paint"], failed[1]["n"]) == ("chart", n), (
        f"a failed refresh took the chart away: {failed}")
    assert later[0] == 3, later
    assert (later[1]["paint"], later[1]["n"]) == ("chart", n + 1), later


def test_a_mode_pressed_inside_its_hold_off_says_unavailable(
        mock_server, pw_browser):
    with _Tab(mock_server, pw_browser, {"sr": ("fail",)}) as tab:
        tab.press("sr")
        failed = tab.read()
        tab.press("aram")
        away = tab.read()
        tab.press("sr")
        back = (tab.hits["sr"], tab.read())
        tab.step(17)
        later = (tab.hits["sr"], tab.read())
    assert (failed["paint"], failed["mode"]) == ("degraded", "sr"), failed
    assert (away["paint"], away["mode"]) == ("chart", "aram"), away
    assert back[0] == 1, back
    assert (back[1]["paint"], back[1]["mode"]) == ("degraded", "sr"), back
    # The answer that lands on its own keeps keyboard focus on the mode.
    assert later[0] == 2, later
    assert later[1] == {"paint": "chart", "mode": "sr", "focus": "sr",
                        "n": _BODY["sr"]["n_games"]}, later


def test_an_unreachable_route_is_asked_four_times_then_left_alone(
        mock_server, pw_browser):
    with _Tab(mock_server, pw_browser, {"aram": ("fail",) * 9}) as tab:
        tab.step(90)
        quiet = (tab.hits["aram"], tab.read()["paint"])
        tab.show("items")
        tab.show("opscore")
        again = tab.hits["aram"]
    assert quiet == (4, "degraded"), quiet
    assert again == 5, again


def test_a_healthy_route_is_asked_once(mock_server, pw_browser):
    with _Tab(mock_server, pw_browser, {}) as tab:
        tab.step(25)
        read = (tab.hits, tab.read()["paint"])
    assert read == ({"aram": 1, "sr": 0, "arena": 0}, "chart"), read
