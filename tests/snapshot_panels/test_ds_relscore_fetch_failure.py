"""
tests/snapshot_panels/test_ds_relscore_fetch_failure.py
S144-U-436 (s144 uiux): the fetch half of the DS relative-power card
(#csv-ds-relscore), in real headless Chromium.

WHY. /api/ds-relscore answers 400 (unknown champion or item, bad mode) and
503 (DS engine unavailable / compute failed) with an error status. The card
cached only a 2xx JSON answer, so on any of those it read "resolving
relative power..." for good, and every render re-requested the failing
route (no back-off). MEASURED red on the prior module with
web/js/panels/ds_relscore_fetch.test.mjs (6 of 7 cases failed). A failure
is now remembered for _DSR_FAIL_TTL_MS, repaints the card "relative power
not available", and is not re-requested inside the back-off.

Drive path: /?ui_mock=1&mode=sr#active-match (the view that mounts the
card), with the real renderDsRelscore driven into its live mount for a
synthetic locked champion (id 51) and /api/ds-relscore routed to a 503,
then (fresh module state) to a 400 and to a 200 HTML body. The same read
covers the 5-phase audit numbers for the failure line: page overflow, the
card's own sideways overflow, computed font size and tint, controls.
Synthetic values only: no game, match or player id.
"""
from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-ds-relscore"
_CS = {"my_champion": 51, "queue_id": 420}
_NA = "relative power not available"

_ANSWERS = {
    "503": (503, "application/json",
            '{"ok": false, "error": "DS engine compute failed"}'),
    "400": (400, "application/json",
            '{"ok": false, "error": "unknown champion"}'),
    "html": (200, "text/html", "<html><body>gateway</body></html>"),
}

# Render the real panel, wait for the failure line, then render 5 more
# times (as the active-match tick does) and read the card.
_RENDER = """async ([id, cs, want]) => {
  const m = await import('/js/panels/ds_relscore.js');
  const host = document.getElementById(id);
  m._resetDsRelscore();
  m.renderDsRelscore(host, cs);
  const first = host.textContent.replace(/\\s+/g, ' ').trim();
  await new Promise((r) => {
    const t0 = Date.now();
    const tick = () => (host.textContent.includes(want)
      || Date.now() - t0 > 8000) ? r() : setTimeout(tick, 50);
    tick();
  });
  for (let i = 0; i < 5; i++) {
    m.renderDsRelscore(host, cs);
    await new Promise((r) => setTimeout(r, 20));
  }
  await new Promise((r) => requestAnimationFrame(
    () => requestAnimationFrame(() => r())));
  const empty = [...host.querySelectorAll('.dsr-empty')];
  const cs2 = empty.length ? getComputedStyle(empty[0]) : null;
  const out = {
    first,
    hidden: host.hidden,
    empty: empty.map((n) => n.textContent.replace(/\\s+/g, ' ').trim()),
    rows: host.querySelectorAll('.dsr-row').length,
    head: host.querySelector('.dsr-head-sub')
      ? host.querySelector('.dsr-head-sub').textContent : null,
    fs: cs2 ? parseFloat(cs2.fontSize) : 0,
    color: cs2 ? cs2.color : null,
    sideways: host.scrollWidth - host.clientWidth,
    controls: host.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
  };
  m._resetDsRelscore();
  return out;
}"""


def test_ds_relscore_card_reads_not_available_on_a_failed_route(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    # (kind, request url) -> count, so the page's own active-match tick
    # (which may ask for the card before this test drives it) is told apart.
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
    page.route("**/api/ds-relscore*", handle)
    got = {}
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        # The champion index must resolve id 51 (the card hides until then).
        page.wait_for_function(
            """async () => {
              const m = await import('/js/panels/cc_conditional_pressure.js');
              const n = m.resolveChampNames([51]);
              return !!(n && n.length && n[0]);
            }""", timeout=10_000)
        for kind in _ANSWERS:
            current["kind"] = kind
            hits.clear()
            got[kind] = page.evaluate(_RENDER, [_MOUNT, _CS, _NA])
            got[kind]["hits"] = dict(hits)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    for kind, card in got.items():
        # In flight it reads resolving; once failed, not available - never
        # "resolving" for good, never rows, never a raw error text.
        assert "resolving relative power" in card["first"], (kind, card)
        assert card["hidden"] is False, (kind, card)
        assert card["empty"] == [_NA], (kind, card)
        assert card["rows"] == 0, (kind, card)
        assert card["head"] and "Caitlyn" in card["head"], (kind, card)
        # One request per failure: the five later renders back off.
        mine = [n for (k, url), n in card["hits"].items()
                if k == kind and "champion=Caitlyn" in url
                and "items=" not in url]
        assert mine == [1], (kind, card["hits"])
        assert all(n == 1 for n in card["hits"].values()), (kind, card)
        # 5-phase audit numbers on the failure line.
        assert card["fs"] >= 16, (kind, card)
        assert card["sideways"] <= 0, (kind, card)
        assert card["controls"] == 0, (kind, card)
    # The failure line uses the same muted tint as the resolving line.
    assert len({c["color"] for c in got.values()}) == 1, got
    assert overflow <= 0, overflow
