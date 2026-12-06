"""
tests/snapshot_panels/test_ds_knobs_fetch_failure.py
S144-U-437 (s144 uiux): the two fight-model cards - the dashboard Fight
model card (#csv-ds-knobs, web/js/panels/ds_knobs.js renderDsKnobs) and the
overlay's own fight-model pane (#am-pane-ovds,
web/js/panels/overlay_ds_controls.js) - say what happened when
/api/ds-knobs fails or answers a terminal state, instead of "resolving fight
model..." for good.

THE DEFECT (measured headless on the prior modules, red): the shared
fetchDsKnobs cached only a 2xx JSON answer and fired onLand only then, so
a 503 (DS engine unavailable / compute failed), a 400 (champion missing,
unsupported mode) or a 200 non-JSON body left both cards on "resolving
fight model..." for good, and every render re-requested the failing route.
A landed {ok:false, reason:"build_complete"} painted "resolving fight
model..." on the dashboard card for its whole 5-minute cache life and "no
items rank under this fight model" on the overlay pane.

THE FIX: a failure is remembered per cache key for 30 s and repaints the
card ("fight model not available"), a request with no answer in 15 s is
aborted, and the shared KNOB_EMPTY_LINES paints each terminal reason by
name ("build complete - no open slot to rank").

The 5-phase audit rides on the same render (1920x1080): STRUCTURE (one
empty line, no row, no list role, no sideways overflow), TYPOGRAPHY
(computed font size at least 16 px, the same tint as the card's own
resolving line), HIT-TARGETS (no control added), HIERARCHY (a failed route
no longer claims to be loading).
"""
import pytest

from tests.snapshot_panels._champ_names import wait_for_champ_names
from tests.snapshot_panels.conftest import _WS_STUB

_NA = "fight model not available"
_BUILD = "build complete - no open slot to rank"

_ANSWERS = {
    "503": (503, "application/json",
            '{"ok": false, "error": "DS engine compute failed"}', _NA),
    "400": (400, "application/json",
            '{"ok": false, "error": "unsupported mode"}', _NA),
    "200 html": (200, "text/html", "<html>oops</html>", _NA),
    "build_complete": (200, "application/json",
                       '{"ok": false, "reason": "build_complete",'
                       ' "rows": [], "count": 0}', _BUILD),
}


def _open(mock_server, pw_browser, url, answer, calls):
    status, ctype, body, _want = answer
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _handle(route):
        calls.append(route.request.url)
        route.fulfill(status=status, content_type=ctype, body=body)
    page.route("**/api/ds-knobs*", _handle)
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


def _overlay(mock_server, pw_browser, answer, calls):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr&overlay=1", answer, calls)
    page.wait_for_function(
        "() => document.body.dataset.shell === 'overlay'", timeout=10_000)
    return ctx, page, errors


# Same synthetic locked champion (222 = Jinx) and mount as
# test_ds_knob_rows_honest_and_spoken.py, minus its module reset: the
# context is fresh, so there is nothing stale to clear, and a reset here
# wiped the failure the page's own fixture-build mount had just recorded,
# so the page's next tick asked that key again (CI runs 47227470619 /
# 47295330423 / 47497669412, "items=...: 2"; reproduced locally by holding
# the page 6 s after the re-renders). That second ask was the reset's, not
# the product's.
_MOUNT = """async () => {
  const k = await import('/js/panels/ds_knobs.js');
  k.renderDsKnobs(document.getElementById('csv-ds-knobs'),
                  { my_champion: 222, queue_id: 420 });
}"""

_RERENDER = """async () => {
  const k = await import('/js/panels/ds_knobs.js');
  for (let i = 0; i < 5; i++) {
    k.renderDsKnobs(document.getElementById('csv-ds-knobs'),
                    { my_champion: 222, queue_id: 420 });
  }
}"""


def _dashboard(mock_server, pw_browser, answer, calls):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr#active-match", answer,
                              calls)
    wait_for_champ_names(page, [222])
    page.evaluate(_MOUNT)
    return ctx, page, errors


