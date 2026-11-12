"""
tests/snapshot_panels/test_ds_matchup_display_names.py
S144-U-393: the Active Match DS matchup card names a champion the way a
person reads it ("Kai'Sa", "Dr. Mundo", "Wukong"), not by its DDragon id
("Kaisa", "DrMundo", "MonkeyKing").

Measured headless under ?ui_mock=1&mode=sr#active-match at 1920x920 (s144
uiux cycle 387), every /api/ds-matchup pairing answered: the card
(web/js/panels/ds_matchup.js) painted and spoke the id the backend echoes
back (routes_ds_matchup.py: champ_a / champ_b are the canonical DDragon id):

  - text: DS matchup Jinx vs Kaisa BOT lane TRADE
  - img "... Jinx's combo removes 55% of Kaisa's health; ..."
  - listitem: BOT Kaisa TRADE Jinx's swing 55%, favours Jinx

and a grid row cut the id to 10 characters for the screen reader too
("TwistedFat", "Mordekaise"). The ui_mock Arena card read "DrMundo".

After: every painted and spoken name goes through champDisplayName
(web/js/lib/items_index.js, S144-U-318, the champions_index.json nameById
map). Where the grid or the swing bar's end labels still need the
10-character cap, the cut falls on a word ("Twisted Fate" paints
"Twisted"), the painted short form is hidden from a screen reader and the
whole name is spoken beside it; a name that fits paints and speaks once.

/api/ds-matchup is answered by page routes so nothing leaves the box; the
direct-render case hands renderDsMatchup synthetic payloads (DDragon ids,
no Riot ids) the way test_ds_matchup_grid_fits.py does. Text-first: aria
snapshot and DOM text; no pixels.
"""
import json
from urllib.parse import parse_qs, urlparse

from tests.snapshot_panels.conftest import _WS_STUB

_PAIRS = {
    "Kaisa": (55, 0.30, 0.55, "trade", True, "A"),
    "Teemo": (62, 0.20, 0.70, "all_in", False, "A"),
    "Elise": (30, 0.60, 0.20, "back_off", False, "B"),
    "Ekko": (52, 0.40, 0.44, "even", False, "even"),
    "Blitzcrank": (51, 0.40, 0.42, "even", False, "even"),
}


def _payload(champ_a: str, champ_b: str) -> dict:
    swing, a_rem, b_rem, verdict, combo, favored = _PAIRS[champ_b]
    return {"ok": True, "champ_a": champ_a, "champ_b": champ_b,
            "verdict": verdict, "swing_pct": swing, "favored": favored,
            "pct_a_removed": a_rem, "pct_b_removed": b_rem,
            "a_can_full_combo": combo, "b_can_full_combo": False,
            "notes": []}


def _route(route):
    q = parse_qs(urlparse(route.request.url).query)
    a = q.get("champ_a", [""])[0]
    b = q.get("champ_b", [""])[0]
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(_payload(a, b)))


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-matchup*", _route)
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.querySelectorAll("
        "'#csv-sugg-ds-matchup .dsm-grid-cell:not(.is-empty)').length === 5"
        " && !!document.querySelector('#csv-sugg-ds-matchup .dsm-notes')",
        timeout=10_000)
    page.evaluate("() => new Promise((r) => requestAnimationFrame("
                  "() => requestAnimationFrame(() => r())))")
    return ctx, page, errors


