"""
tests/snapshot_panels/test_replay_list_grid_champ_names_s144u655.py

The Replay match list, the scoreboard grid (text, portrait alt and title),
the map's revive caption and its monogram name the champion a person reads,
and the ?ui_mock=1 Replay fixture carries the champion tokens the rewind
store really writes (session 144, lane uiux, S144-U-655; the S144-U-623
sibling sweep, which fixed only the Timeline ribbon chips).

Defect (reachable, live dashboard): /api/replay/matches and
/api/replay/match/<id> read participants.champion_name of
data/rewind_history.db, the Match-V5 championName - an id-like token
("LeeSin", "Kaisa", "MissFortune", "MonkeyKing", "Renata", "FiddleSticks";
the S144-U-623 read-only survey of the store's 173 distinct values). The
Replay view (web/js/panels/dev.js) painted that token verbatim: the match
list row read "LeeSin", the grid row "Kaisa" with alt / title "Kaisa", the
revive caption listed raw tokens and the monogram fallback read "MO" for
Wukong. Measured on the parent with the committed fixture: the SR match's
grid read "LeeSin" and "Kaisa".

Fixture defect: web/data/ui_mock/replay.json named its Arena player
"RenataGlasc", a token the store never writes (it writes "Renata", the
DDragon id of champion 888). The S144-U-623 FUTURE row.

Rule pinned here:
- every participant champion_name in the fixture is the DDragon id of its
  champion_id (the Match-V5 championName form), each match's tracked
  champion_name is its participant's, and every event's actor / victim
  champion is its participant's;
- the list row, the grid cell text, its portrait alt and title read
  champDisplayName of the index-resolved id ("Lee Sin", "Kai'Sa",
  "Renata Glasc");
- a list and grid painted before the champion index lands are relabelled
  in place when it lands (same nodes), and a keyboard user's focused row
  keeps focus;
- the revive caption and the canvas monogram read the same display text
  (source pin: neither is drivable without a revive-contradicting frame).
5-phase audit pins: no page / list-row / grid horizontal overflow, the
champion text at the 16px floor, zero page errors.
Champion tokens are champion names, not player data; no Riot ids (RM-906).
Portrait requests are answered 404 so the test never reaches a CDN.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "replay.json"
_CHAMPS = _ROOT / "web" / "data" / "champions_index.json"
_ALIASES = _ROOT / "web" / "data" / "champion_aliases.json"
_DEV_JS = _ROOT / "web" / "js" / "panels" / "dev.js"
# Match-V5 championName tokens that are not the DDragon id (case only).
_V5_EXCEPTIONS = {"FiddleSticks": "Fiddlesticks"}

_READ = """() => {
  const font = (n) => n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  const rows = [...document.querySelectorAll(
    '#replay-match-list .replay-match-row')];
  const cells = [...document.querySelectorAll(
    '#replay-grid-body td.replay-col-champ')];
  const grid = document.querySelector('.replay-grid');
  return {
    list: rows.map((b) => {
      const c = b.querySelector('.replay-match-champ');
      return { text: c ? c.textContent : '', font: font(c),
               over: b.scrollWidth - b.clientWidth,
               mark: c ? (c.dataset.u655 || '') : '' };
    }),
    grid: cells.map((td) => {
      const img = td.querySelector('img');
      const sp = td.querySelector('span');
      return { text: sp ? sp.textContent : '', alt: img ? img.alt : null,
               title: img ? img.title : null, font: font(sp),
               mark: sp ? (sp.dataset.u655 || '') : '' };
    }),
    focusAt: rows.indexOf(document.activeElement),
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    gridOver: grid ? grid.scrollWidth - grid.clientWidth : 0,
  };
}"""


def _index():
    return json.loads(_CHAMPS.read_text(encoding="utf-8"))


def _fixture():
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _display(ix, token):
    cid = _V5_EXCEPTIONS.get(token, token)
    return ix["nameById"][cid]


def _open(mock_server, pw_browser, hold_index):
    mock_server._store["data"] = {}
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
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("**/icons/champions/**",
               lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#replay-match-list .replay-match-row",
                           timeout=10_000)
    return ctx, page, errors, held


def _load(page, n, champ_count):
    page.locator("#replay-match-list .replay-match-row").nth(n).click()
    page.wait_for_function(
        "(n) => document.querySelectorAll("
        "'#replay-grid-body td.replay-col-champ').length === n",
        arg=champ_count, timeout=10_000)


def _wait_text(page, sel, text):
    page.wait_for_function(
        "([s, t]) => [...document.querySelectorAll(s)]"
        ".some((n) => n.textContent === t)",
        arg=[sel, text], timeout=5_000)


def test_fixture_carries_the_store_tokens():
    ix = _index()
    by_id = ix["byId"]
    for m in _fixture()["matches"]:
        parts = {p["participant_id"]: p for p in m["participants"]}
        for p in parts.values():
            want = by_id[str(p["champion_id"])]
            got = _V5_EXCEPTIONS.get(p["champion_name"], p["champion_name"])
            assert got == want, (m["match_id"], p["champion_name"], want)
        tr = m["tracked"]
        mine = [p for p in parts.values()
                if p["champion_id"] == tr["champion_id"]]
        assert mine and mine[0]["champion_name"] == tr["champion_name"], tr
        for ev in m.get("events", []):
            for pid_k, name_k in (("actor", "actor_champion"),
                                  ("victim", "victim_champion")):
                pid = ev.get(pid_k)
                if pid is None:
                    continue
                assert ev.get(name_k) == parts[pid]["champion_name"], ev


def test_premise_the_fixture_tokens_differ_from_display_names():
    ix = _index()
    tokens = {p["champion_name"] for m in _fixture()["matches"]
              for p in m["participants"]}
    differ = {t for t in tokens if _display(ix, t) != t}
    assert {"LeeSin", "Kaisa", "MissFortune", "Renata"} <= differ, differ


def test_list_and_grid_paint_display_names(mock_server, pw_browser):
    ix = _index()
    fx = _fixture()["matches"]
    ctx, page, errors, _ = _open(mock_server, pw_browser, hold_index=False)
    try:
        _wait_text(page, "#replay-match-list .replay-match-champ",
                   "Renata Glasc")
        listed = page.evaluate(_READ)
        _load(page, 0, len(fx[0]["participants"]))
        _wait_text(page, "#replay-grid-body .replay-col-champ span", "Lee Sin")
        sr = page.evaluate(_READ)
        # The Arena match (its player is the "Renata" token); the ARAM
        # match stores no player rows (test_replay_empty_frame.py).
        _load(page, 1, len(fx[1]["participants"]))
        _wait_text(page, "#replay-grid-body .replay-col-champ span",
                   "Renata Glasc")
        arena = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    want_list = [_display(ix, m["tracked"]["champion_name"]) for m in fx]
    assert [r["text"] for r in listed["list"]] == want_list, listed["list"]
    assert "Renata Glasc" in want_list and "Lee Sin" not in want_list
    for got, m in ((sr, fx[0]), (arena, fx[1])):
        want = sorted(_display(ix, p["champion_name"])
                      for p in m["participants"])
        assert sorted(c["text"] for c in got["grid"]) == want, got["grid"]
        for c in got["grid"]:
            assert c["alt"] == c["text"] and c["title"] == c["text"], c
    assert {"Lee Sin", "Kai'Sa"} <= {c["text"] for c in sr["grid"]}
    # --- 5-phase audit numbers ----------------------------------------
    for read in (listed, sr, arena):
        assert read["page"] <= 0, read
        assert all(r["over"] <= 0 for r in read["list"]), read["list"]
        assert all(r["font"] >= 16 for r in read["list"]), read["list"]
    for read in (sr, arena):
        assert read["gridOver"] <= 0, read
        assert all(c["font"] >= 16 for c in read["grid"]), read["grid"]


def test_a_list_and_grid_painted_before_the_index_relabel_in_place(
        mock_server, pw_browser):
    ix = _index()
    fx = _fixture()["matches"]
    bodies = {"champs": _CHAMPS.read_text(encoding="utf-8"),
              "aliases": _ALIASES.read_text(encoding="utf-8")}
    ctx, page, errors, held = _open(mock_server, pw_browser, hold_index=True)
    try:
        _load(page, 0, len(fx[0]["participants"]))
        # A keyboard user sits on the Arena row.
        page.evaluate("() => document.querySelectorAll("
                      "'#replay-match-list .replay-match-row')[1].focus()")
        page.evaluate("() => document.querySelectorAll("
                      "'#replay-match-list .replay-match-champ,"
                      " #replay-grid-body .replay-col-champ span')"
                      ".forEach((n) => { n.dataset.u655 = '1'; })")
        before = page.evaluate(_READ)
        held_n = {k: len(v) for k, v in held.items()}
        for step in ("aliases", "champs"):
            for route in held[step]:
                route.fulfill(status=200, content_type="application/json",
                              body=bodies[step])
        _wait_text(page, "#replay-grid-body .replay-col-champ span", "Lee Sin")
        page.wait_for_timeout(300)
        after = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # Premise: the index was held and both surfaces painted without it.
    assert held_n["champs"] >= 1, held_n
    assert "LeeSin" in [c["text"] for c in before["grid"]], before["grid"]
    assert before["list"][1]["text"] == fx[1]["tracked"]["champion_name"]
    assert before["focusAt"] == 1, before["focusAt"]
    assert [r["text"] for r in after["list"]] == [
        _display(ix, m["tracked"]["champion_name"]) for m in fx], after["list"]
    want = sorted(_display(ix, p["champion_name"])
                  for p in fx[0]["participants"])
    assert sorted(c["text"] for c in after["grid"]) == want, after["grid"]
    for c in after["grid"]:
        assert c["alt"] == c["text"] and c["title"] == c["text"], c
    # Relabelled in place: the same nodes, and focus stays on the row.
    assert all(r["mark"] == "1" for r in after["list"]), after["list"]
    assert all(c["mark"] == "1" for c in after["grid"]), after["grid"]
    assert after["focusAt"] == 1, after["focusAt"]


def test_source_revive_caption_and_monogram_read_the_display_text():
    src = _DEV_JS.read_text(encoding="utf-8")
    assert "champDisplayName" in src and "_replayChampText" in src
    assert "revived.push(_replayChampText(" in src
    assert "monogram(_replayChampText(" in src
    assert "monogram(p.champion_name)" not in src
    assert 'addEventListener("rc:champs-ready"' in src
    assert 'addEventListener("rc:champ-aliases-ready"' in src
