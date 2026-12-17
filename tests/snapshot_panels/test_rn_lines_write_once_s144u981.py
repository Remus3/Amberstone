"""S144-U-981: the Right Now supporting lines are written only when their words change.

tests/snapshot_panels/test_rn_lines_write_once_s144u981.py

web/js/panels/right_now.js renderRightNow runs on every state tick (main.js
onState, the 2 s /api/state poll and the SSE stream). On every tick it set
the textContent of #rn-immediate, #rn-risk (Watch), #rn-fight-rule (Fight),
#rn-reset (Base / Target) and the Base / Target label span, with the same
words. A textContent write swaps the text node even for the same words, so
each line took a childList mutation every tick: a text selection in the
line was dropped and an accessibility read of the old node resolved
nothing. In Arena #rn-reset was written TWICE per tick (the reset item's
"-" first, then the target words), so the Target line flipped to "-" and
back inside every render. Same write-once family as S144-U-975 / S144-U-976
/ S144-U-978 / S144-U-979 / S144-U-980.

#rn-action is out of scope on purpose: main.js's voice coach observes its
text mutations, and its 60 s dedup re-reads a standing call off the
per-tick write; changing that is a voice behaviour decision, not a repaint
fix.

The contract pinned here, over a 7 s window per route (at least one
/api/state tick read in it, else the test fails as unmeasured) with a state
that does not move:

- no text node is swapped inside the five watched nodes at all;
- their words are the same at the end as at the start (the write-once gate
  changes no rendered output);
- positive control: moved Watch / Fight words repaint exactly those two
  lines once each, and an Arena target change repaints #rn-reset once with
  the new words, never through "-".
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURES = Path(__file__).parent / "fixtures"

_ROUTES = {
    "aram": "/?ui_mock=1&mode=aram#active-match",
    "arena": "/?ui_mock=1&mode=arena#active-match",
    "sr": "/?ui_mock=1&mode=sr#active-match",
}

_IDS = ("rn-immediate", "rn-risk", "rn-fight-rule", "rn-reset")

_WATCH = """() => {
  const st = window.__u981 = {swaps: 0, ids: {}, samples: []};
  const ids = ['rn-immediate', 'rn-risk', 'rn-fight-rule', 'rn-reset'];
  const nodes = ids.map((i) => document.getElementById(i));
  nodes.push(document.getElementById('rn-reset').parentElement.firstElementChild);
  const obs = new MutationObserver((recs) => {
    for (const r of recs) {
      if (r.type !== 'childList' && r.type !== 'characterData') continue;
      const t = r.target instanceof Element ? r.target : r.target.parentElement;
      const key = t.id || ('label:' + t.textContent);
      const rm = [...r.removedNodes].map((n) => n.textContent).join('');
      const ad = [...r.addedNodes].map((n) => n.textContent).join('');
      st.swaps++;
      (st.ids[key] = st.ids[key] || []).push(ad);
      if (st.samples.length < 8) st.samples.push(key + ' ' + JSON.stringify(rm) + '->' + JSON.stringify(ad));
    }
  });
  for (const n of nodes) obs.observe(n, {subtree: true, childList: true, characterData: true});
}"""

# Tick witness: count the /api/state answers the page reads, so a still
# window that saw no state tick at all fails instead of passing empty.
_POLLS = """(() => {
  const f = window.fetch;
  window.__u981_polls = 0;
  window.fetch = function (u, ...rest) {
    const s = typeof u === 'string' ? u : (u && u.url) || '';
    if (s.split('?')[0].endsWith('/api/state')) window.__u981_polls++;
    return f.call(this, u, ...rest);
  };
})();"""

_LINES = """() => {
  const g = (i) => document.getElementById(i).textContent;
  return {imm: g('rn-immediate'), risk: g('rn-risk'), fight: g('rn-fight-rule'),
          reset: g('rn-reset'),
          label: document.getElementById('rn-reset').parentElement.firstElementChild.textContent};
}"""


def _state(mode: str) -> dict:
    return json.loads((_FIXTURES / f"{mode}.json").read_text(encoding="utf-8"))


def _open(pw_browser, mock_server, route: str, data: dict):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_POLLS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + _ROUTES[route], wait_until="domcontentloaded", timeout=15_000)
    want = json.dumps(data["coach"]["risk"])
    page.wait_for_function(f"(document.getElementById('rn-risk') || {{}}).textContent === {want}", timeout=10_000)
    page.wait_for_timeout(1000)
    return ctx, page, errors


@pytest.mark.parametrize("route", sorted(_ROUTES))
def test_rn_lines_write_only_changes(route, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, route, _state(route))
    try:
        start = page.evaluate(_LINES)
        page.evaluate(_WATCH)
        polls0 = page.evaluate("window.__u981_polls")
        page.wait_for_timeout(7000)
        polls = page.evaluate("window.__u981_polls") - polls0
        seen = page.evaluate("window.__u981")
        end = page.evaluate(_LINES)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{route}]: {errors[:3]}"
    assert polls >= 1, f"[{route}] no /api/state tick in the window, so nothing was measured"
    assert start["risk"] not in ("", "-"), f"[{route}] the Watch line did not render: {start}"
    assert start == end, f"[{route}] the Right Now lines moved on a still state: {start} -> {end}"
    assert seen["swaps"] == 0, f"[{route}] {seen['swaps']} text swaps on a still state: {seen['samples']}"


def test_rn_lines_still_follow_a_moving_feed(mock_server, pw_browser):
    """Positive control: moved Watch / Fight words repaint those two lines once."""
    data = _state("sr")
    ctx, page, errors = _open(pw_browser, mock_server, "sr", data)
    try:
        page.evaluate(_WATCH)
        moved = copy.deepcopy(data)
        moved["coach"]["risk"] = "Enemy jungler shown top. Ward the river."
        moved["coach"]["fight_rule"] = "Fight only with your ultimate up."
        mock_server._store["data"] = moved
        page.wait_for_function(
            "(document.getElementById('rn-fight-rule') || {}).textContent === 'Fight only with your ultimate up.'",
            timeout=10_000,
        )
        page.wait_for_timeout(4500)
        seen = page.evaluate("window.__u981")
        out = page.evaluate(_LINES)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert out["risk"] == "Enemy jungler shown top. Ward the river.", out
    assert out["label"] == "Base", out
    assert seen["ids"] == {
        "rn-risk": ["Enemy jungler shown top. Ward the river."],
        "rn-fight-rule": ["Fight only with your ultimate up."],
    }, seen


def test_arena_target_repaints_once_never_through_a_dash(mock_server, pw_browser):
    """Arena: a target change writes #rn-reset once, with the new words only."""
    data = _state("arena")
    ctx, page, errors = _open(pw_browser, mock_server, "arena", data)
    try:
        before = page.evaluate(_LINES)
        page.evaluate(_WATCH)
        moved = copy.deepcopy(data)
        moved["coach"]["target_priority"] = "Focus Thresh - he starts every fight."
        mock_server._store["data"] = moved
        page.wait_for_function(
            "(document.getElementById('rn-reset') || {}).textContent === 'Focus Thresh - he starts every fight.'",
            timeout=10_000,
        )
        page.wait_for_timeout(4500)
        seen = page.evaluate("window.__u981")
        out = page.evaluate(_LINES)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert before["reset"] == data["coach"]["target_priority"], before
    assert before["label"] == out["label"] == "Target", (before, out)
    assert seen["ids"] == {"rn-reset": ["Focus Thresh - he starts every fight."]}, seen
