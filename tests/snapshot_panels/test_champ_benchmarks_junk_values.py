"""
tests/snapshot_panels/test_champ_benchmarks_junk_values.py
S144-U-421 (s144 uiux): the Build Insights Benchmarks table never paints
markup, a false number or a broken row from a payload value that is not
a number or not a name, reads the route's real min-games threshold, and
repaints when a refresh changes only that threshold.

WHY. web/js/panels/champ_benchmarks.js wrote the route's values into the
page as they came. MEASURED on the prior tree with this file (headless
Chromium, /?ui_mock=1#build-insights, Benchmarks tab, 1920x920, the
fixture replaced by a raw JSON body):
- a median (p50) that was a junk string or a JSON 1e400 passed the null
  check and painted a bare "-" with no "not available" and a tooltip
  quoting the spread as if the median were there; a p50 of true painted
  "1" and an empty string painted "0" (Number() coercion), numbers nobody
  measured; a p25 / p75 of true / "" painted the spread "1-0";
- a games count or a stat n that was junk, negative or 1e10 painted
  "0", "-3" or "1410065408" (the `| 0` int32 wrap);
- a champion that was not text painted "[object Object]" and asked for
  "[object Object].png"; a champion holding a double quote broke out of
  the icon's src attribute and added an attribute of its own;
- min_games was written into the caption unescaped, so a string
  threshold rendered as MARKUP; a real 0 read as 3 (`|| 3`) and a 1 read
  "under 1 games";
- a null n hid every row behind "No SR benchmark data yet."; a rows value
  that was not a list, or a null row, threw and the tab read "Benchmark
  stats unavailable.";
- the repaint signature keyed on the rows and n only, so a refetch whose
  only change was min_games kept the stale caption on screen.

Fix (the duration_winrate.js S144-U-417 / U-419 pattern): one finite-number
reader (_finite: a finite number or a numeric string, else null) and a
count reader (a number >= 0 rounded down, else null). A p50 that is not a
number is the "-" / "not available" cell; a p25 / p75 that is not one is
"spread not available"; an unreadable stat n leaves the tooltip's n out;
an unreadable games count paints "-" beside a hidden "not available"; a
champion that is not a non-empty string paints "-" beside a hidden
"champion not available", and the icon is drawn only for a plain slug
(build_insights.js _SAFE_SPELL_SLUG); non-object rows are skipped and a
rows value that is not a list is the empty state; an unreadable n defers
to the rows; an unreadable min_games reads as the route default 3
(dashboard/routes_champ_benchmarks.py MIN_GAMES), a real 0 drops the
"hidden" clause, 1 reads "1 game"; min_games keys the repaint signature.

Drive path: /?ui_mock=1#build-insights, Benchmarks opened through its real
tab button (the recipe of test_champ_benchmarks_cell_spoken), the fixture
fulfilled with raw text so it can carry 1e400.
"""
import copy
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

# S144-U-570: a test-owned shape body (the retired hand-written mock), not
# the measured ?ui_mock=1 fixture, so these cases keep their five rows.
_FIXTURE = (Path(__file__).resolve().parents[2]
            / "tests/fixtures/champ_benchmarks_shapes.json")
_REAL = json.loads(_FIXTURE.read_text(encoding="utf-8"))

_READ = """() => {
  const host = document.getElementById('bi-bench-mount');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.cb-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const srs = (el) => [...el.querySelectorAll('.cb-sr')]
    .map((n) => n.textContent);
  const rows = [...host.querySelectorAll('tbody tr')].map((tr) => {
    const name = tr.querySelector('.cb-c-champ');
    const games = tr.querySelector('.cb-games');
    const img = tr.querySelector('img');
    return {
      champ: vis(name), champSr: srs(name),
      img: img ? img.getAttribute('src') : null,
      games: vis(games), gamesSr: srs(games),
      cells: [...tr.querySelectorAll('td.cb-stat')].map((td) => ({
        text: vis(td), sr: srs(td), title: td.getAttribute('title'),
        dim: td.classList.contains('cb-dim'),
      })),
    };
  });
  const cap = host.querySelector('.cb-caption');
  const empty = host.querySelector('.cb-empty');
  return {
    rows, text: host.textContent,
    caption: cap ? cap.textContent.replace(/\\s+/g, ' ').trim() : null,
    empty: empty ? empty.textContent : null,
    injected: host.querySelectorAll('b, [data-injected]').length,
  };
}"""


def _body(**top):
    b = copy.deepcopy(_REAL)
    b.update(top)
    return b


def _text(body):
    return json.dumps(body)


def _stat(body, row, key, **fields):
    body["rows"][row]["stats"][key].update(fields)
    return body


