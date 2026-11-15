"""
tests/snapshot_panels/test_champ_benchmarks_measured_per_mode.py
S144-U-570 (s144 uiux): the Build Insights Benchmarks mock draws what its
selected mode really returns, a champion is named by its DDragon display
name, and a gold median paints whole gold.

WHY. web/js/panels/champ_benchmarks.js asks
GET /api/champ-benchmarks?mode=<sr|aram|arena>
(dashboard/routes_champ_benchmarks.py over core.benchmarks.rows_for_mode,
data/coach_reference/champion_benchmarks.json), but under ?ui_mock=1 its
_url() answered every mode with web/data/ui_mock/champ_benchmarks.json, and
that file was not a measurement: five hand-written rows (Jinx 42 games,
Lux 31, Ezreal 24, Brand 17, Sona 9) with "CS@10" medians of 2 to 6 and one
stat left out. The ARAM and ARENA tabs captioned those five rows "Your own
per-champion ARAM baselines". Measured read-only through the route itself
(a stub handler, cache reset): SR 104 rows (Vayne 161 games first, Zyra
last), every row carrying all five column metrics; ARAM and Arena 0 rows
(the builder emits the "|sr" suffix only), which the panel draws as its
"No <MODE> benchmark data yet." state.

The measured rows exposed three render defects:
  - the name cell painted the DDragon id, so 12 of the 104 rows read
    "MissFortune", "Kaisa", "XinZhao", "Leblanc", "MasterYi", "LeeSin",
    "Velkoz", "KogMaw", "DrMundo", "JarvanIV", "TwistedFate", "KSante"; the
    name now goes through champDisplayName (S144-U-318, champions_index.json
    nameById) and the icon keeps the id, and a table painted before the
    index landed repaints once on "rc:champs-ready";
  - the caption that says how to read a cell (median over the p25-p75
    spread, champions under 3 games hidden) followed the table, about
    6300 px down under 104 rows; it now heads the table;
  - _fmt kept one decimal on any fractional value, so a gold median of
    7200.5 painted "7200.5" and its spread "4250.8-8289" (114 of 312 Gold@10
    figures and 134 of 312 Gold@15 figures are fractional: a median of an
    even count, a quartile interpolation); the two gold columns now round
    to whole gold, the other three keep one decimal as before.

Drive path: /?ui_mock=1#build-insights, the Benchmarks tab opened through
its real tab button, a mode through its real mode button.
"""
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from dashboard import routes_champ_benchmarks as route
from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_FILES = {"sr": "champ_benchmarks.json",
          "aram": "champ_benchmarks_aram.json",
          "arena": "champ_benchmarks_arena.json"}
_KEYS = ["ok", "mode", "n", "min_games", "metrics", "rows", "cached",
         "elapsed_ms"]
_STAT_KEYS = ["p50", "p25", "p75", "avg", "n"]
_GOLD = ("gold_at_10", "gold_at_15")
_NAMES = json.loads((_ROOT / "web" / "data" / "champions_index.json")
                    .read_text(encoding="utf-8"))["nameById"]
_RENAMED = ["MissFortune", "Kaisa", "XinZhao", "Leblanc", "MasterYi",
            "LeeSin", "Velkoz", "KogMaw", "DrMundo", "JarvanIV",
            "TwistedFate", "KSante"]
_VIEWPORTS = [(1920, 920), (1920, 1080)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]


def _load(mode):
    return json.loads((_MOCK / _FILES[mode]).read_text(encoding="utf-8"))


def _fmt(v, whole):
    """The painted form: gold whole, else an integer bare and any other
    value with one decimal (JS Math.round / toFixed, half away from 0 on
    the exact binary value, which Decimal(float) keeps)."""
    if whole:
        return str(int(Decimal(v).quantize(Decimal(1), ROUND_HALF_UP)))
    if float(v).is_integer():
        return str(int(v))
    return str(Decimal(v).quantize(Decimal("0.1"), ROUND_HALF_UP))


