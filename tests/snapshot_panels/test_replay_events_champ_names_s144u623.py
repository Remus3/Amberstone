"""
tests/snapshot_panels/test_replay_events_champ_names_s144u623.py.

The Replay Timeline ribbon's actor / victim chips name the champion a person
reads and point their portrait at the champion's DDragon file (session 144,
lane uiux, S144-U-623; the S144-U-621 sibling sweep of champion portrait
builders).

Defect (reachable, live dashboard): /api/replay/events joins each event's
actor / victim to participants.champion_name of data/rewind_history.db
(dashboard/routes_replay_events.py _participant_meta). That column holds the
Match-V5 championName, an id-like token: a read-only survey of the store's
173 distinct values found "MonkeyKing", "Kaisa", "FiddleSticks", "Renata",
"Nunu", "LeeSin", "Chogath" and no punctuation at all. The chip in
web/js/panels/replay_events.js painted that token verbatim ("MonkeyKing",
"vs Kaisa") and built the portrait from its alphanumeric strip, so
"FiddleSticks" asked for FiddleSticks.png (DDragon: Fiddlesticks.png; only a
case-insensitive file system answers it).

Rule pinned here:
- the chip text is champDisplayName of the index-resolved id ("Wukong",
  "vs Kai'Sa", "Fiddlesticks", "vs Renata Glasc", "Nunu & Willump");
- the portrait src is /data/ddragon/<index version>/img/champion/<DDragon
  id>.png from the items_index resolver;
- a ribbon listed before the champion index lands repaints when it lands,
  and a keyboard user's focused row is focused again at the same index;
- a landing that changes no chip leaves the row nodes in place.
5-phase audit pins: no page / list / row horizontal overflow, the chip text
at the 16px floor, zero stray nodes, zero page errors.

Drive path: /?ui_mock=1#replay with web/data/ui_mock/replay.json routed to a
copy whose first match's first four events carry real store tokens; every
other row is the committed fixture. Champion tokens are champion names, not
player data; no Riot ids (RM-906). Portrait requests are answered 404 so the
test never reaches a CDN.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "replay.json"
_CHAMPS = _ROOT / "web" / "data" / "champions_index.json"
_ALIASES = _ROOT / "web" / "data" / "champion_aliases.json"
_EVENTS_JS = _ROOT / "web" / "js" / "panels" / "replay_events.js"

# Store token -> (DDragon id, display name), the display names read from the
# committed index's nameById below (the test asserts the premise).
_TOKENS = {
    "MonkeyKing": "MonkeyKing",
    "Kaisa": "Kaisa",
    "FiddleSticks": "Fiddlesticks",
    "Renata": "Renata",
    "Nunu": "Nunu",
    "Chogath": "Chogath",
    "LeeSin": "LeeSin",
}
# (actor token, victim token) for events 0..3 of the first match.
_PAIRS = [("MonkeyKing", "Kaisa"), ("FiddleSticks", None),
          ("Nunu", "Renata"), ("Chogath", None)]


def _index():
    return json.loads(_CHAMPS.read_text(encoding="utf-8"))


def _fixture():
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    events = data["matches"][0]["events"]
    for ev, (actor, victim) in zip(events, _PAIRS):
        assert ev.get("actor"), ev
        ev["actor_champion"] = actor
        if victim is not None:
            assert ev.get("victim"), ev
            ev["victim_champion"] = victim
    return data


def _want_rows():
    ix = _index()
    ver = ix["version"]
    out = []
    for actor, victim in _PAIRS:
        a_id = _TOKENS[actor]
        row = {"actor": (ix["nameById"][a_id],
                         f"/data/ddragon/{ver}/img/champion/{a_id}.png")}
        if victim is not None:
            v_id = _TOKENS[victim]
            row["victim"] = ("vs " + ix["nameById"][v_id],
                             f"/data/ddragon/{ver}/img/champion/{v_id}.png")
        out.append(row)
    return out


_READ = """() => {
  const list = document.getElementById('replay-events-list');
  const chip = (n) => {
    if (!n) return null;
    const img = n.querySelector('img.replay-events-portrait');
    const t = n.querySelector('.replay-events-chip-text');
    return { text: t ? t.textContent : '', src: img ? img.getAttribute('src') : null,
             font: t ? parseFloat(getComputedStyle(t).fontSize) : 0 };
  };
  const rows = Array.from(list.querySelectorAll('.replay-events-row'));
  return {
    rows: rows.map((b) => ({
      actor: chip(b.querySelector('.replay-events-actor')),
      victim: chip(b.querySelector('.replay-events-victim')),
      over: b.scrollWidth - b.clientWidth,
      mark: b.dataset.u623 || '',
    })),
    focusAt: rows.indexOf(document.activeElement),
    stray: list.querySelectorAll('*').length
      - list.querySelectorAll(
        'li.replay-events-item, .replay-events-row, .replay-events-clock,'
        + ' .replay-events-label, .replay-events-actor,'
        + ' .replay-events-victim, .replay-events-portrait,'
        + ' .replay-events-chip-text').length,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    list: list.scrollWidth - list.clientWidth,
  };
}"""


def _open(mock_server, pw_browser, hold_index):
    body = json.dumps(_fixture())
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    held: dict = {"champs": [], "aliases": []}
    if hold_index:
        # String-glob matchers, one call each (RM-1506).
        page.route("**/data/champions_index.json*",
                   lambda route, _request: held["champs"].append(route))
        page.route("**/data/champion_aliases.json*",
                   lambda route, _request: held["aliases"].append(route))
    page.route("**/data/ui_mock/replay.json",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body=body))
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#replay-match-list .replay-match-row",
                           timeout=10_000)
    page.click("#replay-match-list .replay-match-row")
    page.wait_for_function(
        "() => document.querySelectorAll('.replay-events-row').length > 0",
        timeout=10_000)
    page.wait_for_timeout(300)
    return ctx, page, errors, held


def _assert_chips(rows):
    for got, want in zip(rows, _want_rows()):
        assert (got["actor"]["text"], got["actor"]["src"]) == want["actor"], (
            got, want)
        if "victim" in want:
            assert (got["victim"]["text"], got["victim"]["src"]) \
                == want["victim"], (got, want)


def test_premise_the_store_tokens_are_not_display_names():
    ix = _index()
    aliases = json.loads(_ALIASES.read_text(encoding="utf-8"))
    for token, cid in _TOKENS.items():
        key = "".join(c for c in token.lower() if c.isalnum())
        assert (ix["byName"].get(key) or aliases.get(key)) == cid, token
        assert cid in ix["nameById"], cid
    # The defect is visible: at least five tokens differ from what a person
    # reads, and one differs from its DDragon file by case alone.
    assert sum(ix["nameById"][c] != t for t, c in _TOKENS.items()) >= 5
    assert "FiddleSticks" != _TOKENS["FiddleSticks"]


def test_chips_paint_display_names_and_ddragon_files(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, _ = _open(mock_server, pw_browser, hold_index=False)
    try:
        page.wait_for_function(
            "() => { const t = document.querySelector("
            "'.replay-events-actor .replay-events-chip-text');"
            " return !!t && t.textContent === 'Wukong'; }", timeout=4_000)
        read = page.evaluate(_READ)
    except Exception:  # noqa: BLE001 - read below; the asserts judge it
        read = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    _assert_chips(read["rows"])
    # The committed fixture rows keep their names (positive control).
    assert read["rows"][4]["actor"]["text"] == "Syndra", read["rows"][4]
    # --- 5-phase audit numbers ----------------------------------------
    assert read["stray"] == 0, read
    assert read["page"] <= 0 and read["list"] <= 0, read
    assert all(r["over"] <= 0 for r in read["rows"]), read["rows"]
    fonts = [r[s]["font"] for r in read["rows"] for s in ("actor", "victim")
             if r[s] and r[s]["text"]]
    assert fonts and min(fonts) >= 16, fonts


def test_a_ribbon_listed_before_the_index_repaints_and_keeps_focus(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, held = _open(mock_server, pw_browser, hold_index=True)
    bodies = {"champs": _CHAMPS.read_text(encoding="utf-8"),
              "aliases": _ALIASES.read_text(encoding="utf-8")}
    try:
        before = page.evaluate(_READ)
        held_n = {k: len(v) for k, v in held.items()}
        # A keyboard user sits on the third row (a disabled row cannot take
        # focus, so the premise below checks that it did).
        page.evaluate("() => document.querySelectorAll("
                      "'.replay-events-row')[2].focus()")
        focused = page.evaluate(_READ)["focusAt"]
        for step in ("aliases", "champs"):
            for route in held[step]:
                route.fulfill(status=200, content_type="application/json",
                              body=bodies[step])
        page.wait_for_timeout(700)
        after = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # Premise: the index was asked for and held, and the ribbon listed
    # without it (the raw store token on the chip).
    assert held_n["champs"] >= 1, held_n
    assert before["rows"][0]["actor"]["text"] == "MonkeyKing", before["rows"][0]
    assert focused == 2, focused
    _assert_chips(after["rows"])
    assert after["focusAt"] == 2, after["focusAt"]
    assert after["stray"] == 0 and after["page"] <= 0, after


def test_an_index_landing_that_changes_no_chip_keeps_the_row_nodes(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, _ = _open(mock_server, pw_browser, hold_index=False)
    try:
        page.wait_for_function(
            "() => { const t = document.querySelector("
            "'.replay-events-actor .replay-events-chip-text');"
            " return !!t && t.textContent === 'Wukong'; }", timeout=4_000)
        page.evaluate("() => document.querySelectorAll('.replay-events-row')"
                      ".forEach((b) => { b.dataset.u623 = '1'; })")
        page.evaluate("() => { document.dispatchEvent(new CustomEvent("
                      "'rc:champs-ready')); document.dispatchEvent("
                      "new CustomEvent('rc:champ-aliases-ready')); }")
        page.wait_for_timeout(300)
        read = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert read["rows"] and all(r["mark"] == "1" for r in read["rows"]), read
    _assert_chips(read["rows"])


def test_source_resolves_through_the_index_and_repaints_on_it():
    src = _EVENTS_JS.read_text(encoding="utf-8")
    assert "_resolveChampId" in src and "champDisplayName" in src
    assert 'addEventListener("rc:champs-ready"' in src
    assert 'addEventListener("rc:champ-aliases-ready"' in src