def _open(mock_server, pw_browser, text):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/champ_benchmarks.json",
        lambda route: route.fulfill(status=200,
                                    content_type="application/json",
                                    body=text),
    )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='bench']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='bench']")
    return ctx, page, errors


def _read(mock_server, pw_browser, text, ready=".cb-table"):
    ctx, page, errors = _open(mock_server, pw_browser, text)
    try:
        page.wait_for_selector(f"#bi-bench-mount {ready}", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return r, errors


def _clean(r):
    for bad in ("NaN", "Infinity", "[object Object]", "undefined", "null",
                "1410065408"):
        assert bad not in r["text"], (bad, r["text"])
    assert r["injected"] == 0, r["text"]


def _na(cell):
    assert cell["text"] == "-", cell
    assert cell["sr"] == ["not available"], cell
    assert cell["dim"], cell


def test_the_real_shapes_paint_as_before(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _text(_REAL))
    _clean(r)
    assert [x["champ"] for x in r["rows"]] == [
        "Jinx", "Lux", "Ezreal", "Brand", "Sona"], r["rows"]
    assert [x["games"] for x in r["rows"]] == [
        "42", "31", "24", "17", "9"], r["rows"]
    jinx = r["rows"][0]
    assert jinx["img"].endswith("/img/champion/Jinx.png"), jinx
    assert jinx["champSr"] == [] and jinx["gamesSr"] == [], jinx
    assert jinx["cells"][0] == {
        "text": "54-6", "sr": ["spread 4 to 6"],
        "title": "p25 4 - p75 6, n=42", "dim": False}, jinx["cells"][0]
    _na(r["rows"][3]["cells"][2])
    assert ("Each cell pairs with its Games sample; champions under 3 "
            "games are hidden (too thin to trust)." in r["caption"]), \
        r["caption"]
    assert not errors, errors[:3]


def test_a_junk_median_is_not_available(mock_server, pw_browser):
    body = _body()
    for i, junk in enumerate(["abc", {"x": 1}, True, "", [5]]):
        _stat(body, 0, _REAL["metrics"][i], p50=junk)
    text = _text(body).replace('"p50": "abc"', '"p50": 1e400', 1)
    r, errors = _read(mock_server, pw_browser, text)
    _clean(r)
    for cell in r["rows"][0]["cells"]:
        _na(cell)
        assert cell["title"] is None, cell
    assert r["rows"][1]["cells"][0]["text"] == "43-5", r["rows"][1]
    assert not errors, errors[:3]


def test_a_numeric_string_median_still_reads(mock_server, pw_browser):
    body = _stat(_body(), 0, "cs_at_10", p50="5.5", p25="4", p75="6")
    r, errors = _read(mock_server, pw_browser, _text(body))
    cell = r["rows"][0]["cells"][0]
    assert cell["text"] == "5.54-6", cell
    assert cell["sr"] == ["spread 4 to 6"], cell
    assert not errors, errors[:3]


def test_a_junk_spread_bound_is_spread_not_available(mock_server,
                                                     pw_browser):
    body = _body()
    _stat(body, 0, "cs_at_10", p25=True, p75="")
    _stat(body, 0, "gold_at_10", p25="abc")
    _stat(body, 0, "gold_at_15", p75={"x": 1})
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    for cell, p50 in zip(r["rows"][0]["cells"][:3], ("5", "3520", "5410")):
        assert cell["text"] == p50, cell
        assert cell["sr"] == [], cell
        assert cell["title"].startswith("spread not available"), cell
    assert not errors, errors[:3]


def test_a_junk_stat_n_leaves_the_tooltip_count_out(mock_server, pw_browser):
    body = _body()
    _stat(body, 0, "cs_at_10", n="abc")
    _stat(body, 0, "gold_at_10", n=-3)
    _stat(body, 0, "gold_at_15", n=1e10)
    _stat(body, 0, "kill_participation_pct", n="17")
    r, errors = _read(mock_server, pw_browser, _text(body))
    cells = r["rows"][0]["cells"]
    assert [c["title"] for c in cells[:4]] == [
        "p25 4 - p75 6", "p25 3310 - p75 3740",
        "p25 5050 - p75 5780, n=10000000000",
        "p25 57 - p75 71, n=17"], cells
    assert not errors, errors[:3]


def test_a_junk_games_count_is_not_a_count(mock_server, pw_browser):
    body = _body()
    for i, junk in enumerate(["abc", -3, 1e10, True]):
        body["rows"][i]["games"] = junk
    body["rows"][4]["games"] = "9"
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    games = [(x["games"], x["gamesSr"]) for x in r["rows"]]
    assert games == [
        ("-", ["not available"]), ("-", ["not available"]),
        ("10000000000", []), ("-", ["not available"]), ("9", [])], games
    assert not errors, errors[:3]


def test_a_champion_that_is_not_a_name_paints_no_false_name(mock_server,
                                                           pw_browser):
    body = _body()
    body["rows"][0]["champion"] = {"x": 1}
    body["rows"][1]["champion"] = None
    body["rows"][2]["champion"] = ""
    body["rows"][3]["champion"] = 'Brand" data-injected="1'
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    for x in r["rows"][:3]:
        assert x["champ"] == "-", x
        assert x["champSr"] == ["champion not available"], x
        assert x["img"] is None, x
    odd = r["rows"][3]
    assert odd["champ"] == 'Brand" data-injected="1', odd
    assert odd["img"] is None, odd
    assert r["rows"][4]["img"].endswith("/img/champion/Sona.png"), r["rows"]
    assert not errors, errors[:3]


def test_a_markup_threshold_never_renders_as_markup(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser,
                      _text(_body(min_games="<b>9</b>")))
    _clean(r)
    assert "champions under 3 games are hidden" in r["caption"], r["caption"]
    assert not errors, errors[:3]


def test_a_real_zero_threshold_drops_the_hidden_clause(mock_server,
                                                      pw_browser):
    r, errors = _read(mock_server, pw_browser, _text(_body(min_games=0)))
    assert "under" not in r["caption"], r["caption"]
    assert "Each cell pairs with its Games sample." in r["caption"], \
        r["caption"]
    assert not errors, errors[:3]


def test_other_thresholds_read_their_real_value(mock_server, pw_browser):
    r1, e1 = _read(mock_server, pw_browser, _text(_body(min_games=1)))
    r7, e7 = _read(mock_server, pw_browser, _text(_body(min_games="7")))
    assert "champions under 1 game are hidden" in r1["caption"], r1["caption"]
    assert "champions under 7 games are hidden" in r7["caption"], \
        r7["caption"]
    assert not e1 and not e7, (e1 + e7)[:3]


def test_an_unreadable_n_defers_to_the_rows(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _text(_body(n=None)))
    assert len(r["rows"]) == 5, r
    r2, e2 = _read(mock_server, pw_browser, _text(_body(n="5")))
    assert len(r2["rows"]) == 5, r2
    r0, e0 = _read(mock_server, pw_browser, _text(_body(n=0)),
                   ready=".cb-empty")
    assert r0["empty"] == "No SR benchmark data yet.", r0
    assert not errors and not e2 and not e0, (errors + e2 + e0)[:3]


def test_junk_containers_paint_no_error(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser,
                      _text(_body(rows={"a": 1})), ready=".cb-empty")
    assert r["empty"] == "No SR benchmark data yet.", r
    body = _body()
    body["rows"].insert(1, None)
    body["rows"].insert(3, "Lux")
    body["rows"][0]["stats"] = "abc"
    r2, e2 = _read(mock_server, pw_browser, _text(body))
    _clean(r2)
    assert [x["champ"] for x in r2["rows"]] == [
        "Jinx", "Lux", "Ezreal", "Brand", "Sona"], r2["rows"]
    for cell in r2["rows"][0]["cells"]:
        _na(cell)
    assert not errors and not e2, (errors + e2)[:3]


def test_a_refresh_that_changes_only_the_threshold_repaints(mock_server,
                                                           pw_browser):
    """Payload A then B, identical but for min_games; the second fetch
    happens after the cache TTL (Date.now moved past 5 minutes) and a tab
    round trip, the panel's real refresh path."""
    bodies = [_text(_body(min_games=3)), _text(_body(min_games=9))]
    served: list[int] = []

    def _fulfil(route):
        i = min(len(served), len(bodies) - 1)
        served.append(i)
        route.fulfill(status=200, content_type="application/json",
                      body=bodies[i])

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/champ_benchmarks.json", _fulfil)
    tab = "#bi-tabs .bi-tab[data-bi-tab='{}']"
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(tab.format("bench"), timeout=10_000)
        page.click(tab.format("bench"))
        page.wait_for_selector("#bi-bench-mount .cb-caption",
                               timeout=10_000)
        first = page.evaluate(_READ)["caption"]
        page.evaluate("""() => {
          const real = Date.now.bind(Date);
          Date.now = () => real() + 6 * 60 * 1000;
        }""")
        page.click(tab.format("duration"))
        page.click(tab.format("bench"))
        page.wait_for_function("() => document.querySelector("
                               "'#bi-bench-mount .cb-caption')"
                               ".textContent.includes('under 9')",
                               timeout=5_000)
        second = page.evaluate(_READ)["caption"]
    finally:
        page.close()
        ctx.close()
    assert served == [0, 1], served
    assert "champions under 3 games" in first, first
    assert "champions under 9 games" in second, second
    assert "under 3" not in second, second
    assert not errors, errors[:3]
