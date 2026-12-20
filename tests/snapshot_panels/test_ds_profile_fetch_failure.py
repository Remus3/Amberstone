"""
tests/snapshot_panels/test_ds_profile_fetch_failure.py
S144-U-442 (s144 uiux): the fetch half of the DS profile card
(#csv-sugg-ds-profile), in real headless Chromium.

WHY. /api/ds-profile answers 400 (champion missing or unresolved,
unsupported mode) and 503 (DS engine unavailable / compute failed) with an
error status. fetchDsProfile remembered none of those failures, so every
render of the Active Match DS cluster re-requested the failing profile, and
a request that never answered held the in-flight flag for good. MEASURED
red on the prior module with web/js/panels/ds_profile_fetch.test.mjs and
with this test. A failure is now remembered per profile for
_DSP_FAIL_TTL_MS and is not re-requested inside the back-off; the card
stays hidden (what a pending profile paints) and never paints a raw error.

Drive path: /?ui_mock=1&mode=sr#active-match (the pane that mounts the
card), with the real renderDsProfileForChampSelect driven into the card's
live mount seven times for a synthetic locked champion (id 51), and
/api/ds-profile routed to a 503, then (fresh module state) to a 400, to a
200 HTML body, and to an honest 200 answer as the control that the same
drive paints. The same read covers the 5-phase audit numbers: page
overflow, the card's own sideways overflow, computed font size, controls.
S144-Q-514: the drive waits for the answer it asked for and then renders
again, so a slow answer is tested and not missed. The held case keeps the
answer back 1500 ms.
Synthetic values only: no game, match or player id.
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS
from tests.snapshot_panels._champ_names import wait_for_champ_names
from tests.snapshot_panels._page_rerender import rerender_every_frame
from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-sugg-ds-profile"
# RM-2193: not the ui_mock fixture's own champion (222). The page asks for
# that one itself, so its requests could not be told from this test's.
_CS = {"my_champion": 51, "their_team": []}
# What this test's own requests carry, and the page's own do not.
_MINE = "champion=Caitlyn"

_GOOD = {
    "ok": True, "champion": "Caitlyn", "mode": "SR",
    "axes": [
        {"key": "mobility", "label": "Mobility", "score": 2.1, "pct": 34,
         "tier": "LOW", "detail": "1 dash"},
        {"key": "scaling", "label": "Scaling", "score": 8.4, "pct": 88,
         "tier": "HIGH", "detail": "late spike", "trajectory": "UP"},
    ],
}

_ANSWERS = {
    "503": (503, "application/json",
            '{"ok": false, "error": "DS engine unavailable"}'),
    "400": (400, "application/json",
            '{"ok": false, "error": "unsupported mode"}'),
    "html": (200, "text/html", "<html><body>gateway</body></html>"),
    "good": (200, "application/json", json.dumps(_GOOD)),
}

# Reset the module and render seven times: twice while the request is open,
# five times once it is answered. Each render asks again unless the answer
# is fresh, backing off or in flight. Then read the card.
_RENDER = """async ([id, cs, mine]) => {
  const m = await import('/js/panels/ds_profile.js');
  const host = document.getElementById(id);
  const answered = window.__rcWatchAnswers(mine);
  m._resetDsProfile();
  m.renderDsProfileForChampSelect(cs, id);
  m.renderDsProfileForChampSelect(cs, id);
  await answered(1);
  for (let i = 0; i < 4; i++) {
    await new Promise((r) => setTimeout(r, 20));
    m.renderDsProfileForChampSelect(cs, id);
  }
  // RM-2193: read in the same step as this render; the page renders its own
  // champion into the mount whenever it likes.
  m.renderDsProfileForChampSelect(cs, id);
  const title = host.querySelector('.dsp-head-title');
  const out = {
    hidden: host.hidden,
    text: host.hidden ? ''
      : host.textContent.replace(/\\s+/g, ' ').trim(),
    html: host.innerHTML,
    fs: title ? parseFloat(getComputedStyle(title).fontSize) : 0,
    sideways: host.scrollWidth - host.clientWidth,
    controls: host.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
  };
  m._resetDsProfile();
  return out;
}"""


@pytest.mark.parametrize("hold_ms", [0, 1500], ids=["at_once", "held"])
def test_ds_profile_card_backs_off_a_failed_route(
        mock_server, pw_browser, hold_ms):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    # (kind, request url) -> count, so a request the page's own render makes
    # is told apart from the drive's.
    hits: dict[tuple[str, str], int] = {}
    current = {"kind": "503"}

    def handle(route):
        kind = current["kind"]
        k = (kind, route.request.url)
        hits[k] = hits.get(k, 0) + 1
        status, ctype, body = _ANSWERS[kind]
        if hold_ms and _MINE in route.request.url:
            page.wait_for_timeout(hold_ms)
        route.fulfill(status=status, content_type=ctype, body=body)

    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/ds-profile**", handle)
    got = {}
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => !!document.getElementById(id)", arg=_MOUNT,
            timeout=10_000)
        # The champion index must resolve the id (the card hides until the
        # operator's champion resolves, and asks for nothing until then).
        wait_for_champ_names(page, [51])
        rerender_every_frame(page)
        # A held answer needs one failure and the control, not all four.
        for kind in (("503", "good") if hold_ms else tuple(_ANSWERS)):
            current["kind"] = kind
            hits.clear()
            got[kind] = page.evaluate(_RENDER, [_MOUNT, _CS, _MINE])
            got[kind]["hits"] = dict(hits)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.unroute_all(behavior="ignoreErrors")
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    for kind, card in got.items():
        mine = sorted(n for (k, url), n in card["hits"].items()
                      if k == kind and _MINE in url)
        # One request for the seven renders: a failure backs off, an answer
        # is fresh.
        assert mine == [1], (kind, card["hits"])
        assert card["sideways"] <= 0, (kind, card)
        assert card["controls"] == 0, (kind, card)
    for kind in sorted(set(got) - {"good"}):
        card = got[kind]
        # What a pending profile paints: hidden, never a raw error text.
        assert card["hidden"] is True, (kind, card)
        low = card["text"].lower()
        for raw in ("error", "unavailable", "503", "400", "gateway"):
            assert raw not in low, (kind, raw, card["text"])
    # Control: the same drive paints an honest answer.
    good = got["good"]
    assert good["hidden"] is False, good
    assert "Mobility" in good["text"], good
    assert "width:88%" in good["html"], good
    assert good["fs"] >= 16, good
    assert overflow <= 0, overflow
