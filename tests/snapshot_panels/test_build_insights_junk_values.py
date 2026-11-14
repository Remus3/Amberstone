"""
tests/snapshot_panels/test_build_insights_junk_values.py
S144-U-408 (s144 uiux): a Build Insights WPA table row whose residual, win
rate, expected win probability or count is not a number never paints
"NaN", "Infinity", "[object Object]", a false "+0.00" / "0.0%" or markup.

WHY. web/js/panels/build_insights.js painted every row value straight
through Number(): _confCellHtml took `it.wpa || 0` into _signedPP, so a
string residual painted "NaN" in red with a down triangle (wpa >= 0 is
false for NaN) and a JSON 1e400 painted "+Infinity"; a missing residual
painted a green "+0.00" (a measurement nobody made); _pct painted "NaN%"
for a missing expected / observed win rate and "0.0%" for a null one; the
count cell wrote `it.n` unescaped, so a string count rendered as MARKUP;
_sortRows ranked a junk residual as 0, ahead of every negative row in the
default descending sort; and the takeaway rail's _shrunkScore scored a junk
row as 0, so with every real mover negative the junk row was crowned
STRONGEST with a "NaNpp" figure. The U-406 cycle filed the painted "NaN"
as FUTURE (its own test comment).

Fix: one finite-number reader (_finite: a finite number or a numeric
string, else null). A residual that is not one paints the "-" no-data
sentinel (operator-approved) in a neutral bi-na class (no triangle, no
good / bad hue) beside the hidden "not available, <conf> confidence"; a
non-number win rate / expected WP / count paints "-" aria-hidden beside a
hidden "not available"; a count is always painted from a number, never
from the payload's own text; rows whose sort key is not a number sort LAST
in both directions; the rail ranks finite movers only.

Drive path: /?ui_mock=1#build-insights, Items tab, the fixture replaced by
a raw JSON body (raw so it can carry 1e400, which JSON.parse reads as
Infinity).
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_UP, _DN = chr(0x25B2), chr(0x25BC)

_READ = """() => {
  const mount = document.getElementById('bi-table-mount');
  const rail = document.getElementById('bi-summary-items');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.bi-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const srs = (el) => [...el.querySelectorAll('.bi-sr')]
    .map((n) => n.textContent);
  const rows = [...mount.querySelectorAll('tbody tr')].map((tr) => {
    const w = tr.querySelector('td.bi-c-wpa');
    const val = w.querySelector('.bi-wpa-val');
    const cell = (sel) => {
      const td = tr.querySelector(sel);
      return {vis: vis(td), sr: srs(td)};
    };
    return {
      name: vis(tr.querySelector('.bi-item-name')),
      wpaVis: vis(val), wpaSr: srs(w), wpaCls: val.className,
      glyph: getComputedStyle(val, '::before').content,
      color: getComputedStyle(val).color,
      segColors: [...w.querySelectorAll('.bi-seg.is-on')]
        .map((s) => getComputedStyle(s).backgroundColor),
      offColor: (() => {
        const off = w.querySelector('.bi-seg:not(.is-on)');
        return off ? getComputedStyle(off).backgroundColor : null;
      })(),
      confTitle: w.querySelector('.bi-conf').getAttribute('title'),
      n: cell('td.bi-c-n'), exp: cell('td.bi-c-exp'), wr: cell('td.bi-c-wr'),
      elements: tr.querySelectorAll('b, img:not(.bi-item-icon), script')
        .length,
    };
  });
  const blocks = rail ? [...rail.querySelectorAll('.bi-sum-block')].map(
    (b) => ({kind: vis(b.querySelector('.bi-sum-kind')),
             name: vis(b.querySelector('.bi-sum-name')),
             pp: vis(b.querySelector('.bi-sum-pp')),
             n: vis(b.querySelector('.bi-sum-n'))})) : [];
  return {rows, blocks,
          text: mount.textContent + ' ' + (rail ? rail.textContent : ''),
          baseColor: getComputedStyle(mount).color};
}"""


def _row(n, wpa, name, **extra):
    base = {"item_id": 1000 + len(name), "name": name, "n": n,
            "observed_winrate": 0.5, "expected_winrate": 0.5, "wpa": wpa,
            "wpa_shrunk": wpa * n / (n + 5)}
    base.update(extra)
    return base


def _body_text(rows, raw=None):
    """A raw JSON payload; `raw` maps a row name to (field, json literal)."""
    text = json.dumps({"ok": True, "min_n": 5, "items": rows})
    for name, (field, literal) in (raw or {}).items():
        doc = json.loads(text)
        for r in doc["items"]:
            if r["name"] == name:
                r[field] = "__RAW__"
        text = json.dumps(doc).replace('"__RAW__"', literal, 1)
    return text


def _open(mock_server, pw_browser, text, click_wpa=False):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/build_insights.json",
               lambda route: route.fulfill(status=200,
                                           content_type="application/json",
                                           body=text))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='items']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='items']")
        page.wait_for_selector("#bi-table-mount tbody tr", timeout=10_000)
        if click_wpa:
            page.click("#bi-table-mount th[data-sort='wpa'] .bi-sort-btn")
            page.wait_for_selector(
                "#bi-table-mount th[data-sort='wpa'][aria-sort='ascending']",
                timeout=5_000)
        r = page.evaluate(_READ)
        snap = page.locator("#bi-pane-items").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


# Every real mover is negative, so a junk residual read as 0 outranks them
# all (sort and rail) on the prior tree.
_JUNK = [
    _row(107, -0.0204, "Real A"),
    _row(30, -0.0419, "Real B"),
    dict(_row(30, 0.0, "Junk String"), wpa="x", wpa_shrunk="x"),
    _row(30, 0.0, "Junk Inf"),
    dict(_row(30, 0.0, "Junk Missing"), wpa_shrunk=None),
]


def _junk_text():
    rows = [dict(r) for r in _JUNK]
    del rows[4]["wpa"]
    return _body_text(rows, raw={"Junk Inf": ("wpa", "1e400")})


def _by_name(r):
    return {x["name"]: x for x in r["rows"]}


def test_no_junk_text_is_painted(mock_server, pw_browser):
    r, snap, errors = _open(mock_server, pw_browser, _junk_text())
    for bad in ("NaN", "Infinity", "[object", "undefined"):
        assert bad not in r["text"], (bad, r["text"])
        assert bad not in snap, (bad, snap)
    assert not errors, errors[:3]


def test_a_junk_residual_paints_the_no_data_sentinel(mock_server, pw_browser):
    r, snap, errors = _open(mock_server, pw_browser, _junk_text())
    rows = _by_name(r)
    for name in ("Junk String", "Junk Inf", "Junk Missing"):
        x = rows[name]
        assert x["wpaVis"] == "-", (name, x)
        assert x["wpaSr"] == ["not available, good confidence"], (name, x)
        assert "bi-pos" not in x["wpaCls"] and "bi-neg" not in x["wpaCls"], x
        assert "bi-na" in x["wpaCls"], x
        # No status triangle and no good / bad hue for a value nobody has.
        assert x["glyph"] in ("none", "normal"), (name, x["glyph"])
        assert x["color"] != rows["Real A"]["color"], (name, x)
        assert set(x["segColors"]) != set(rows["Real A"]["segColors"]), x
        # The confidence bar still says the count: lit segments differ
        # from unlit ones.
        assert x["segColors"] and x["offColor"] not in x["segColors"], x
    assert '- cell "not available, good confidence"' in snap, snap
    assert _UP not in snap and _DN not in snap, snap
    assert not errors, errors[:3]


def test_a_real_residual_still_paints_as_before(mock_server, pw_browser):
    r, _, errors = _open(mock_server, pw_browser, _junk_text())
    rows = _by_name(r)
    assert rows["Real A"]["wpaVis"] == "-2.04", rows["Real A"]
    assert "bi-neg" in rows["Real A"]["wpaCls"], rows["Real A"]
    assert rows["Real A"]["wpaSr"] == [
        "minus 2.04 percentage points, high confidence"], rows["Real A"]
    assert rows["Real A"]["exp"] == {"vis": "50.0%", "sr": []}
    assert rows["Real A"]["n"] == {"vis": "107", "sr": []}
    assert not errors, errors[:3]


def test_junk_residuals_sort_last_both_ways(mock_server, pw_browser):
    text = _junk_text()
    r, _, errors = _open(mock_server, pw_browser, text)
    names = [x["name"] for x in r["rows"]]
    assert names[:2] == ["Real A", "Real B"], names
    assert set(names[2:]) == {"Junk String", "Junk Inf", "Junk Missing"}
    r2, _, errors2 = _open(mock_server, pw_browser, text, click_wpa=True)
    names2 = [x["name"] for x in r2["rows"]]
    assert names2[:2] == ["Real B", "Real A"], names2
    assert set(names2[2:]) == {"Junk String", "Junk Inf", "Junk Missing"}
    assert not errors and not errors2, (errors + errors2)[:3]


def test_the_rail_ranks_real_movers_only(mock_server, pw_browser):
    r, _, errors = _open(mock_server, pw_browser, _junk_text())
    assert [(b["kind"], b["name"], b["pp"]) for b in r["blocks"]] == [
        ("STRONGEST", "Real A", "-2.04pp"),
        ("WEAKEST", "Real B", "-4.19pp"),
    ], r["blocks"]
    assert not errors, errors[:3]


def test_junk_rates_and_counts_say_not_available(mock_server, pw_browser):
    rows = [
        _row(107, 0.0956, "Real A"),
        dict(_row(30, 0.01, "Null Exp"), expected_winrate=None),
        _row(30, 0.01, "Missing Rates"),
        dict(_row(30, 0.01, "Str Rate"), observed_winrate="abc"),
        dict(_row(30, 0.01, "Markup Count"), n="<b>9</b>"),
        dict(_row(30, 0.01, "Obj Count"), n={"a": 1}),
    ]
    del rows[2]["expected_winrate"]
    del rows[2]["observed_winrate"]
    r, snap, errors = _open(mock_server, pw_browser, _body_text(rows))
    by = _by_name(r)
    na = {"vis": "-", "sr": ["not available"]}
    assert by["Null Exp"]["exp"] == na, by["Null Exp"]
    assert by["Null Exp"]["wr"] == {"vis": "50.0%", "sr": []}
    assert by["Missing Rates"]["exp"] == na, by["Missing Rates"]
    assert by["Missing Rates"]["wr"] == na, by["Missing Rates"]
    assert by["Str Rate"]["wr"] == na, by["Str Rate"]
    for name in ("Markup Count", "Obj Count"):
        x = by[name]
        assert x["n"] == na, (name, x)
        assert x["elements"] == 0, (name, x)
        assert x["confTitle"] == "sample confidence (no count)", (name, x)
        assert x["wpaSr"] == ["plus 1.00 percentage points, low confidence"]
    assert "<b>" not in r["text"] and "9" not in by["Markup Count"]["n"]["vis"]
    assert '- cell "not available"' in snap, snap
    assert not errors, errors[:3]


def test_a_numeric_string_still_reads_as_a_number(mock_server, pw_browser):
    rows = [_row(107, 0.0956, "Real A"),
            dict(_row(30, 0.0, "Str Num"), wpa="0.0312", n="30",
                 expected_winrate="0.5")]
    r, _, errors = _open(mock_server, pw_browser, _body_text(rows))
    x = _by_name(r)["Str Num"]
    assert x["wpaVis"] == "+3.12" and "bi-pos" in x["wpaCls"], x
    assert x["n"] == {"vis": "30", "sr": []}, x
    assert x["exp"] == {"vis": "50.0%", "sr": []}, x
    assert not errors, errors[:3]
