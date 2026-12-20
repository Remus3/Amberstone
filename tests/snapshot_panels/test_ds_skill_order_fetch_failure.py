"""
tests/snapshot_panels/test_ds_skill_order_fetch_failure.py
S144-U-439 (s144 uiux): the fetch half of the champ-select DS skill-order
card (#csv-sugg-ds-skill-order), in real headless Chromium.

WHY. /api/ds-skill-order answers 400 (champion missing, unsupported mode)
and 503 (DS engine unavailable / compute failed) with an error status. The
card remembered none of those, so every champ-select render re-requested the
failing route (no back-off), and a request that never answered held the
in-flight flag for good. MEASURED red on the prior module with
web/js/panels/ds_skill_order_fetch.test.mjs (7 of 10 cases failed) and with
this test (one request per render). A failure is now remembered for
_DSSO_FAIL_TTL_MS and is not re-requested inside the back-off; the card
stays hidden (it hides on no answer) and never paints a raw error.

Drive path: /?ui_mock=1&mode=sr#champ-select, with the real
renderDsSkillOrderForChampSelect driven into the card's live mount seven times
(as champ-select ticks do) for a synthetic locked champion (id 51) and
/api/ds-skill-order routed to a 503, then (fresh module state) to a 400, to a
200 HTML body, and to an honest 200 answer as the control that the same
drive paints. The same read covers the 5-phase audit numbers: page overflow,
the card's own sideways overflow, computed font size, controls.
S144-Q-514: the drive waits for the answer it asked for and then renders
again, so a slow answer is tested and not missed. The held case keeps the
answer back 1500 ms.
Synthetic values only: no game, match or player id.
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS
from tests.snapshot_panels._champ_names import wait_for_champ_names
from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-sugg-ds-skill-order"
# RM-2193: not the ui_mock fixture's own champion (222). The page asks for
# that one itself, so its requests could not be told from this test's.
_CS = {"my_champion": 51}
# What this test's own requests carry, and the page's own do not.
_MINE = "champion=Caitlyn"

_GOOD = {
    "ok": True, "champion": "Caitlyn", "mode": "SR",
    "max_order": ["Q", "W", "E"], "max_order_str": "Q > W > E",
    "ult_levels": [6, 11, 16],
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
  const m = await import('/js/panels/ds_skill_order.js');
  const host = document.getElementById(id);
  const answered = window.__rcWatchAnswers(mine);
  m._resetDsSkillOrder();
  m.renderDsSkillOrderForChampSelect(cs, id);
  m.renderDsSkillOrderForChampSelect(cs, id);
  await answered(1);
  for (let i = 0; i < 4; i++) {
    await new Promise((r) => setTimeout(r, 20));
    m.renderDsSkillOrderForChampSelect(cs, id);
  }
  // RM-2193: read in the same step as this render; the page renders its own
  // champion into the mount whenever it likes.
  m.renderDsSkillOrderForChampSelect(cs, id);
  const max = host.querySelector('.dsso-max');
  const out = {
    hidden: host.hidden,
    text: host.hidden ? ''
      : host.textContent.replace(/\\s+/g, ' ').trim(),
    fs: max ? parseFloat(getComputedStyle(max).fontSize) : 0,
    sideways: host.scrollWidth - host.clientWidth,
    controls: host.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
  };
  m._resetDsSkillOrder();
  return out;
}"""


@pytest.mark.parametrize("hold_ms", [0, 1500], ids=["at_once", "held"])
def test_ds_skill_order_card_backs_off_a_failed_route(
        mock_server, pw_browser, hold_ms):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    # (kind, request url) -> count, so a request the page's own
    # champ-select render makes for another champion is told apart.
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
    page.route("**/api/ds-skill-order**", handle)
    got = {}
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#" + _MOUNT, state="attached",
                               timeout=10_000)
        # The champion index must resolve id 51 (the card hides until then).
        wait_for_champ_names(page, [51])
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
        mine = [n for (k, url), n in card["hits"].items()
                if k == kind and _MINE in url]
        # One request for the seven renders: a failure backs off, an answer
        # is fresh.
        assert mine == [1], (kind, card["hits"])
        assert card["sideways"] <= 0, (kind, card)
        assert card["controls"] == 0, (kind, card)
    for kind in sorted(set(got) - {"good"}):
        card = got[kind]
        # Hidden: never a raw error text, never a stale or false order.
        assert card["hidden"] is True, (kind, card)
        assert card["text"] == "", (kind, card)
    # Control: the same drive paints an honest answer.
    good = got["good"]
    assert good["hidden"] is False, good
    assert "Max: Q > W > E" in good["text"], good
    assert "Ult: 6/11/16" in good["text"], good
    assert good["fs"] >= 16, good
    assert overflow <= 0, overflow
