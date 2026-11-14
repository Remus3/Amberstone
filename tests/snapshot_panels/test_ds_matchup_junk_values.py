"""
tests/snapshot_panels/test_ds_matchup_junk_values.py
S144-U-434 (s144 uiux): the DS matchup card paints only what its
/api/ds-matchup payloads honestly say, in real headless Chromium.

WHY. renderDsMatchup read `ok` truthily and coerced every number with `+v`:
ok "false" painted a landed row, a null / true swing_pct painted a real
"0%" / "1%" swing, 150 a clamped "100%", a null / "x" removed fraction a
real "0% removed" and 1.7 a clamped "100% removed", an unknown verdict a
real "EVEN", a truthy non-true combo flag ("false") "lands full combo", a
non-text note or champion "[object Object]". MEASURED red on the prior
module with web/js/panels/ds_matchup.test.mjs. Every value now goes
through the exported reader dsMatchupView().

Drive path: /?ui_mock=1&mode=sr#active-match (the pane that mounts the
card; its synthetic roster is Jinx vs Kaisa / Teemo / Elise / Ekko /
Blitzcrank), with every /api/ds-matchup pairing routed to a junk-laden
payload. The same read covers the 5-phase audit numbers: page overflow,
the card's own sideways overflow, computed font sizes and tints, controls.
Synthetic values only: no game, match or player id.
"""
import json
from urllib.parse import parse_qs, urlparse

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-sugg-ds-matchup"

# Route-shaped, junk mixed in, keyed by champ_b.
_PAIRS = {
    # Lane: an object champ_a, no swing, an out-of-range and a string
    # removed fraction, a "false" flag, junk notes.
    "Kaisa": {"ok": True, "champ_a": {"x": 1}, "champ_b": "Kaisa",
              "verdict": "trade", "swing_pct": None,
              "pct_a_removed": 1.7, "pct_b_removed": "0.55",
              "a_can_full_combo": "false", "b_can_full_combo": True,
              "notes": [{"x": 1}, None, "  ", "casts gated"]},
    # ok "false" is not a landed pairing.
    "Teemo": {"ok": "false", "verdict": "all_in", "swing_pct": 62},
    # Unknown verdict, honest swing.
    "Elise": {"ok": True, "verdict": "abc", "swing_pct": 30},
    # Honest verdict, boolean swing.
    "Ekko": {"ok": True, "verdict": "back_off", "swing_pct": True},
    # Out-of-range swing, boolean net_swing.
    "Blitzcrank": {"ok": True, "verdict": "even", "swing_pct": 150,
                   "net_swing": True},
}


def _route(seen: list):
    def handle(route):
        q = parse_qs(urlparse(route.request.url).query)
        b = q.get("champ_b", [""])[0]
        seen.append(b)
        body = _PAIRS.get(b, {"ok": False, "reason": "no_matchup"})
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))
    return handle


_READ = """(id) => {
  const el = document.getElementById(id);
  const fs = (n) => parseFloat(getComputedStyle(n).fontSize);
  const col = (n) => getComputedStyle(n).color;
  const swing = el.querySelector('.dsm-swing');
  const marker = el.querySelector('.dsm-swing-marker');
  const chip = el.querySelector('.dsm-verdict');
  return {
    hidden: el.hidden,
    sub: el.querySelector('.dsm-head-sub').textContent,
    chip: chip.textContent,
    chipHidden: chip.getAttribute('aria-hidden'),
    marker: marker.className,
    markerBg: getComputedStyle(marker).backgroundColor,
    bar: swing.getAttribute('aria-label'),
    ends: [...el.querySelectorAll('.dsm-swing-end')]
      .map((e) => e.textContent.replace(/\\s+/g, ' ').trim()),
    pctCols: [...el.querySelectorAll('.dsm-swing-pct')].map(col),
    notes: [...el.querySelectorAll('.dsm-note')]
      .map((n) => n.textContent.replace(/\\s+/g, ' ').trim()),
    rows: [...el.querySelectorAll('.dsm-grid-cell')].map((li) => ({
      cls: li.className,
      champ: li.querySelector('.dsm-grid-champ').textContent,
      verdict: li.querySelector('.dsm-grid-verdict').textContent,
      swing: li.querySelector('.dsm-grid-swing').textContent,
      sr: [...li.querySelectorAll('.dsm-sr')].map((s) => s.textContent),
      vCol: col(li.querySelector('.dsm-grid-verdict')),
      sCol: col(li.querySelector('.dsm-grid-swing')),
      fsV: fs(li.querySelector('.dsm-grid-verdict')),
      fsS: fs(li.querySelector('.dsm-grid-swing')),
    })),
    text: el.textContent,
    sideways: el.scrollWidth - el.clientWidth,
    controls: el.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
    fsSub: fs(el.querySelector('.dsm-head-sub')),
    fsChip: fs(chip),
    fsPct: fs(el.querySelector('.dsm-swing-pct')),
    fsNote: fs(el.querySelector('.dsm-note')),
  };
}"""

