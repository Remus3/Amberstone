"""
tests/snapshot_panels/test_champ_benchmarks_match_token_s144u624.py
S144-U-624 (s144 uiux): a Build Insights Benchmarks row whose champion key
is the Match-V5 token, not the DDragon id, is named and drawn by the
champion a person reads.

WHY. scripts/build_champion_benchmarks.py groups match_metrics.db rows by
their champion column, which holds the Match-V5 championName. The store
read-only at cycle 577 held 146 champion keys; 145 are DDragon ids and one
is not: "FiddleSticks" (DDragon id "Fiddlesticks"). Its row is under the
3-game gate today (1 game), so the route does not serve it yet; the next
two Fiddlesticks games put it on the table.

web/js/panels/champ_benchmarks.js `_row` used the key verbatim:
  - champDisplayName("FiddleSticks") misses CHAMPS.nameById (keyed by the
    DDragon id) and falls back to the key, so the name read "FiddleSticks";
  - the icon asked /img/champion/FiddleSticks.png. The DDragon file is
    Fiddlesticks.png: only a case-insensitive file system answers the
    local mirror, and the CDN fallback is case-sensitive.
The row now resolves its key through items_index `_resolveChampId` (the
champions_index.json byName map, which holds every DDragon id lowercased),
keeping the key when it does not resolve, and paints the resolved id's
display name and file.

Drive path: /?ui_mock=1#build-insights, the Benchmarks tab opened through
its real tab button; the SR fixture is answered with the measured payload
plus one row: the measured last row (Zyra, 3 games, at the gate) re-keyed
"FiddleSticks", so every value is a measured value shape.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_JS = _ROOT / "web" / "js" / "panels" / "champ_benchmarks.js"
_INDEX = json.loads((_ROOT / "web" / "data" / "champions_index.json")
                    .read_text(encoding="utf-8"))
_SR = json.loads((_ROOT / "web" / "data" / "ui_mock" / "champ_benchmarks.json")
                 .read_text(encoding="utf-8"))
_TOKEN = "FiddleSticks"
_ID = "Fiddlesticks"


def _payload():
    body = json.loads(json.dumps(_SR))
    row = json.loads(json.dumps(body["rows"][-1]))
    assert row["games"] == body["min_games"], row
    row["champion"] = _TOKEN
    body["rows"].append(row)
    body["n"] = len(body["rows"])
    return body


_READ = """() => [...document.querySelectorAll(
    '#bi-bench-mount tbody tr')].map((tr) => {
  const img = tr.querySelector('img');
  const src = img ? img.getAttribute('src') : null;
  // s185 C31a: the mount's 'error' listener swaps a failed icon to the CDN.
  if (img && !img.dataset.cdn) img.dispatchEvent(new Event('error'));
  return {
    name: tr.querySelector('.cb-champ-name').textContent,
    img: src,
    onerr: img ? img.getAttribute('src') : null,
  };
})"""


def _render(mock_server, pw_browser, extra=()):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(
        "document.addEventListener('rc:champs-ready', () => {"
        " window.__s144u624Ready = true; });")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    data = _payload()
    for key in extra:
        row = json.loads(json.dumps(data["rows"][-1]))
        row["champion"] = key
        data["rows"].append(row)
    data["n"] = len(data["rows"])
    body = json.dumps(data)
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.abort())
    page.route("**/data/ui_mock/champ_benchmarks.json*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("window.__s144u624Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='bench']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='bench']")
        page.wait_for_selector("#bi-bench-mount .cb-table", timeout=10_000)
        rows = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return rows, errors


def test_premise_the_token_is_not_an_id_but_resolves_to_one():
    names = _INDEX["nameById"]
    assert _TOKEN not in names
    assert names[_ID] == "Fiddlesticks"
    assert _INDEX["byName"][_TOKEN.lower()] == _ID
    # Every DDragon id resolves to itself, so resolving a key that already
    # is an id never renames it.
    assert all(_INDEX["byName"].get(i.lower()) == i for i in names)
    assert all(r["champion"] in names for r in _SR["rows"])


def test_the_match_token_row_reads_the_display_name_and_ddragon_file(
        mock_server, pw_browser):
    rows, errors = _render(mock_server, pw_browser)
    assert not errors, errors
    assert len(rows) == len(_SR["rows"]) + 1
    got = rows[-1]
    assert got["name"] == "Fiddlesticks", got
    assert got["img"].endswith(f"/img/champion/{_ID}.png"), got
    assert got["onerr"].startswith("https://ddragon.leagueoflegends.com/"), got
    assert got["onerr"].endswith(f"/img/champion/{_ID}.png"), got
    assert _TOKEN not in got["img"] and _TOKEN not in got["onerr"], got


def test_id_keyed_rows_are_unchanged(mock_server, pw_browser):
    rows, errors = _render(mock_server, pw_browser)
    assert not errors, errors
    names = _INDEX["nameById"]
    for src, got in zip(_SR["rows"], rows, strict=False):
        cid = src["champion"]
        assert got["name"] == names[cid], (cid, got)
        assert got["img"].endswith(f"/img/champion/{cid}.png"), (cid, got)


def test_a_prototype_key_never_resolves_to_a_prototype_member(
        mock_server, pw_browser):
    # byName is a parsed JSON object: "constructor" reads Object.prototype's
    # member. The row keeps its own key, as an unresolved key always does.
    rows, errors = _render(mock_server, pw_browser,
                           extra=("constructor", "toString"))
    assert not errors, errors
    got = rows[-2:]
    assert [g["name"] for g in got] == ["constructor", "toString"], got
    for g in got:
        assert "function" not in g["name"] and "native" not in g["name"], g
        assert g["img"].endswith(f"/img/champion/{g['name']}.png"), g


def test_source_resolves_the_key_before_naming_and_drawing():
    js = _JS.read_text(encoding="utf-8")
    assert "_resolveChampId" in js
    assert "const hit = _resolveChampId(raw);" in js
    assert "(typeof hit === 'string' && hit) ? hit : raw" in js
    assert "const champ = _champId(" in js