_READ = """() => {
  const host = document.getElementById('bi-bench-mount');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.cb-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const fs = (el) => el ? parseFloat(getComputedStyle(el).fontSize) : null;
  const rows = [...host.querySelectorAll('tbody tr')].map((tr) => {
    const img = tr.querySelector('img');
    return {
      name: tr.querySelector('.cb-champ-name').textContent,
      nameFs: fs(tr.querySelector('.cb-champ-name')),
      img: img ? img.getAttribute('src') : null,
      games: vis(tr.querySelector('.cb-games')),
      cells: [...tr.querySelectorAll('td.cb-stat')].map((td) => ({
        p50: (td.querySelector('.cb-p50') || {}).textContent || null,
        p50Fs: fs(td.querySelector('.cb-p50')),
        range: (td.querySelector('.cb-range') || {}).textContent || null,
        sr: [...td.querySelectorAll('.cb-sr')].map((n) => n.textContent),
        title: td.getAttribute('title'),
      })),
    };
  });
  const cap = host.querySelector('.cb-caption');
  const head = host.querySelector('thead');
  const empty = host.querySelector('.cb-empty');
  const sel = host.querySelector('.cb-mode-btn[aria-selected="true"]');
  return {
    rows,
    heads: [...host.querySelectorAll('thead th')].map((t) => t.textContent),
    caption: cap ? cap.textContent.replace(/\\s+/g, ' ').trim() : null,
    capFs: fs(cap),
    capBottom: cap ? cap.getBoundingClientRect().bottom : null,
    headTop: head ? head.getBoundingClientRect().top : null,
    headBottom: head ? head.getBoundingClientRect().bottom : null,
    firstRowBottom: rows.length
      ? host.querySelector('tbody tr').getBoundingClientRect().bottom : null,
    vh: window.innerHeight,
    empty: empty ? empty.textContent : null,
    selected: sel ? sel.dataset.cbMode : null,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _open(mock_server, pw_browser, width=1920, height=920, hold_index=False):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(
        "document.addEventListener('rc:champs-ready', () => {"
        " window.__s144u570Ready = true; });")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    requests: list[str] = []
    page.on("request", lambda req: requests.append(req.url))
    held: list = []
    if hold_index:
        page.route("**/data/champions_index.json*",
                   lambda r: held.append(r))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    if not hold_index:
        page.wait_for_function("window.__s144u570Ready === true",
                               timeout=10_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='bench']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='bench']")
    page.wait_for_selector("#bi-bench-mount .cb-modes", timeout=10_000)
    return ctx, page, errors, requests, held


# ---- the fixtures are the route's measured payloads ----------------------

def test_premise_the_page_asks_one_route_per_mode():
    js = (_ROOT / "web/js/panels/champ_benchmarks.js").read_text("utf-8")
    assert "/api/champ-benchmarks?mode=${encodeURIComponent(mode)}" in js
    assert route.VALID_MODES == ("sr", "aram", "arena")
    assert route.MIN_GAMES == 3


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_each_fixture_has_the_route_shape(mode):
    body = _load(mode)
    assert list(body) == _KEYS, list(body)
    assert body["ok"] is True and body["mode"] == mode
    assert body["min_games"] == route.MIN_GAMES
    assert body["metrics"] == list(route.COLUMN_METRICS)
    assert body["cached"] is False
    assert isinstance(body["elapsed_ms"], int) and body["elapsed_ms"] >= 0
    rows = body["rows"]
    assert body["n"] == len(rows)
    games = [r["games"] for r in rows]
    assert games == sorted(games, reverse=True)
    for r in rows:
        assert list(r) == ["champion", "games", "stats"], r
        assert r["games"] >= route.MIN_GAMES, r
        # The route keeps the column order and only the column metrics.
        assert list(r["stats"]) == [m for m in route.COLUMN_METRICS
                                    if m in r["stats"]], r
        for key, s in r["stats"].items():
            assert list(s) == _STAT_KEYS, (r["champion"], key, s)
            assert s["p25"] <= s["p50"] <= s["p75"], (r["champion"], key)
            assert 0 < s["n"] <= r["games"], (r["champion"], key)


def test_measured_anchors():
    sr, aram, arena = _load("sr"), _load("aram"), _load("arena")
    assert sr["n"] == 104
    assert aram["n"] == 0 and aram["rows"] == []
    assert arena["n"] == 0 and arena["rows"] == []
    rows = sr["rows"]
    assert all(len(r["stats"]) == 5 for r in rows)
    assert len({r["champion"] for r in rows}) == 104
    assert [(r["champion"], r["games"]) for r in rows[:3]] == [
        ("Vayne", 161), ("Jinx", 112), ("Quinn", 91)]
    assert (rows[-1]["champion"], rows[-1]["games"]) == ("Zyra", 3)
    assert rows[0]["stats"]["cs_at_10"] == {
        "p50": 36.0, "p25": 22.0, "p75": 47.75, "avg": 34.34, "n": 158}
    assert rows[0]["stats"]["gold_at_10"]["p50"] == 7200.5
    # Twelve ids are not the name a player reads.
    assert sorted(r["champion"] for r in rows
                  if _NAMES.get(r["champion"], r["champion"])
                  != r["champion"]) == sorted(_RENAMED)
    frac = [s[f] for r in rows for k in _GOLD for s in [r["stats"][k]]
            for f in ("p50", "p25", "p75") if s[f] != int(s[f])]
    assert len(frac) == 114 + 134, len(frac)


# ---- the page draws each mode's own payload ------------------------------

@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_sr_table_draws_every_measured_row(mock_server, pw_browser,
                                               width, height):
    ctx, page, errors, requests, _ = _open(mock_server, pw_browser,
                                           width, height)
    try:
        page.wait_for_selector("#bi-bench-mount .cb-table", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    body = _load("sr")
    metrics = body["metrics"]
    assert r["selected"] == "sr"
    assert any(u.endswith("/data/ui_mock/champ_benchmarks.json")
               for u in requests), requests
    assert r["heads"] == ["Champion", "CS@10", "Gold@10", "Gold@15", "KP%",
                          "Lvl@10", "Games"]
    assert len(r["rows"]) == 104
    for src, got in zip(body["rows"], r["rows"], strict=True):
        cid = src["champion"]
        assert got["name"] == _NAMES[cid], (cid, got["name"])
        assert got["img"].endswith(f"/img/champion/{cid}.png"), got["img"]
        assert got["games"] == str(src["games"])
        assert got["nameFs"] >= 16, got
        for key, cell in zip(metrics, got["cells"], strict=True):
            s = src["stats"][key]
            whole = key in _GOLD
            p50, lo, hi = (_fmt(s[f], whole) for f in ("p50", "p25", "p75"))
            assert cell["p50"] == p50, (cid, key, cell)
            assert cell["range"] == f"{lo}-{hi}", (cid, key, cell)
            assert cell["sr"] == [f"spread {lo} to {hi}"], (cid, key, cell)
            assert cell["title"] == f"p25 {lo} - p75 {hi}, n={s['n']}", cell
            assert cell["p50Fs"] >= 16, cell
    vayne = r["rows"][0]["cells"]
    assert [c["p50"] for c in vayne] == ["36", "7201", "10487", "56", "11"]
    assert vayne[1]["range"] == "4251-8289", vayne[1]
    assert vayne[0]["range"] == "22-47.8", vayne[0]
    assert "SR baselines" in r["caption"], r["caption"]
    assert r["capFs"] >= 16, r
    # The caption heads the table, and it, the column heads and the first
    # row sit above the fold (below 104 rows it was about 6300 px down).
    assert r["capBottom"] <= r["headTop"], r
    assert r["headBottom"] <= r["vh"] and r["firstRowBottom"] <= r["vh"], r
    assert r["overflow"] <= 0, r["overflow"]
    assert not errors, errors[:3]


@pytest.mark.parametrize("mode", ["aram", "arena"])
def test_an_empty_mode_reads_its_own_empty_state(mock_server, pw_browser,
                                                 mode):
    ctx, page, errors, requests, _ = _open(mock_server, pw_browser)
    try:
        page.wait_for_selector("#bi-bench-mount .cb-table", timeout=10_000)
        page.click(f"#bi-bench-mount .cb-mode-btn[data-cb-mode='{mode}']")
        page.wait_for_selector("#bi-bench-mount .cb-empty", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert r["selected"] == mode
    assert r["empty"] == f"No {mode.upper()} benchmark data yet.", r
    assert r["rows"] == [] and r["caption"] is None, r
    assert any(u.endswith(f"/data/ui_mock/champ_benchmarks_{mode}.json")
               for u in requests), requests
    assert not errors, errors[:3]


def test_a_table_painted_before_the_index_gains_display_names(mock_server,
                                                              pw_browser):
    ctx, page, errors, _, held = _open(mock_server, pw_browser,
                                       hold_index=True)
    try:
        page.wait_for_selector("#bi-bench-mount .cb-table", timeout=10_000)
        before = page.evaluate(_READ)
        assert len(held) == 1, "the champion index request was not held"
        held[0].continue_()
        page.wait_for_function("window.__s144u570Ready === true",
                               timeout=10_000)
        page.wait_for_function(
            "[...document.querySelectorAll('#bi-bench-mount .cb-champ-name')]"
            ".some((n) => n.textContent === \"Kai'Sa\")", timeout=5_000)
        after = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    names_before = {x["name"] for x in before["rows"]}
    # Before the index the name falls back to the id, never blank.
    assert "Kaisa" in names_before and "" not in names_before
    body = _load("sr")
    assert [x["name"] for x in after["rows"]] == [
        _NAMES[r["champion"]] for r in body["rows"]]
    assert after["selected"] == "sr"
    assert not errors, errors[:3]