_DIM = "rgba(255, 255, 255, 0.55)"


def test_ds_matchup_card_paints_only_the_honest_values(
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
    page.route("**/api/ds-matchup*", _route(seen))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        # Four of the five pairings land (Teemo's ok "false" never does),
        # and the lane head has painted its notes.
        page.wait_for_function(
            "(id) => document.querySelectorAll("
            "'#' + id + ' .dsm-grid-cell:not(.is-empty)').length === 4"
            " && !!document.querySelector('#' + id + ' .dsm-notes')",
            arg=_MOUNT, timeout=10_000)
        page.evaluate("() => new Promise((r) => requestAnimationFrame("
                      "() => requestAnimationFrame(() => r())))")
        got = page.evaluate(_READ, _MOUNT)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert set(seen) >= set(_PAIRS), seen
    assert got["hidden"] is False, got
    for junk in ("object", "NaN", "Infinity", "100%", "0% removed",
                 "1%", "Jinx lands full combo"):
        assert junk not in got["text"], (junk, got["text"])

    # Head: the object champ_a falls back to the lane cell's own name; no
    # swing paints a placeholder marker and says so; the 1.7 removed figure
    # is a dimmed sentinel, the "0.55" one is read.
    assert got["sub"] == "Jinx vs Kai'Sa", got
    assert got["chip"] == "TRADE" and got["chipHidden"] is None, got
    assert "is-empty" in got["marker"], got
    assert got["markerBg"] == "rgba(255, 255, 255, 0.25)", got
    assert got["bar"] == (
        "Jinx's swing not available. Jinx's combo removes 55% of Kai'Sa's"
        " health; Kai'Sa's combo damage into Jinx not available"), got
    assert got["ends"] == ["Jinx 55% removed", "- Kai'Sa"], got
    assert got["pctCols"][1] == _DIM and got["pctCols"][0] != _DIM, got
    assert got["notes"] == ["full combo Kai'Sa lands full combo",
                            "casts gated"], got

    rows = {r["champ"]: r for r in got["rows"]}
    assert set(rows) == {"Kai'Sa", "Teemo", "Elise", "Ekko", "Blitzcrank"}, got
    # ok "false": the pending row, unchanged.
    assert "is-empty" in rows["Teemo"]["cls"], rows["Teemo"]
    assert rows["Teemo"]["sr"] == ["not available"], rows["Teemo"]
    # Unknown verdict: the sentinel, never EVEN; the honest 30% stays.
    e = rows["Elise"]
    assert (e["verdict"], e["swing"]) == ("-", "30%"), e
    assert "verdict not available" in e["sr"] and e["vCol"] == _DIM, e
    assert "dsm-sev-lean-bad" in e["cls"], e
    # A boolean or out-of-range swing: the sentinel, never 1% / 100%.
    for name, verdict, sev in (("Ekko", "BACK OFF", "dsm-sev-bad"),
                               ("Blitzcrank", "EVEN", "dsm-sev-even")):
        r = rows[name]
        assert (r["verdict"], r["swing"]) == (verdict, "-"), r
        assert "swing not available" in r["sr"] and r["sCol"] == _DIM, r
        assert sev in r["cls"], r
    # The lane row: TRADE, no swing.
    k = rows["Kai'Sa"]
    assert (k["verdict"], k["swing"]) == ("TRADE", "-"), k

    # 5-phase audit numbers on the painted card.
    assert got["sideways"] <= 0, got
    assert got["controls"] == 0, got
    for key in ("fsSub", "fsChip", "fsPct", "fsNote"):
        assert got[key] >= 16, (key, got)
    for r in got["rows"]:
        assert r["fsV"] >= 16 and r["fsS"] >= 16, r
    assert overflow <= 0, overflow
