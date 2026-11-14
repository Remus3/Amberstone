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
(as champ-select ticks do) for a synthetic locked champion (id 222) against
four synthetic committed enemies, and /api/ds-matchup routed to a 503, then
(fresh module state) to a 400, to a 200 HTML body, and to an honest 200
answer as the control that the same drive paints. The same read covers the
5-phase audit numbers: page overflow, the card's own sideways overflow,
computed font size, controls.
Synthetic values only: no game, match or player id.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-sugg-ds-matchup"
_CS = {
    "my_champion": 222,
    "my_position": "BOTTOM",
    "their_team": [
        {"championId": 122, "assignedPosition": "TOP"},
        {"championId": 64, "assignedPosition": "JUNGLE"},
        {"championId": 103, "assignedPosition": "MIDDLE"},
        {"championId": 51, "assignedPosition": "BOTTOM"},
    ],
}

_GOOD = {
    "ok": True, "champ_a": "Jinx", "champ_b": "Caitlyn", "mode": "SR",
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

# Reset the module, render seven times 150 ms apart (each render asks for
# every pairing unless it is fresh, backing off or in flight), then read the
# card.
_RENDER = """async ([id, cs]) => {
  const m = await import('/js/panels/ds_matchup.js');
  const host = document.getElementById(id);
  m._resetDsMatchup();
  for (let i = 0; i < 6; i++) {
    m.renderDsMatchupForChampSelect(cs, id);
    await new Promise((r) => setTimeout(r, 150));
  }
  m.renderDsMatchupForChampSelect(cs, id);
  await new Promise((r) => requestAnimationFrame(
    () => requestAnimationFrame(() => r())));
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


def test_ds_matchup_card_backs_off_a_failed_route(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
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
        page.wait_for_function(
            """async () => {
              const m = await import('/js/panels/cc_conditional_pressure.js');
              const n = m.resolveChampNames([222, 122, 64, 103, 51]);
              return !!(n && n.length === 5 && n.every((x) => !!x));
            }""", timeout=10_000)
        for kind in _ANSWERS:
            current["kind"] = kind
            hits.clear()
            got[kind] = page.evaluate(_RENDER, [_MOUNT, _CS])
            got[kind]["hits"] = dict(hits)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    for kind, card in got.items():
        mine = sorted(n for (k, url), n in card["hits"].items()
                      if k == kind and "champ_a=Jinx" in url)
        # One request per pairing for the seven renders: a failure backs
        # off, an answer is fresh.
        assert mine == [1, 1, 1, 1], (kind, card["hits"])
        assert card["sideways"] <= 0, (kind, card)
        assert card["controls"] == 0, (kind, card)
        # C-09: the roster scaffold stays in every case.
        assert card["hidden"] is False, (kind, card)
        assert card["rows"] == 4, (kind, card)
        assert card["fs"] >= 16, (kind, card)
    for kind in ("503", "400", "html"):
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
