"""
tests/snapshot_panels/test_pgr_champion_portrait_s144u621.py.

The Post Game Review hero portrait names the champion's DDragon file, and the
PGR portraits repaint when the champion index lands (session 144, lane uiux,
S144-U-621; the sibling sweep S144-U-620 filed).

Defect 1 (reachable, live dashboard): the hero portrait of the live PGR
(web/js/panels/last_match.js _setHero) and of its archive twin
(web/js/panels/historical_pgr.js _setHero) resolved the champion through a
local _resolveChampKey that probed window._resolveChampId. Nothing in web/
sets that global: the resolver is the _resolveChampId EXPORT of
web/js/lib/items_index.js, imported by main.js as a module binding. So the
probe always missed and the hero fell to the bare letter strip. The match
store carries DISPLAY names (data/match_history.db, read-only survey: "Kai'Sa",
"Jarvan IV", "Dr. Mundo"), so "Wukong", "Nunu & Willump" and "Renata Glasc"
asked for Wukong.png / NunuWillump.png / RenataGlasc.png, files that do not
exist (DDragon: MonkeyKing / Nunu / Renata), and "Kai'Sa" asked for KaiSa.png,
which only a case-insensitive file system answers.

Defect 2: neither view re-drew when the champion index landed. The Team Comp
roster portraits and the MVP / SVP cards read CHAMPS.byId and the hero reads
CHAMPS.byName plus the champion_aliases.json overrides, all async-hydrated, so
a PGR drawn first kept blank roster portraits and the letter-strip hero until
the next match. The items index already had its repaint (S144-U-539).

Rule pinned here, for both views:
- the hero portrait src is /icons/champions/<DDragon id>.png from the
  items_index resolver, the alt the display name;
- a PGR drawn before the champion index or the alias map lands re-draws when
  each lands, whichever lands first: the hero resolves, and every roster row
  gets its portrait;
- the source no longer probes window._resolveChampId.
5-phase audit pins: the hero portrait keeps a non-zero box, the roster rows do
not overflow, zero page errors.

Drive path: test_pgr_team_comp_arena_subteam._open (the live view by
/?ui_mock=1&mode=sr#last-match, the archive view by History, first session,
first match), with the SR fixture's champion swapped. Display names are
champion names, not player data; no Riot ids (RM-906).
"""

import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_team_comp_arena_subteam import SR, _open

_ROOT = Path(__file__).resolve().parent.parent.parent
_CHAMPS = _ROOT / "web" / "data" / "champions_index.json"
_ALIASES = _ROOT / "web" / "data" / "champion_aliases.json"
_VIEWPORT = {"width": 1920, "height": 920}

# s172: wait_for_function never awaits a Promise, so the module is imported
# once and a SYNC predicate polls its live state.
_IX_IMPORT = """async () => {
  window.__rcIx = await import('/js/lib/items_index.js');
}"""
_IX_READY = ("() => !!(window.__rcIx && window.__rcIx.CHAMPS.ready"
             " && window.__rcIx._resolveChampId('Wukong') === 'MonkeyKing')")

_READ = """(p) => {
  const hero = document.getElementById(p + '-portrait');
  const hb = hero ? hero.getBoundingClientRect() : null;
  const rows = Array.from(document.querySelectorAll(
    '#' + p + '-tc-table .lm-tc-row'));
  return {
    src: hero ? hero.getAttribute('src') : null,
    alt: hero ? hero.getAttribute('alt') : null,
    box: hb ? [Math.round(hb.width), Math.round(hb.height)] : null,
    roster: rows.map((li) => {
      const img = li.querySelector('img.lm-tc-portrait');
      return img ? img.getAttribute('src') : null;
    }),
    over: rows.filter((e) => e.scrollWidth > e.clientWidth + 1).length,
  };
}"""

# display name -> DDragon file id (web/data/champions_index.json byName and
# web/data/champion_aliases.json). Two are in the real store's survey, three
# are the renamed champions only the alias map resolves.
_CASES = {
    "Wukong": "MonkeyKing",
    "Nunu & Willump": "Nunu",
    "Renata Glasc": "Renata",
    "Kai'Sa": "Kaisa",
    "Jarvan IV": "JarvanIV",
}


def _body(champion):
    payload = json.loads(SR.read_text(encoding="utf-8"))
    payload["match"]["champion"] = champion
    return json.dumps(payload)


def _roster_slugs():
    byid = json.loads(_CHAMPS.read_text(encoding="utf-8"))["byId"]
    payload = json.loads(SR.read_text(encoding="utf-8"))
    return sorted(f"/icons/champions/{byid[str(r['champion_id'])]}.png"
                  for r in payload["match"]["enriched"]["roster"])


def _page(pw_browser):
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=_VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    return ctx, page, errors