def test_the_live_card_paints_and_speaks_kaisa_as_kai_sa(
        pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        aria = page.locator("#csv-sugg-ds-matchup").aria_snapshot()
        ends = page.evaluate(
            "() => [...document.querySelectorAll("
            "'#csv-sugg-ds-matchup .dsm-swing-end')]"
            ".map((e) => e.textContent.replace(/\\s+/g, ' ').trim())")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert "- text: DS matchup Jinx vs Kai'Sa BOT lane TRADE" in aria, aria
    assert "Jinx's combo removes 55% of Kai'Sa's health;" in aria, aria
    # S144-U-394: the lane row says it is the lane opponent.
    assert ("  - listitem: BOT Kai'Sa lane opponent TRADE Jinx's swing 55%,"
            " favours Jinx" in aria), aria
    assert "Kaisa" not in aria, aria
    assert ends == ["Jinx 55% removed", "30% removed Kai'Sa"], ends


_DIRECT = """async () => {
  const m = await import('/js/panels/ds_matchup.js');
  const host = document.getElementById('csv-sugg-ds-matchup');
  m.setDsMatchupScheduler(null);
  host.removeAttribute('id');
  const landed = (b, v, s) => ({ok: true, champ_a: 'MonkeyKing', champ_b: b,
    verdict: v, swing_pct: s, favored: s > 52 ? 'A' : s < 48 ? 'B' : 'even',
    pct_a_removed: 0.3, pct_b_removed: 0.55, notes: [],
    a_can_full_combo: true, b_can_full_combo: true});
  const row = (champ, role, lane, p) => ({champ, champA: 'MonkeyKing', role,
    isLane: lane, payload: p});
  const grid = [
    row('DrMundo', 'TOP', true, landed('DrMundo', 'trade', 55)),
    row('TwistedFate', 'MIDDLE', false, landed('TwistedFate', 'all_in', 70)),
    row('Nunu', 'JUNGLE', false, landed('Nunu', 'even', 50)),
    row('Mordekaiser', 'BOTTOM', false, null),
    row('KSante', 'UTILITY', false, landed('KSante', 'back_off', 20)),
  ];
  m._resetDsMatchup();
  m.renderDsMatchup(host, grid[0].payload, grid);
  await new Promise((r) => requestAnimationFrame(
    () => requestAnimationFrame(() => r())));
  const painted = (e) => [...e.childNodes].map((n) => (
    n.nodeType === 3 ? n.textContent
      : n.classList.contains('dsm-sr') ? '' : n.textContent)).join('');
  host.id = 'dsm-names-probe';
  return {
    head: host.querySelector('.dsm-head-sub').textContent,
    ends: [...host.querySelectorAll('.dsm-swing-end')]
      .map((e) => e.textContent.replace(/\\s+/g, ' ').trim()),
    notes: [...host.querySelectorAll('.dsm-note')]
      .map((e) => e.textContent.trim()),
    rows: [...host.querySelectorAll('.dsm-grid-champ')].map(painted),
  };
}"""


def test_a_cut_name_is_cut_on_a_word_and_spoken_whole(
        pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        got = page.evaluate(_DIRECT)
        aria = page.locator("#dsm-names-probe").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["head"] == "Wukong vs Dr. Mundo", got
    assert got["ends"] == ["Wukong 55% removed", "30% removed Dr. Mundo"], got
    assert got["notes"] == ["full combo Wukong lands full combo",
                            "full combo Dr. Mundo lands full combo"], got
    assert got["rows"] == ["Dr. Mundo", "Twisted", "Nunu", "Mordekaise",
                           "K'Sante"], got
    rows = [ln.strip() for ln in aria.splitlines() if "listitem:" in ln]
    assert rows == [
        "- listitem: TOP Dr. Mundo lane opponent TRADE Wukong's swing 55%,"
        " favours Wukong",
        "- listitem: MID Twisted Fate ALL IN Wukong's swing 70%,"
        " favours Wukong",
        "- listitem: JNG Nunu & Willump EVEN Wukong's swing 50%, even",
        "- listitem: BOT Mordekaiser not available",
        "- listitem: SUP K'Sante BACK OFF Wukong's swing 20%,"
        " favours K'Sante",
    ], aria
    for slug in ("MonkeyKing", "DrMundo", "TwistedFat", "Mordekaise ",
                 "KSante"):
        assert slug not in aria, (slug, aria)
