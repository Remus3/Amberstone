"""
tests/snapshot_panels/test_ds_relscore_junk_values.py
S144-U-435 (s144 uiux): the DS relative-power card (#csv-ds-relscore)
paints only what its /api/ds-relscore payload honestly says, in real
headless Chromium.

WHY. renderDsRelscore read `ok` truthily and coerced every number with
`+v`: a null row threw a TypeError out of the render (and so out of
active_match.js _amRenderDsCluster), a null / true score_pct painted a real
"0" / "1" bar, 150 a clamped full "100" bar, a real negative score a false
"0", a null / true gold "0g" / "1g", a non-text name "[object Object]", and
a cached build_full payload read "resolving relative power..." forever.
MEASURED red on the prior module with web/js/panels/ds_relscore.test.mjs
(9 of 12 cases failed). Every value now goes through the exported reader
dsRelscoreView().

Drive path: /?ui_mock=1&mode=sr#active-match (the view that mounts the
card), with the real renderDsRelscore driven into its live mount for a
synthetic locked champion (id 51) and /api/ds-relscore routed to a
junk-laden route-shaped payload, then to a build_full terminal payload. The
same read covers the 5-phase audit numbers: page overflow, the card's own
sideways overflow, computed font sizes and tints, controls. Synthetic
values only: no game, match or player id.
"""
import json
from urllib.parse import parse_qs, urlparse

from tests.snapshot_panels._champ_names import wait_for_champ_names
from tests.snapshot_panels._page_rerender import rerender_every_frame
from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-ds-relscore"

_JUNK = {
    "ok": True, "champion": "Caitlyn",
    "target": {"armor": 80, "mr": 52, "level": 11, "mode": "SR"},
    "rows": [
        {"item_id": "3072", "name": "Bloodthirster", "delta_dps": 210.4,
         "score_pct": 100.0, "gold": 3450},
        None,
        {"item_id": "3036", "name": {"x": 1}, "delta_dps": 168.3,
         "score_pct": 80.0, "gold": None},
        {"item_id": "6672", "name": "Kraken Slayer", "delta_dps": 147.3,
         "score_pct": None, "gold": 3100},
        {"item_id": "3094", "name": "Rapid Firecannon", "delta_dps": 105.2,
         "score_pct": 150, "gold": True},
        {"item_id": "3068", "name": "Sunfire Aegis", "delta_dps": -26.1,
         "score_pct": -12.4, "gold": 2700},
    ],
    "count": 6,
}

_FULL = {"ok": False, "reason": "build_full", "champion": "Caitlyn",
         "rows": [], "count": 0}


def _route(seen: list):
    def handle(route):
        q = parse_qs(urlparse(route.request.url).query)
        seen.append(q.get("champion", [""])[0])
        body = _FULL if q.get("items") else _JUNK
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))
    return handle


# Render the real panel into its live mount until the routed payload paints
# (rows, or the wanted empty line), then read it. RM-2193: the page renders
# its own champion into this mount whenever it likes, so every look paints
# first and the read follows in the same step, with no await between.
_RENDER = """async ([id, cs, want]) => {
  const m = await import('/js/panels/ds_relscore.js');
  const host = document.getElementById(id);
  m._resetDsRelscore();
  await new Promise((r) => {
    const t0 = Date.now();
    const done = () => want ? host.textContent.includes(want)
      : !!host.querySelector('.dsr-row');
    // The last of these renders is off the cached payload: it must not throw.
    const tick = () => {
      m.renderDsRelscore(host, cs);
      if (done() || Date.now() - t0 > 8000) r();
      else setTimeout(tick, 50);
    };
    tick();
  });
  const fs = (n) => parseFloat(getComputedStyle(n).fontSize);
  const col = (n) => getComputedStyle(n).color;
  const vis = (n) => n.textContent.replace(/\\s+/g, ' ').trim();
  return {
    hidden: host.hidden,
    empty: [...host.querySelectorAll('.dsr-empty')].map(vis),
    rows: [...host.querySelectorAll('.dsr-row')].map((r) => ({
      item: vis(r.querySelector('.dsr-item')),
      pct: vis(r.querySelector('.dsr-pct')),
      pctCls: r.querySelector('.dsr-pct').className,
      pctCol: col(r.querySelector('.dsr-pct')),
      gold: vis(r.querySelector('.dsr-gold')),
      goldCls: r.querySelector('.dsr-gold').className,
      bar: r.querySelector('.dsr-bar').className,
      barBg: getComputedStyle(r.querySelector('.dsr-bar')).backgroundColor,
      fill: r.querySelector('.dsr-bar-fill')
        ? r.querySelector('.dsr-bar-fill').style.width : null,
      sr: [...r.querySelectorAll('.dsr-sr')].map(vis),
      srW: [...r.querySelectorAll('.dsr-sr')]
        .map((s) => s.getBoundingClientRect().width),
      h: r.getBoundingClientRect().height,
      fsItem: fs(r.querySelector('.dsr-item')),
      fsPct: fs(r.querySelector('.dsr-pct')),
      fsGold: fs(r.querySelector('.dsr-gold')),
    })),
    text: host.textContent,
    sideways: host.scrollWidth - host.clientWidth,
    controls: host.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
    fsEmpty: [...host.querySelectorAll('.dsr-empty')].map(fs),
  };
}"""