def test_premise_the_index_resolves_every_case_and_the_strip_does_not():
    by_name = json.loads(_CHAMPS.read_text(encoding="utf-8"))["byName"]
    aliases = json.loads(_ALIASES.read_text(encoding="utf-8"))
    for name, cid in _CASES.items():
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        assert (by_name.get(key) or aliases.get(key)) == cid, name
    # The defect is visible: the letter strip misses the file id for at
    # least the three renamed champions and Kai'Sa.
    strip = {n: re.sub(r"[^A-Za-z]", "", n) for n in _CASES}
    assert sum(strip[n] != c for n, c in _CASES.items()) >= 4, strip


@pytest.mark.parametrize("view", ["live", "archive"])
@pytest.mark.parametrize("name", sorted(_CASES))
def test_hero_portrait_names_the_ddragon_file(
        mock_server, pw_browser, view, name):
    mock_server._store["data"] = {}
    ctx, page, errors = _page(pw_browser)
    try:
        prefix = _open(page, mock_server.url, view, "sr", SR, _body(name))
        page.evaluate(_IX_IMPORT)
        page.wait_for_function(_IX_READY, timeout=10_000)
        want = f"/icons/champions/{_CASES[name]}.png"
        try:
            page.wait_for_function(
                "([p, w]) => { const e = document.getElementById("
                "p + '-portrait'); return !!e && e.getAttribute('src') === w; }",
                arg=[prefix, want], timeout=4_000)
        except Exception:  # noqa: BLE001 - read below; the asserts judge it
            pass
        got = page.evaluate(_READ, prefix)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["src"] == want, got
    assert got["alt"] == name, got
    # 5-phase STRUCTURE: the hero portrait keeps a box, no roster overflow.
    assert got["box"] and got["box"][0] > 0 and got["box"][1] > 0, got
    assert got["over"] == 0, got


@pytest.mark.parametrize("order", ["champs-first", "aliases-first"])
@pytest.mark.parametrize("view", ["live", "archive"])
def test_a_pgr_drawn_before_the_champion_index_repaints_when_it_lands(
        mock_server, pw_browser, view, order):
    mock_server._store["data"] = {}
    ctx, page, errors = _page(pw_browser)
    held: dict = {"champs": [], "aliases": []}
    # String-glob matchers, one call each (RM-1506). Held until the PGR drew.
    page.route("**/data/champions_index.json*",
               lambda route, _request: held["champs"].append(route))
    page.route("**/data/champion_aliases.json*",
               lambda route, _request: held["aliases"].append(route))
    bodies = {"champs": _CHAMPS.read_text(encoding="utf-8"),
              "aliases": _ALIASES.read_text(encoding="utf-8")}
    steps = (["champs", "aliases"] if order == "champs-first"
             else ["aliases", "champs"])
    try:
        prefix = _open(page, mock_server.url, view, "sr", SR,
                       _body("Wukong"))
        page.wait_for_timeout(400)
        before = page.evaluate(_READ, prefix)
        held_n = {k: len(v) for k, v in held.items()}
        afters = []
        for step in steps:
            for route in held[step]:
                route.fulfill(status=200, content_type="application/json",
                              body=bodies[step])
            page.wait_for_timeout(700)
            afters.append(page.evaluate(_READ, prefix))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # Premise: both loads were asked for and held, and the PGR drew without
    # them (no roster portrait, the hero on the letter strip).
    assert held_n["champs"] >= 1 and held_n["aliases"] >= 1, held_n
    assert before["roster"] and all(s == "" for s in before["roster"]), before
    assert before["src"] == "/icons/champions/Wukong.png", before
    after = afters[-1]
    assert after["src"] == "/icons/champions/MonkeyKing.png", afters
    assert after["alt"] == "Wukong", after
    assert sorted(after["roster"]) == _roster_slugs(), after
    assert after["over"] == 0, after
    # The first landing already repaints what it can: the champion index
    # alone fills the roster.
    first = afters[0]
    if steps[0] == "champs":
        assert sorted(first["roster"]) == _roster_slugs(), first


def test_source_no_window_resolver_probe_and_a_champs_ready_repaint():
    for rel in ("web/js/panels/last_match.js",
                "web/js/panels/historical_pgr.js"):
        src = (_ROOT / rel).read_text(encoding="utf-8")
        # No call and no typeof probe; the fix's comment may name it.
        assert not re.search(r"window\._resolveChampId\s*\(|typeof\s+window"
                             r"\._resolveChampId", src), rel
        assert re.search(r"import\s*\{[^}]*\b_resolveChampId\b[^}]*\}\s*from"
                         r"\s*'\.\./lib/items_index\.js'", src), rel
        assert 'addEventListener("rc:champs-ready"' in src, rel
        assert 'addEventListener("rc:champ-aliases-ready"' in src, rel
    ix = (_ROOT / "web/js/lib/items_index.js").read_text(encoding="utf-8")
    assert 'new CustomEvent("rc:champ-aliases-ready")' in ix