_CARDS = {
    "overlay": (_overlay, "#ovds-rows", "ovds"),
    "dashboard": (_dashboard, "#dsk-rows", "dsk"),
}

_READ = """([rowsSel, pre]) => {
  const box = document.querySelector(rowsSel);
  if (!box) return null;
  const e = box.querySelector('.' + pre + '-empty');
  const cs = e ? getComputedStyle(e) : null;
  const card = box.parentElement;
  return {
    lines: [...box.querySelectorAll('.' + pre + '-empty')]
      .map((x) => x.textContent.trim()),
    rows: box.querySelectorAll('.' + pre + '-row').length,
    role: box.getAttribute('role'),
    label: box.getAttribute('aria-label'),
    visible: !!(e && e.checkVisibility()),
    size: cs ? parseFloat(cs.fontSize) : 0,
    color: cs ? cs.color : null,
    boxOver: box.scrollWidth - box.clientWidth,
    cardOver: card ? card.scrollWidth - card.clientWidth : 0,
    pageOver: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    controls: box.querySelectorAll('button, a, input, [tabindex]').length,
  };
}"""

# The card's own resolving line, painted from the same class, so its tint
# is the reference the failure line must keep.
_RESOLVING_TINT = """([rowsSel, pre]) => {
  const box = document.querySelector(rowsSel);
  const probe = document.createElement('div');
  probe.className = pre + '-empty';
  probe.textContent = 'resolving fight model...';
  box.appendChild(probe);
  const c = getComputedStyle(probe).color;
  probe.remove();
  return c;
}"""


@pytest.mark.parametrize("kind", sorted(_ANSWERS))
@pytest.mark.parametrize("card", sorted(_CARDS))
def test_a_failed_or_terminal_answer_paints_its_line_not_resolving(
        mock_server, pw_browser, card, kind):
    opener, rows_sel, pre = _CARDS[card]
    answer = _ANSWERS[kind]
    want = answer[3]
    calls: list[str] = []
    ctx, page, errors = opener(mock_server, pw_browser, answer, calls)
    try:
        page.wait_for_function(
            "([s, w]) => { const e = document.querySelector(s);"
            " return !!(e && e.textContent.trim() === w); }",
            arg=[f"{rows_sel} .{pre}-empty", want], timeout=10_000)
        if card == "dashboard":
            page.evaluate(_RERENDER)
            # Hold through the page's own next repaint, as the overlay
            # branch does, so a refetch on a tick is seen here too: with the
            # old reset the second ask landed inside 6 s locally, not 2.5 s.
            page.wait_for_timeout(6000)
        else:
            # The overlay pane repaints on its own state ticks.
            page.wait_for_timeout(2500)
        got = page.evaluate(_READ, [rows_sel, pre])
        tint = page.evaluate(_RESOLVING_TINT, [rows_sel, pre])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got is not None
    # STRUCTURE / HIERARCHY: one honest line, no rows, not a list.
    assert got["lines"] == [want], got
    assert got["rows"] == 0, got
    assert got["role"] is None and got["label"] is None, got
    assert got["visible"], got
    assert got["boxOver"] <= 0 and got["cardOver"] <= 0, got
    assert got["pageOver"] <= 0, got
    # TYPOGRAPHY: body floor, same tint as the resolving line it replaces.
    assert got["size"] >= 16.0, got
    assert got["color"] == tint, (got["color"], tint)
    # HIT-TARGETS: the line adds no control.
    assert got["controls"] == 0, got
    # The failing route is asked once per cache key, not on every render /
    # tick (a 200 terminal answer is cached for the 5-minute TTL, a failure
    # backs off for 30 s). The active-match page also mounts the card from
    # its own fixture build (an items= key), so count per query.
    per_key: dict[str, int] = {}
    for url in calls:
        q = url.split("?", 1)[1]
        per_key[q] = per_key.get(q, 0) + 1
    assert per_key and set(per_key.values()) == {1}, calls
