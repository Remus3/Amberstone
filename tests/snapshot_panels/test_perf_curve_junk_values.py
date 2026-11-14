"""
tests/snapshot_panels/test_perf_curve_junk_values.py
S144-U-418 (s144 uiux): the Build Insights Game Flow chart never paints
markup, "NaN", "Infinity", "[object Object]" or a false amount from a
payload value that is not a number.

WHY. web/js/panels/perf_curve.js wrote the route's numbers into the page
as they came (the S144-U-417 defect class, filed as a FUTURE by cycle
415). MEASURED on the prior tree (headless Chromium,
/?ui_mock=1#build-insights, Game Flow tab, 1920x920, the fixture
replaced by a raw JSON body): the caption wrote `n_games` and
`min_games_n` unescaped, so a string count rendered as MARKUP inside the
caption; a minute whose win_avg / loss_avg was a non-numeric string or an
object passed the null check, so yMax went NaN and both polylines and the
y-axis labels carried "NaN"; a JSON 1e400 average set yMax to Infinity and
flattened every other point onto the axis; a junk minute put "NaN" into
the points and the img's name; and the hidden list read a junk average as
a false "0 gold", because _amount turned it into 0.

Fix: one finite-number reader (_finite, the build_insights.js and
duration_winrate.js reader). Every row reaches the chart through _rows: a
row whose minute is not a whole number >= 0 is dropped (it has no place on
the axis), rows are kept in minute order, and a series average that is not
a finite amount >= 0 (cumulative gold and CS never go negative) is null -
not drawn, and "not available" in the hidden list, exactly like a minute
too thin to trust. An unreadable `n_games` drops the caption's count
instead of painting it, and the chart still draws when a minute has a
point; a real 0 keeps the empty state. An unreadable `min_games_n` reads
as the route's default 5 (core/perf_curve.py MIN_GAMES_N); a real 0 says
nothing is dropped, so the "Thin minutes" sentence is left out; a 1 reads
"under 1 game".

Drive path: /?ui_mock=1#build-insights, Game Flow opened through its real
tab button (the recipe of test_perf_curve_values_spoken), the fixture
fulfilled with raw text so it can carry 1e400. The base payload is the
stock fixture web/data/ui_mock/perf_curve.json (real-shaped values).
"""
import json
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web/data/ui_mock/perf_curve.json")

_READ = """() => {
  const host = document.getElementById('bi-flow-mount');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.pf-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const svg = host.querySelector('svg.pf-svg');
  const pts = (sel) => {
    const el = host.querySelector(sel);
    return el ? el.getAttribute('points') : null;
  };
  const cap = host.querySelector('.pf-caption');
  const empty = host.querySelector('.pf-empty');
  const list = host.querySelector('.pf-sr-list');
  return {
    svgName: svg ? svg.getAttribute('aria-label') : null,
    win: pts('.pf-line-win'),
    loss: pts('.pf-line-loss'),
    ylabs: svg ? [...svg.querySelectorAll('.pf-ylab')]
      .map((n) => n.textContent) : [],
    xEnd: svg ? (svg.querySelector('.pf-xlab-end') || {}).textContent : null,
    items: list ? [...list.querySelectorAll('li')]
      .map((n) => n.textContent) : [],
    caption: cap ? vis(cap) : null,
    captionSr: cap ? [...cap.querySelectorAll('.pf-sr')]
      .map((n) => n.textContent) : [],
    empty: empty ? vis(empty) : null,
    injected: host.querySelectorAll('b, i, img, script').length,
    text: host.textContent,
    html: host.innerHTML,
  };
}"""


def _base():
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _text(doc, raw=None):
    """A raw JSON payload; `raw` maps a json string token to a literal."""
    text = json.dumps(doc)
    for token, literal in (raw or {}).items():
        text = text.replace(json.dumps(token), literal, 1)
    return text


