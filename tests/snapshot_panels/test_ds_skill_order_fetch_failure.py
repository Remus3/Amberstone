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
renderDsSkillOrderForChampSelect driven into the card's live mount six times
(as champ-select ticks do) for a synthetic locked champion (id 222) and
/api/ds-skill-order routed to a 503, then (fresh module state) to a 400, to a
200 HTML body, and to an honest 200 answer as the control that the same
drive paints. The same read covers the 5-phase audit numbers: page overflow,
the card's own sideways overflow, computed font size, controls.
Synthetic values only: no game, match or player id.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-sugg-ds-skill-order"
_CS = {"my_champion": 222}

_GOOD = {
    "ok": True, "champion": "Jinx", "mode": "SR",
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

# Reset the module, render six times 150 ms apart (each render asks for the
# card's answer unless it is fresh, backing off or in flight), then read the
# card.
_RENDER = """async ([id, cs]) => {
  const m = await import('/js/panels/ds_skill_order.js');
  const host = document.getElementById(id);
  m._resetDsSkillOrder();
  for (let i = 0; i < 6; i++) {
    m.renderDsSkillOrderForChampSelect(cs, id);
    await new Promise((r) => setTimeout(r, 150));
  }
  m.renderDsSkillOrderForChampSelect(cs, id);
  await new Promise((r) => requestAnimationFrame(
    () => requestAnimationFrame(() => r())));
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


def test_ds_skill_order_card_backs_off_a_failed_route(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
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
        # The champion index must resolve id 222 (the card hides until then).
        page.wait_for_function(
            """async () => {
              const m = await import('/js/panels/cc_conditional_pressure.js');
              const n = m.resolveChampNames([222]);
              return !!(n && n.length && n[0]);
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
        mine = [n for (k, url), n in card["hits"].items()
                if k == kind and "champion=Jinx" in url]
        # One request for the seven renders: a failure backs off, an answer
        # is fresh.
        assert mine == [1], (kind, card["hits"])
        assert card["sideways"] <= 0, (kind, card)
        assert card["controls"] == 0, (kind, card)
    for kind in ("503", "400", "html"):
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
