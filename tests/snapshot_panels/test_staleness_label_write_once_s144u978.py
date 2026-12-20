"""S144-U-978: the staleness labels and their panel class are written only when they change.

tests/snapshot_panels/test_staleness_label_write_once_s144u978.py

Measured in s144 uiux cycle 912 (headless Chromium, a MutationObserver over
the whole page, 5 s per route): web/js/main.js applyStaleness runs every
500 ms and, for #right-now and #item-build,

- set span.staleness textContent on every tick, so the label swapped its text
  node twice a second although its words ("3s", "4s" ...) change at most once
  a second - every other swap carried the same words (and an untouched panel
  re-wrote "-" twice a second for the page life);
- set span.staleness className on every tick, same value;
- ran rootElm.classList.remove("stale", "severe") and then add() of the class
  it had just removed, so a stale panel's class attribute flipped away and
  back twice a second (10 class records in 5 s on #item-build).

Each of those writes is a DOM mutation record for every observer on the page
(the overlay field's own observers among them, S144-U-977) and a style
invalidation, for a label whose words did not change. Same write-once family
as S144-U-975 / S144-U-976.

The contract pinned here, over a 3 s window per route:

- every text swap on a span.staleness carries new words (removed text node's
  data != added text node's data); no same-words swap;
- no observer batch leaves a span.staleness or a #right-now / #item-build
  class attribute where it found it (a same-value set, or a remove-then-add
  round trip);
- positive control (the witness that the label still ticks): a touched panel's
  label changes its words at least twice in the window, and a panel aged past
  its stale threshold reads "stale" on both the label and the panel root.
"""

from __future__ import annotations

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROUTES = {
    "sr_active_match": "/?ui_mock=1&mode=sr#active-match",
    "tft_round": "/?ui_mock=1&mode=tft_round#active-match",
}

_WATCH = """() => {
  const st = window.__u978 = {textSwaps: 0, sameText: 0, sameAttr: 0,
    samples: []};
  const watched = (n) => n && n.nodeType === 1 && (
    n.matches('span.staleness') || n.id === 'right-now' || n.id === 'item-build');
  new MutationObserver((recs) => {
    const first = new Map();
    for (const r of recs) {
      if (r.type === 'childList') {
        if (!(r.target.matches && r.target.matches('span.staleness'))) continue;
        const rm = [...r.removedNodes].map((n) => n.data ?? n.textContent).join('');
        const ad = [...r.addedNodes].map((n) => n.data ?? n.textContent).join('');
        st.textSwaps++;
        if (rm === ad) {
          st.sameText++;
          if (st.samples.length < 6) st.samples.push('text ' + JSON.stringify(ad));
        }
      } else if (r.type === 'attributes' && watched(r.target)) {
        if (!first.has(r.target)) first.set(r.target, r.oldValue);
      }
    }
    for (const [el, old] of first) {
      const now = el.getAttribute('class');
      if (old === now) {
        st.sameAttr++;
        if (st.samples.length < 6)
          st.samples.push('class ' + (el.id || el.dataset.for) + ' ' + JSON.stringify(now));
      }
    }
  }).observe(document.body, {subtree: true, childList: true,
    attributes: true, attributeOldValue: true, attributeFilter: ['class']});
}"""


def _open(pw_browser, mock_server, route: str):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + _ROUTES[route], wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.querySelectorAll('span.staleness').length >= 2",
        timeout=10_000,
    )
    page.wait_for_timeout(1500)
    return ctx, page, errors


def _labels(page) -> dict:
    return page.evaluate(
        """() => Object.fromEntries([...document.querySelectorAll('span.staleness')]
          .map((s) => [s.dataset.for, {text: s.textContent, cls: s.className}]))"""
    )


@pytest.mark.parametrize("route", sorted(_ROUTES))
def test_staleness_labels_write_only_changes(route, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, route)
    try:
        page.evaluate(_WATCH)
        start = _labels(page)
        page.wait_for_timeout(3000)
        seen = page.evaluate("window.__u978")
        end = _labels(page)
        assert seen["sameText"] == 0, (
            f"[{route}] {seen['sameText']} of {seen['textSwaps']} staleness label"
            f" text swaps carried the same words: {seen['samples']}"
        )
        assert seen["sameAttr"] == 0, (
            f"[{route}] {seen['sameAttr']} class writes left a staleness label or"
            f" its panel where they found it: {seen['samples']}"
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{route}]: {errors[:3]}"
    assert start and end, f"[{route}] no staleness labels found"


def test_staleness_label_still_ticks_and_marks_stale(mock_server, pw_browser):
    """Positive control: a touched label changes words and turns stale."""
    ctx, page, errors = _open(pw_browser, mock_server, "sr_active_match")
    try:
        page.evaluate(_WATCH)
        # Age the Right Now panel past its 4 s stale threshold and hold it
        # there: the ui_mock renders re-touch the panel on their own cadence,
        # so the touch time is pinned (a setter that ignores writes) rather
        # than set once, then the 500 ms sweep runs.
        page.evaluate(
            """async () => {
              const m = await import('/js/lib/state.js');
              const t = Date.now() / 1000 - 5;
              Object.defineProperty(m.state.lastTouch, 'right_now', {
                configurable: true, get: () => t, set: () => {}});
            }"""
        )
        page.wait_for_timeout(3000)
        seen = page.evaluate("window.__u978")
        rn = page.evaluate(
            """() => ({
              text: document.querySelector('.staleness[data-for="right-now"]').textContent,
              cls: document.querySelector('.staleness[data-for="right-now"]').className,
              root: document.getElementById('right-now').className})"""
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert seen["textSwaps"] >= 2, f"the staleness label did not tick in 3 s: {seen}"
    assert seen["sameText"] == 0, f"same-words swaps: {seen}"
    assert seen["sameAttr"] == 0, f"same-value class writes: {seen}"
    assert rn["text"].endswith("s") and rn["text"] != "-", rn
    assert "stale" in rn["cls"].split() or "severe" in rn["cls"].split(), rn
    assert "stale" in rn["root"].split() or "severe" in rn["root"].split(), rn
