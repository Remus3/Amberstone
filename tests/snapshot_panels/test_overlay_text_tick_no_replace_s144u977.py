"""S144-U-977: a text-only repaint never re-runs the overlay place pass.

tests/snapshot_panels/test_overlay_text_tick_no_replace_s144u977.py

Measured in s144 uiux cycle 912 (headless Chromium, a MutationObserver over
the whole overlay page, 5 s per route, ?overlay=1&ui_mock=1&mode=tft_round):
the overlay field's body-wide childList observer (web/js/lib/overlay_layout.js,
"Survive re-renders") scheduled a full _placeAll pass on ANY childList record.
The staleness labels ("3s", "4s" ...) and the heartbeat line swap a text node
about twice a second, so the whole field was re-placed twice a second with
nothing to re-place: every widget re-stamped data-ovx-id / data-ovx-tier /
data-ovx-anchor / class with the same values (10 writes each in 5 s), and each
pass re-wrote left / top / --ovx-maxh and read layout back (_bodyZoom,
_primaryBoxes, _placedBoxes) on an overlay drawn over a running game.

The observer exists to re-attach a drag handle or hotkey hint a renderer
dropped by rebuilding a mount, and to place a mount that appears late. Both
are ELEMENT additions or removals. A record whose added and removed nodes are
all text (or comment) nodes cannot drop a handle or add a mount, and a size
change from new words is already refit by the tall-widget observers
(_watchTall: ResizeObserver + own-subtree MutationObserver), so such a record
no longer schedules a pass.

The contract pinned here:

- across a 4 s window in which the page's own text ticks run (witness: at
  least four text-only childList records), every place pass (a data-ovx-id
  write on an .ovx-widget) follows within 600 ms an element added or removed
  or a body data-ovx-game / data-mode / data-ovx-phase change - the two
  legitimate triggers (TFT round overlay and SR overlay). A boot-time mode
  change or late element landing in the window is therefore not a failure;
  a pass with neither before it is;
- positive control: rebuilding a widget's contents with innerHTML (an element
  change) still runs the pass - data-ovx-id is re-stamped and the widget keeps
  exactly the drag handles it had.
"""

from __future__ import annotations

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROUTES = {
    "tft_round": "/?overlay=1&ui_mock=1&mode=tft_round#active-match",
    "sr": "/?overlay=1&ui_mock=1&mode=sr#active-match",
}

_WATCH = """() => {
  const st = window.__u977 = {place: 0, unexplained: 0, textOnly: 0,
    triggers: 0, lastTrigger: -1e9, lastPass: -1e9};
  const isEl = (n) => n.nodeType === 1;
  new MutationObserver((recs) => {
    const now = performance.now();
    for (const r of recs) {
      if (r.type === 'attributes' && r.target === document.body) {
        st.triggers++; st.lastTrigger = now;
      } else if (r.type === 'attributes') {
        if (!(r.target.classList && r.target.classList.contains('ovx-widget')))
          continue;
        st.place++;
        // One pass stamps every widget in one task: count it once.
        if (now - st.lastPass > 50 && now - st.lastTrigger > WINDOW_MS)
          st.unexplained++;
        st.lastPass = now;
      } else if (r.type === 'childList') {
        if ([...r.addedNodes, ...r.removedNodes].some(isEl)) {
          st.triggers++; st.lastTrigger = now;
        } else {
          st.textOnly++;
        }
      }
    }
  }).observe(document.body, {subtree: true, childList: true,
    attributes: true, attributeFilter: ['data-ovx-id', 'data-ovx-game',
      'data-mode', 'data-ovx-phase']});
}""".replace("WINDOW_MS", "600")


def _open(pw_browser, mock_server, route: str):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + _ROUTES[route], wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.classList.contains('ovx-ready') && document.querySelectorAll('.ovx-widget').length > 3",
        timeout=10_000,
    )
    # Let the boot renders and their 150 ms debounced passes settle.
    page.wait_for_timeout(2500)
    return ctx, page, errors


@pytest.mark.parametrize("route", sorted(_ROUTES))
def test_text_ticks_do_not_replace_the_field(route, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, route)
    try:
        page.evaluate(_WATCH)
        page.wait_for_timeout(4000)
        seen = page.evaluate("window.__u977")
        assert seen["textOnly"] >= 4, (
            f"[{route}] the page's text ticks did not run in the window, so a zero proves nothing: {seen}"
        )
        assert seen["unexplained"] == 0, (
            f"[{route}] text-only repaints re-ran the overlay place pass"
            f" ({seen['unexplained']} passes with no element or game"
            f" change in the 600 ms before them): {seen}"
        )

        # Positive control: an element rebuild still runs the pass.
        before = page.evaluate("""() => {
          const el = document.querySelector('#am-pane-ovds.ovx-widget')
            || document.querySelector('.ovx-widget');
          el.setAttribute('data-u977-target', '1');
          return el.querySelectorAll(':scope > .ovx-handle').length;
        }""")
        page.evaluate("""() => {
          window.__u977.place = 0;
          document.querySelector('[data-u977-target]').innerHTML =
            '<div>rebuilt</div>';
        }""")
        page.wait_for_function("window.__u977.place > 0", timeout=3000)
        page.wait_for_timeout(300)
        after = page.evaluate(
            "document.querySelector('[data-u977-target]').querySelectorAll(':scope > .ovx-handle').length"
        )
        assert after == before, f"[{route}] handles after a rebuild: {after}, before: {before}"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{route}]: {errors[:3]}"