def _read(mock_server, pw_browser, text, ready=".pf-svg"):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/perf_curve.json",
               lambda route: route.fulfill(status=200,
                                           content_type="application/json",
                                           body=text))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='flow']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='flow']")
        page.wait_for_selector(f"#bi-flow-mount {ready}", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#bi-flow-mount").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _clean(r, snap):
    for bad in ("NaN", "Infinity", "[object", "undefined", "null"):
        assert bad not in r["text"], (bad, r["text"])
        assert bad not in r["html"], (bad, r["html"][:400])
        assert bad not in snap, (bad, snap)
    assert r["injected"] == 0, r


def _npts(points):
    return len(points.split()) if points else 0


def test_a_string_count_never_renders_as_markup(mock_server, pw_browser):
    doc = _base()
    doc["n_games"] = "<b>2004</b>"
    doc["min_games_n"] = "<i>9</i>"
    r, snap, errors = _read(mock_server, pw_browser, _text(doc))
    _clean(r, snap)
    assert "<b>" not in r["text"] and "<i>" not in r["text"], r["text"]
    assert "n=" not in r["caption"], r["caption"]
    assert "Thin minutes (under 5 games) are dropped." in r["caption"], r
    assert r["captionSr"] == [], r["captionSr"]
    assert _npts(r["win"]) == 35 and _npts(r["loss"]) == 33, r
    assert not errors, errors[:3]


def test_an_object_or_infinite_count_paints_no_count(mock_server, pw_browser):
    for literal in ('{"x": 1}', "1e400", '"abc"', "-4"):
        doc = _base()
        doc["n_games"] = "__N__"
        r, snap, errors = _read(mock_server, pw_browser,
                                _text(doc, raw={"__N__": literal}))
        _clean(r, snap)
        assert "n=" not in r["caption"], (literal, r["caption"])
        assert r["caption"].startswith(
            "Average cumulative gold per minute over your own ARAM games, "
            "split by result."), (literal, r["caption"])
        assert not errors, (literal, errors[:3])


def test_an_unreadable_count_still_draws_the_curve(mock_server, pw_browser):
    doc = _base()
    doc["n_games"] = None
    r, snap, errors = _read(mock_server, pw_browser, _text(doc))
    _clean(r, snap)
    assert r["empty"] is None, r
    assert _npts(r["win"]) == 35 and _npts(r["loss"]) == 33, r
    assert not errors, errors[:3]


def test_a_real_zero_count_keeps_the_empty_state(mock_server, pw_browser):
    doc = _base()
    doc["n_games"] = 0
    r, snap, errors = _read(mock_server, pw_browser, _text(doc),
                            ready=".pf-empty")
    _clean(r, snap)
    assert r["empty"] == (
        "Not enough ARAM games with timeline data tracked yet."), r
    assert r["win"] is None and r["loss"] is None, r
    assert not errors, errors[:3]


def test_a_junk_average_reads_as_not_available(mock_server, pw_browser):
    doc = _base()
    m = doc["minutes"]
    m[10]["win_avg"] = "x"
    m[15]["loss_avg"] = {"v": 1}
    m[20]["win_avg"] = "__INF__"
    m[25]["loss_avg"] = -300.0
    r, snap, errors = _read(mock_server, pw_browser,
                            _text(doc, raw={"__INF__": "1e400"}))
    _clean(r, snap)
    # Each junk value is a gap in its line, not a point on the axis.
    assert _npts(r["win"]) == 33, r["win"]
    assert _npts(r["loss"]) == 31, r["loss"]
    # The y axis still tops out at the real maximum.
    assert r["ylabs"] == ["25.0k", "12.5k", "0"], r["ylabs"]
    by = {it.split(":")[0]: it for it in r["items"]}
    assert by["10 minutes"].startswith("10 minutes: wins not available, "
                                       "losses "), by["10 minutes"]
    assert by["15 minutes"].endswith("losses not available"), by
    assert by["20 minutes"].startswith("20 minutes: wins not available, "), by
    assert by["25 minutes"].endswith("losses not available"), by
    # No junk value is spoken as a false "0 gold".
    assert not [it for it in r["items"]
                if re.search(r"(wins|losses) 0 gold", it)], r["items"]
    assert not errors, errors[:3]


def test_a_junk_minute_drops_its_row(mock_server, pw_browser):
    doc = _base()
    m = doc["minutes"]
    m[3]["minute"] = "x"
    m[7]["minute"] = "__INF__"
    m[12]["minute"] = -1
    m[17]["minute"] = 2.5
    m[20]["minute"] = None
    m.append("junk row")
    r, snap, errors = _read(mock_server, pw_browser,
                            _text(doc, raw={"__INF__": "1e400"}))
    _clean(r, snap)
    assert r["svgName"] == (
        "Average gold per minute, wins vs losses, from 0 to 34 minutes"), r
    assert r["xEnd"] == "34:00", r
    assert _npts(r["win"]) == 30 and _npts(r["loss"]) == 28, r
    mins = [it.split(":")[0] for it in r["items"]]
    # Minute 20 (a checkpoint) was one of the junk rows, so it is not read.
    assert mins == ["5 minutes", "10 minutes", "15 minutes", "25 minutes",
                    "30 minutes", "34 minutes"], mins
    assert not errors, errors[:3]


def test_out_of_order_minutes_draw_in_minute_order(mock_server, pw_browser):
    doc = _base()
    real, _s, _e = _read(mock_server, pw_browser, _text(doc))
    doc["minutes"] = list(reversed(doc["minutes"]))
    r, snap, errors = _read(mock_server, pw_browser, _text(doc))
    _clean(r, snap)
    assert r["win"] == real["win"] and r["loss"] == real["loss"], r
    assert r["items"] == real["items"], r["items"]
    assert not errors, errors[:3]


def test_a_numeric_string_value_still_reads_as_a_number(mock_server,
                                                        pw_browser):
    doc = _base()
    real, _s, _e = _read(mock_server, pw_browser, _text(doc))
    m = doc["minutes"]
    m[5]["minute"] = "5"
    m[5]["win_avg"] = str(m[5]["win_avg"])
    doc["n_games"] = "2004"
    r, snap, errors = _read(mock_server, pw_browser, _text(doc))
    _clean(r, snap)
    assert r["win"] == real["win"], r["win"]
    assert r["items"] == real["items"], r["items"]
    assert "(n=2004)," in r["caption"], r["caption"]
    assert not errors, errors[:3]


def test_the_thin_minute_threshold_reads_its_real_value(mock_server,
                                                        pw_browser):
    doc = _base()
    doc["min_games_n"] = 1
    r, snap, errors = _read(mock_server, pw_browser, _text(doc))
    _clean(r, snap)
    assert r["caption"].endswith(
        "Thin minutes (under 1 game) are dropped."), r["caption"]
    doc["min_games_n"] = 0
    r, snap, errors = _read(mock_server, pw_browser, _text(doc))
    _clean(r, snap)
    assert "Thin minutes" not in r["caption"], r["caption"]
    assert r["caption"].endswith("stalling there."), r["caption"]
    assert not errors, errors[:3]


def test_a_real_payload_paints_as_before(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _text(_base()))
    _clean(r, snap)
    assert _npts(r["win"]) == 35 and _npts(r["loss"]) == 33, r
    assert r["ylabs"] == ["25.0k", "12.5k", "0"], r["ylabs"]
    assert "(n=2004)," in r["caption"], r["caption"]
    assert r["captionSr"] == ["(2004 games),"], r["captionSr"]
    assert r["caption"].endswith(
        "Thin minutes (under 5 games) are dropped."), r["caption"]
    assert r["items"][-1] == (
        "34 minutes: wins 25,006 gold, losses not available"), r["items"]
    assert not errors, errors[:3]
