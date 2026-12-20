"""
tests/snapshot_panels/test_ds_matchup_fetch_failure.py
S144-U-440 (s144 uiux): the fetch half of the DS matchup card
(#csv-sugg-ds-matchup), in real headless Chromium.

WHY. /api/ds-matchup answers 400 (champ_a / champ_b missing, unsupported
mode) and 503 (DS engine unreachable / compute failed) with an error status.
The card fans the call out over every committed enemy and remembered none of
those failures, so every render re-requested every failing pairing (four
enemies, seven renders: 28 requests), and a request that never answered held
the in-flight flag for good. MEASURED red on the prior module with
web/js/panels/ds_matchup_fetch.test.mjs (8 of 10 cases failed) and with this
test. A failure is now remembered per pairing for _DSM_FAIL_TTL_MS and is not
re-requested inside the back-off; the card keeps its scaffold (C-09: the
roster rows stay, each with the "-" sentinel spoken "not available") and
never paints a raw error.

Drive path: /?ui_mock=1&mode=sr#champ-select, with the real
renderDsMatchupForChampSelect driven into the card's live mount seven times
(as champ-select ticks do) for a synthetic locked champion (id 51) against
four synthetic committed enemies, and /api/ds-matchup routed to a 503, then
(fresh module state) to a 400, to a 200 HTML body, and to an honest 200
answer as the control that the same drive paints. The same read covers the
5-phase audit numbers: page overflow, the card's own sideways overflow,
computed font size, controls.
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

_MOUNT = "csv-sugg-ds-matchup"
# RM-2193: not the ui_mock fixture's own champion (222). The page asks for
# that one itself, so its requests could not be told from this test's.
_CS = {
    "my_champion": 51,
    "my_position": "BOTTOM",
    "their_team": [
        {"championId": 122, "assignedPosition": "TOP"},
        {"championId": 64, "assignedPosition": "JUNGLE"},
        {"championId": 103, "assignedPosition": "MIDDLE"},
        {"championId": 222, "assignedPosition": "BOTTOM"},
    ],
}
# What this test's own requests carry, and the page's own do not.
_MINE = "champ_a=Caitlyn"

_GOOD = {
    "ok": True, "champ_a": "Caitlyn", "champ_b": "Jinx", "mode": "SR",
    "verdict": "trade", "swing_pct": 58, "favored": "A",
    "pct_a_removed": 0.35, "pct_b_removed": 0.6, "notes": [],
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
  const m = await import('/js/panels/ds_matchup.js');
  const host = document.getElementById(id);
  const answered = window.__rcWatchAnswers(mine);
  m._resetDsMatchup();
  m.renderDsMatchupForChampSelect(cs, id);
  m.renderDsMatchupForChampSelect(cs, id);
  await answered(4);
  for (let i = 0; i < 4; i++) {
    await new Promise((r) => setTimeout(r, 20));
    m.renderDsMatchupForChampSelect(cs, id);
  }
  // RM-2193: read in the same step as this render; the page renders its own
  // champion into the mount whenever it likes.
  m.renderDsMatchupForChampSelect(cs, id);
  const title = host.querySelector('.dsm-head-title');
  const out = {
    hidden: host.hidden,
    text: host.hidden ? ''
      : host.textContent.replace(/\\s+/g, ' ').trim(),
    rows: host.querySelectorAll('.dsm-grid-cell').length,
    empty: host.querySelectorAll('.dsm-grid-cell.is-empty').length,
    fs: title ? parseFloat(getComputedStyle(title).fontSize) : 0,
    sideways: host.scrollWidth - host.clientWidth,
    controls: host.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
  };
  m._resetDsMatchup();
  return out;
}"""


@pytest.mark.parametrize("hold_ms", [0, 1500], ids=["at_once", "held"])
def test_ds_matchup_card_backs_off_a_failed_route(
        mock_server, pw_browser, hold_ms):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    # (kind, request url) -> count, so each pairing is counted on its own and
    # a request the page's own champ-select render makes is told apart.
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
    page.route("**/api/ds-matchup**", handle)
    got = {}
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#" + _MOUNT, state="attached",
                               timeout=10_000)
        # The champion index must resolve every id (the card hides until
        # the operator's champion resolves; a row waits for its own).
        wait_for_champ_names(page, [51, 122, 64, 103, 222])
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
        # One request per pairing for the seven renders: a failure backs
        # off, an answer is fresh.
        assert mine == [1, 1, 1, 1], (kind, card["hits"])
        assert card["sideways"] <= 0, (kind, card)
        assert card["controls"] == 0, (kind, card)
        # C-09: the roster scaffold stays in every case.
        assert card["hidden"] is False, (kind, card)
        assert card["rows"] == 4, (kind, card)
        assert card["fs"] >= 16, (kind, card)
    for kind in sorted(set(got) - {"good"}):
        card = got[kind]
        # Every pairing reads as not available; never a raw error text.
        assert card["empty"] == 4, (kind, card)
        low = card["text"].lower()
        for raw in ("error", "unavailable", "503", "400", "gateway"):
            assert raw not in low, (kind, raw, card["text"])
    # Control: the same drive paints an honest answer on every row.
    good = got["good"]
    assert good["empty"] == 0, good
    assert "TRADE" in good["text"], good
    assert overflow <= 0, overflow
