"""S144-U-975: the Coach call and the GAP chip repaint only when their words change.

tests/snapshot_panels/test_call_capgap_paint_once_s144u975.py

Measured in s144 uiux cycle 910 (S144-U-974 census, headless Chromium,
MutationObserver over the whole document, 14 ui_mock routes x 2 boots, 9 s
each): after the first second of a boot only two mounts ever drop element
nodes, and they drop them on every 2 s state tick with nothing changed:

- #am-call-body, on EVERY route (the Active Match view is built even while
  another view shows): the live League path and the between-games path
  of renderActiveMatch (web/js/panels/active_match.js) cleared the pane
  and re-appended the same lines each tick. Only the no-feed fallback
  (TFT) carried a signature gate.
- #am-sugg-capability-gap, on the SR dashboard and the SR overlay:
  renderCapabilityGapChip rebuilt the chip's innerHTML each tick.

A rebuild with the same words is not harmless: a text selection in the
call is dropped every 2 s, a screen reader's reading position in it is
lost to a detached node, and an accessibility read that resolves the old
node snapshots nothing (the S144-U-971 race). The contract pinned here:

- once painted, the call lines and the chip keep their nodes across
  state ticks while their words are unchanged (live SR dashboard, live
  SR overlay, and the between-games line on another view);
- a change of words still repaints (a new RIGHT NOW line, a new GAP
  verdict), so the gate never freezes a stale call.

The tick witness is #am-sub: renderActiveMatch rewrites its text on every
tick (textContent, a childList mutation even when the words are the same),
so its mutation count says how many ticks the window held.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_status_triangles_spoken_s144u968 import _open

# Watches the call body, the chip and the tick witness. Records removed
# ELEMENT nodes under the two mounts and every childList mutation of #am-sub.
_WATCH = """() => {
  const w = {call: 0, gap: 0, ticks: 0};
  const count = (key) => (ms) => {
    for (const m of ms) {
      for (const n of m.removedNodes) if (n.nodeType === 1) w[key] += 1;
    }
  };
  const call = document.getElementById('am-call-body');
  const gap = document.getElementById('am-sugg-capability-gap');
  const sub = document.getElementById('am-sub');
  new MutationObserver(count('call')).observe(call,
    {childList: true, subtree: true});
  new MutationObserver(count('gap')).observe(gap,
    {childList: true, subtree: true});
  new MutationObserver((ms) => { w.ticks += ms.length; }).observe(sub,
    {childList: true, characterData: true, subtree: true});
  window.__u975 = w;
  window.__u975_line = call.querySelector('[data-call-line]');
  window.__u975_verdict = gap.querySelector('.capability-gap-verdict');
}"""

_HELD = """() => {
  const line = window.__u975_line;
  const verdict = window.__u975_verdict;
  return {
    w: window.__u975,
    line_kept: !!line && line.isConnected,
    verdict_kept: verdict ? verdict.isConnected : null,
    line_words: line ? line.textContent.trim() : '',
  };
}"""

# Live SR: the call's RIGHT NOW line and the GAP chip's verdict are painted.
_LIVE_READY = (
    "(() => { const c = document.querySelector("
    "'#am-call-body [data-call-line=\"right-now\"]');"
    " const g = document.querySelector("
    "'#am-sugg-capability-gap:not([hidden]) .capability-gap-verdict');"
    " return !!(c && g); })()")

# Between games on another view: the call reads its idle RIGHT NOW line.
_IDLE_READY = (
    "(() => { const c = document.querySelector("
    "'#am-call-body [data-call-line=\"right-now\"]');"
    " return !!c && document.body.dataset.view === 'build-insights'; })()")

_CASES = {
    "sr-dashboard": ("/?ui_mock=1&mode=sr#active-match", _LIVE_READY, True),
    "sr-overlay": ("/?ui_mock=1&mode=sr&overlay=1", _LIVE_READY, True),
    "idle-other-view": ("/?ui_mock=1#build-insights", _IDLE_READY, False),
}


@pytest.mark.parametrize("case", list(_CASES))
def test_call_and_chip_keep_their_nodes_across_ticks(
        mock_server, pw_browser, case):
    path, ready, has_gap = _CASES[case]
    ctx, page, errors = _open(pw_browser, mock_server, path)
    try:
        page.wait_for_function(ready, timeout=15_000)
        page.evaluate(_WATCH)
        # Two state ticks at least (they land about 2 s apart), read off
        # the witness rather than a fixed sleep.
        page.wait_for_function("window.__u975.ticks >= 2", timeout=15_000)
        held = page.evaluate(_HELD)
        assert held["w"]["call"] == 0, (case, held)
        assert held["line_kept"], (case, held)
        assert held["line_words"], (case, held)
        if has_gap:
            assert held["w"]["gap"] == 0, (case, held)
            assert held["verdict_kept"], (case, held)
        assert errors == [], errors
    finally:
        ctx.close()


def test_new_words_still_repaint(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server,
                              "/?ui_mock=1&mode=sr#active-match")
    try:
        page.wait_for_function(_LIVE_READY, timeout=15_000)
        got = page.evaluate("""async () => {
          const AM = await import('/js/panels/active_match.js');
          const r = await fetch('/data/ui_mock/active_match_sr.json',
                                {cache: 'no-store'});
          const d = await r.json();
          const coach = Object.assign({}, d.coach,
            {immediate: 'Synthetic call u975 - hold the wave'});
          AM.renderActiveMatch(coach, {
            mode: d.mode, lcuPhase: d.phase || 'InProgress',
            liveclient: d.liveclient,
            gate: {mode_key: d.mode, liveclient: d.liveclient || {},
                   lcu: {phase: d.phase || 'InProgress'}},
          });
          const now = document.querySelector(
            '#am-call-body [data-call-line="right-now"]');
          const block = document.getElementById('am-sugg-capability-gap');
          AM.renderCapabilityGapChip(block, {applies: true,
            top_gap: 'poke', verdict: 'Synthetic verdict u975'});
          const v = block.querySelector('.capability-gap-verdict');
          return {now: now ? now.textContent : '',
                  verdict: v ? v.textContent : '',
                  label: block.getAttribute('aria-label')};
        }""")
        assert "Synthetic call u975 - hold the wave" in got["now"], got
        assert got["verdict"] == "Synthetic verdict u975", got
        assert got["label"] == "Capability gap: Anti-poke", got
        assert errors == [], errors
    finally:
        ctx.close()