_DIM = "rgba(255, 255, 255, 0.55)"
_CS = {"my_champion": 51, "queue_id": 420}
_SIX = ["3072", "3036", "6672", "3094", "3068", "3046"]


def test_ds_relscore_card_paints_only_the_honest_values(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    seen: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/ds-relscore*", _route(seen))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        # The champion index must resolve id 51 (the card hides until then).
        wait_for_champ_names(page, [51])
        rerender_every_frame(page)
        got = page.evaluate(_RENDER, [_MOUNT, _CS, ""])
        full = page.evaluate(
            _RENDER, [_MOUNT, dict(_CS, my_owned_items=_SIX), "build full"])
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert seen, seen
    assert got["hidden"] is False, got
    for junk in ("object", "NaN", "Infinity", "undefined", "1g", "0g",
                 "resolving"):
        assert junk not in got["text"], (junk, got["text"])

    rows = {r["item"]: r for r in got["rows"]}
    # The null row is skipped; the object name falls back to its item id.
    assert list(rows) == ["Bloodthirster", "3036", "Kraken Slayer",
                          "Rapid Firecannon", "Sunfire Aegis"], got["rows"]
    # Honest row: unchanged.
    ie = rows["Bloodthirster"]
    assert (ie["pct"], ie["gold"], ie["fill"]) == ("100", "3.5kg", "100%"), ie
    assert "is-empty" not in ie["pctCls"] + ie["goldCls"] + ie["bar"], ie
    assert ie["pctCol"] != _DIM, ie
    # Null gold: the dimmed sentinel, spoken "not available".
    g = rows["3036"]
    assert (g["pct"], g["fill"]) == ("80", "80%"), g
    assert g["gold"].startswith("-") and "is-empty" in g["goldCls"], g
    assert "gold not available" in g["sr"], g
    # Null / out-of-range score: no fill, a dimmed sentinel, never 0 / 100.
    for name in ("Kraken Slayer", "Rapid Firecannon"):
        r = rows[name]
        assert r["fill"] is None and "is-empty" in r["bar"], r
        assert r["pct"].startswith("-") and "is-empty" in r["pctCls"], r
        assert r["pctCol"] == _DIM, r
        assert r["barBg"] == "rgba(255, 255, 255, 0.05)", r
        assert "relative power not available" in r["sr"], r
    assert rows["Kraken Slayer"]["gold"] == "3.1kg", rows
    assert "gold not available" in rows["Rapid Firecannon"]["sr"], rows
    # A real negative score: its value, an empty fill, not a sentinel.
    s = rows["Sunfire Aegis"]
    assert (s["pct"], s["fill"], s["gold"]) == ("-12", "0%", "2.7kg"), s
    assert "is-empty" not in s["pctCls"], s

    # A cached terminal build_full reads its state, never "resolving".
    assert full["hidden"] is False, full
    assert full["empty"] == ["build full - no open slot to rank"], full
    assert full["rows"] == [], full

    # 5-phase audit numbers on the painted card.
    assert got["sideways"] <= 0, got
    assert full["sideways"] <= 0, full
    assert got["controls"] == 0, got
    # A sentinel keeps the row footprint (row 1 drops its top border by
    # design, .dsr-row:first-of-type, so it is compared apart).
    heights = {round(r["h"]) for r in got["rows"][1:]}
    assert len(heights) == 1, heights
    assert round(got["rows"][0]["h"]) == min(heights) - 1, got["rows"][0]
    for r in got["rows"]:
        assert r["fsItem"] >= 16 and r["fsPct"] >= 16, r
        assert r["fsGold"] >= 16, r
        assert all(w <= 1 for w in r["srW"]), r
    assert all(f >= 16 for f in full["fsEmpty"]), full
    assert overflow <= 0, overflow
