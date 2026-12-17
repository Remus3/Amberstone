"""S144-U-976: the #am-sub line is written only when its words change.

tests/snapshot_panels/test_am_sub_write_once_s144u976.py

Measured in s144 uiux cycle 911 (headless Chromium, a MutationObserver on
#am-sub, 7 s per route): renderActiveMatch (web/js/panels/active_match.js)
set sub.textContent on every 2 s state tick, live and between games, with
the same words each time. A textContent write swaps the text node even
when the words are the same, so the line took 3 or 4 childList mutations
in 7 s on the SR dashboard, the SR overlay and the between-games line under
Build Insights (the Active Match view renders while another view shows).
Each one dropped a text selection in the line and left an accessibility
read of the old node with nothing to resolve. The no-feed fallback (TFT)
already compared before writing and took 0.

Per-tick cost, measured the same run: an idle renderActiveMatch pass costs
about 0.01 ms, so gating the whole off-view pass was not worth a second
code path; the write gate is the fix.

The contract pinned here:

- across state ticks with unchanged words, #am-sub takes no mutation and
  keeps its text node (live SR dashboard, live SR overlay, idle under
  another view, the TFT fallback);
- a change of words still repaints (a new champion, a phase change), and
  data-am-state follows the phase.

The tick witness is the page's own /api/state poll: a response at least a
second after the previous counted one is a new tick, and a third tick
proves the renders of the first two have run.
"""
from __future__ import annotations

import time

import pytest

from tests.snapshot_panels.test_status_triangles_spoken_s144u968 import _open


class StateTicks:
    """Counts the page's /api/state poll ticks from Python.

    One tick can carry two /api/state responses (two pollers), so a
    response is a new tick only when it lands a second or more after the
    previous counted one.
    """

    def __init__(self, page) -> None:
        self.page = page
        self.ticks = 0
        self._last = None
        self._armed = False
        page.on("response", self._on_response)

    def _on_response(self, resp) -> None:
        if not self._armed or not resp.url.split("?")[0].endswith(
                "/api/state"):
            return
        now = time.monotonic()
        if self._last is None or now - self._last >= 1.0:
            self.ticks += 1
            self._last = now

    def arm(self) -> None:
        self.ticks = 0
        self._last = None
        self._armed = True

    def wait(self, n: int, timeout_s: float = 20.0) -> None:
        deadline = time.monotonic() + timeout_s
        while self.ticks < n:
            if time.monotonic() > deadline:
                msg = f"only {self.ticks} state ticks in {timeout_s} s"
                raise AssertionError(msg)
            self.page.wait_for_timeout(200)


_WATCH = """() => {
  const sub = document.getElementById('am-sub');
  const w = {m: 0};
  new MutationObserver((ms) => { w.m += ms.length; }).observe(sub,
    {childList: true, characterData: true, subtree: true});
  window.__u976 = w;
  window.__u976_node = sub.firstChild;
  window.__u976_words = sub.textContent;
}"""

_HELD = """() => {
  const sub = document.getElementById('am-sub');
  const n = window.__u976_node;
  return {
    m: window.__u976.m,
    node_kept: !!n && n.isConnected && n.parentNode === sub,
    words: sub.textContent,
    words_then: window.__u976_words,
    state: sub.dataset.amState || '',
  };
}"""

_SUB_SET = ("(() => { const s = document.getElementById('am-sub');"
            " return !!(s && s.dataset.amState && s.textContent.trim()); })()")

_CASES = {
    "sr-dashboard": ("/?ui_mock=1&mode=sr#active-match", "live"),
    "sr-overlay": ("/?ui_mock=1&mode=sr&overlay=1", "live"),
    "idle-other-view": ("/?ui_mock=1#build-insights", "idle"),
    "tft-fallback": ("/?ui_mock=1&mode=tft#active-match", None),
}


@pytest.mark.parametrize("case", list(_CASES))
def test_am_sub_keeps_its_node_across_ticks(mock_server, pw_browser, case):
    path, want_state = _CASES[case]
    ctx, page, errors = _open(pw_browser, mock_server, path)
    try:
        ticks = StateTicks(page)
        page.wait_for_function(_SUB_SET, timeout=15_000)
        # Past the boot renders (fixture landing, view kick) before watching.
        ticks.arm()
        ticks.wait(1)
        page.evaluate(_WATCH)
        ticks.arm()
        ticks.wait(3)
        held = page.evaluate(_HELD)
        assert held["m"] == 0, (case, held)
        assert held["node_kept"], (case, held)
        assert held["words"].strip(), (case, held)
        assert held["words"] == held["words_then"], (case, held)
        if want_state:
            assert held["state"] == want_state, (case, held)
        assert errors == [], errors
    finally:
        ctx.close()


def test_new_words_still_repaint(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server,
                              "/?ui_mock=1&mode=sr#active-match")
    try:
        page.wait_for_function(_SUB_SET, timeout=15_000)
        got = page.evaluate("""async () => {
          const AM = await import('/js/panels/active_match.js');
          const r = await fetch('/data/ui_mock/active_match_sr.json',
                                {cache: 'no-store'});
          const d = await r.json();
          const sub = document.getElementById('am-sub');
          const before = sub.textContent;
          const lc = d.liveclient;
          const gate = {mode_key: d.mode, liveclient: lc || {},
                        lcu: {phase: 'InProgress'}};
          AM.renderActiveMatch(Object.assign({}, d.coach,
            {champion: 'Ahri'}), {mode: d.mode, lcuPhase: 'InProgress',
            liveclient: lc, gate: gate});
          const live = {words: sub.textContent,
                        state: sub.dataset.amState || ''};
          AM.renderActiveMatch(d.coach, {mode: d.mode,
            lcuPhase: 'ChampSelect', liveclient: null,
            gate: {mode_key: d.mode, liveclient: {},
                   lcu: {phase: 'ChampSelect'}}});
          const idle = {words: sub.textContent,
                        state: sub.dataset.amState || ''};
          return {before: before, live: live, idle: idle};
        }""")
        assert "Ahri" in got["live"]["words"], got
        assert got["live"]["words"] != got["before"], got
        assert got["live"]["state"] == "live", got
        assert got["idle"]["words"] != got["live"]["words"], got
        assert "Ahri" not in got["idle"]["words"], got
        assert got["idle"]["state"] == "idle", got
        assert errors == [], errors
    finally:
        ctx.close()
