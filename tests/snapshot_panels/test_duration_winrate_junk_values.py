"""
tests/snapshot_panels/test_duration_winrate_junk_values.py
S144-U-417 (s144 uiux): the Build Insights Game Length chart never paints
markup, "NaN", "Infinity", "[object Object]" or a false number from a
payload value that is not a number.

WHY. web/js/panels/duration_winrate.js wrote the route's numbers into the
page as they came. MEASURED on the prior tree (headless Chromium,
/?ui_mock=1#build-insights, Game Length tab, 1920x920, the fixture
replaced by a raw JSON body): the caption wrote `n` and `min_bucket_n`
unescaped, so a string count rendered as MARKUP (a <b> element inside the
caption) and an object count painted "(n=[object Object])"; a bucket
whose winrate was a non-numeric string, an object or a JSON 1e400 passed
the null check, so it painted "NaN%" / "Infinity%" and its bar got an
invalid width; the tendency chip averaged that NaN into its lean, so a
clearly late-leaning chart read "flat"; a bucket whose games was a string
or negative painted "n=0" / "n=-3" (a count nobody made); and a payload
with no readable `n` painted "Not enough ARAM games tracked yet." over
buckets that carry hundreds of games.

Fix: one finite-number reader (_finite: a finite number or a numeric
string, else null, the build_insights.js reader). A count is a
number >= 0 rounded down to a whole
number, or nothing. A winrate that is not a number is
the thin bucket's "-" / "not available" (no bar, no hue) and is left out
of the tendency lean; a games count that is not one paints "n=-" beside
the hidden "..., game count not available"; an unreadable `n` drops the
caption's count instead of painting it, and the chart still draws when a
bucket has games; an unreadable `min_bucket_n` reads as the route's
default 5 (core/duration_winrate.py MIN_BUCKET_N), as a missing one did.
Every number the panel paints comes from the reader, never from the
payload's own text.

Drive path: /?ui_mock=1#build-insights, Game Length opened through its
real tab button (the recipe of test_duration_winrate_row_spoken), the
fixture fulfilled with raw text so it can carry 1e400.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_READ = """() => {
  const host = document.getElementById('bi-duration-mount');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.dw-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const rows = [...host.querySelectorAll('.dw-row')].map((row) => {
    const val = row.querySelector('.dw-val');
    const fill = row.querySelector('.dw-fill');
    return {
      label: vis(row.querySelector('.dw-label')),
      val: vis(val),
      valSr: [...val.querySelectorAll('.dw-sr')].map((n) => n.textContent),
      valCls: val.className,
      fillStyle: fill.getAttribute('style'),
      fillW: fill.getBoundingClientRect().width,
    };
  });
  const cap = host.querySelector('.dw-caption');
  const chip = host.querySelector('.dw-chip');
  const empty = host.querySelector('.dw-empty');
  return {
    rows,
    caption: cap ? vis(cap) : null,
    captionSr: cap ? [...cap.querySelectorAll('.dw-sr')]
      .map((n) => n.textContent) : [],
    chip: chip ? vis(chip) : null,
    empty: empty ? vis(empty) : null,
    injected: host.querySelectorAll('b, i, img, script').length,
    text: host.textContent,
  };
}"""


def _bucket(label, lo, hi, games, winrate):
    return {"label": label, "lo_s": lo, "hi_s": hi,
            "wins": 0, "games": games, "winrate": winrate}


_REAL = [
    _bucket("<15m", 0, 900, 379, 40.0),
    _bucket("15-20m", 900, 1200, 849, 42.0),
    _bucket("20-25m", 1200, 1500, 575, 55.0),
    _bucket("25-30m", 1500, 1800, 199, 58.0),
]


def _text(buckets, n=2002, min_n=5, raw=None):
    """A raw JSON payload; `raw` maps a json path token to a literal."""
    doc = {"ok": True, "mode": "aram", "champion": None, "n": n,
           "min_bucket_n": min_n, "buckets": buckets}
    text = json.dumps(doc)
    for token, literal in (raw or {}).items():
        text = text.replace(json.dumps(token), literal, 1)
    return text


def _read(mock_server, pw_browser, text, ready=".dw-row"):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/duration_winrate.json",
               lambda route: route.fulfill(status=200,
                                           content_type="application/json",
                                           body=text))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='duration']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
        page.wait_for_selector(f"#bi-duration-mount {ready}", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#bi-duration-mount").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _clean(r, snap):
    for bad in ("NaN", "Infinity", "[object", "undefined", "null"):
        assert bad not in r["text"], (bad, r["text"])
        assert bad not in snap, (bad, snap)
    assert r["injected"] == 0, r


def _items(snap):
    return [ln.strip()[len("- listitem: "):] for ln in snap.splitlines()
            if ln.strip().startswith("- listitem: ")]


def test_a_string_count_never_renders_as_markup(mock_server, pw_browser):
    text = _text(_REAL, n="<b>2002</b>", min_n="<i>9</i>")
    r, snap, errors = _read(mock_server, pw_browser, text)
    _clean(r, snap)
    assert "<b>" not in r["text"] and "<i>" not in r["text"], r["text"]
    # No count is painted from the payload's own text, and the threshold
    # falls back to the route's default.
    assert "n=" not in r["caption"], r["caption"]
    assert "Buckets under 5 games" in r["caption"], r["caption"]
    assert r["captionSr"] == ["not available"], r["captionSr"]
    assert len(r["rows"]) == 4, r["rows"]
    assert not errors, errors[:3]


def test_an_object_or_infinite_count_paints_no_count(mock_server, pw_browser):
    for literal in ('{"x": 1}', "1e400", '"abc"', "-4"):
        text = _text(_REAL, n="__N__", raw={"__N__": literal})
        r, snap, errors = _read(mock_server, pw_browser, text)
        _clean(r, snap)
        assert "n=" not in r["caption"], (literal, r["caption"])
        assert r["caption"].startswith(
            "Win % by game length over your own ARAM games. "), (
            literal, r["caption"])
        assert not errors, (literal, errors[:3])


def test_an_unreadable_count_still_draws_the_buckets(mock_server, pw_browser):
    text = _text(_REAL, n=None)
    r, snap, errors = _read(mock_server, pw_browser, text)
    _clean(r, snap)
    assert r["empty"] is None, r
    assert [x["label"] for x in r["rows"]] == [
        "<15m", "15-20m", "20-25m", "25-30m"], r["rows"]
    assert "n=" not in r["caption"], r["caption"]
    assert not errors, errors[:3]


def test_a_real_zero_count_keeps_the_empty_state(mock_server, pw_browser):
    text = _text([], n=0)
    r, snap, errors = _read(mock_server, pw_browser, text, ready=".dw-empty")
    _clean(r, snap)
    assert r["empty"] == "Not enough ARAM games tracked yet.", r
    assert not errors, errors[:3]
    # A real zero wins over buckets that carry games: the route's count is
    # the authority when it is readable.
    r, snap, errors = _read(mock_server, pw_browser, _text(_REAL, n=0),
                            ready=".dw-empty")
    _clean(r, snap)
    assert r["empty"] == "Not enough ARAM games tracked yet.", r
    assert r["rows"] == [], r["rows"]
    assert not errors, errors[:3]


def test_a_junk_winrate_reads_as_not_available(mock_server, pw_browser):
    buckets = _REAL + [
        _bucket("30-35m", 1800, 2100, 50, "x"),
        _bucket("35-40m", 2100, 2400, 40, "__INF__"),
        _bucket("40m+", 2400, None, 30, {"v": 1}),
    ]
    text = _text(buckets, raw={"__INF__": "1e400"})
    r, snap, errors = _read(mock_server, pw_browser, text)
    _clean(r, snap)
    junk = r["rows"][4:]
    assert [x["val"] for x in junk] == ["-n=50", "-n=40", "-n=30"], junk
    assert [x["valSr"] for x in junk] == [
        ["not available, 50 games"], ["not available, 40 games"],
        ["not available, 30 games"]], junk
    for x in junk:
        assert "dw-dim" in x["valCls"], x
        assert "dw-good" not in x["valCls"] and "dw-bad" not in x["valCls"], x
        assert x["fillStyle"] == "width:0%", x
        assert x["fillW"] == 0, x
    assert _items(snap)[4:] == [
        "30 to 35 minutes not available, 50 games",
        "35 to 40 minutes not available, 40 games",
        "40 minutes and longer not available, 30 games",
    ], snap
    assert not errors, errors[:3]


def test_a_numeric_string_winrate_still_reads_as_a_number(mock_server,
                                                         pw_browser):
    buckets = [dict(b) for b in _REAL]
    buckets[0]["winrate"] = "40.0"
    r, snap, errors = _read(mock_server, pw_browser, _text(buckets))
    _clean(r, snap)
    assert r["rows"][0]["val"] == "40.0%n=379", r["rows"][0]
    assert r["rows"][0]["valSr"] == ["40.0%, 379 games"], r["rows"][0]
    assert r["rows"][0]["fillStyle"] == "width:40%", r["rows"][0]
    assert not errors, errors[:3]


def test_a_junk_winrate_stays_out_of_the_tendency_lean(mock_server,
                                                      pw_browser):
    # The real buckets rise by 15.5 points: late-leaning. A junk bucket
    # with games must not turn that into "flat".
    buckets = _REAL + [_bucket("30-35m", 1800, 2100, 50, "x")]
    r, snap, errors = _read(mock_server, pw_browser, _text(buckets))
    _clean(r, snap)
    assert r["chip"] == "late-leaning", r["chip"]
    assert not errors, errors[:3]


def test_a_junk_game_count_paints_no_count(mock_server, pw_browser):
    buckets = [dict(b) for b in _REAL]
    buckets[0]["games"] = "x"
    buckets[1]["games"] = -3
    buckets[2]["games"] = "__INF__"
    text = _text(buckets, raw={"__INF__": "1e400"})
    r, snap, errors = _read(mock_server, pw_browser, text)
    _clean(r, snap)
    assert [x["val"] for x in r["rows"][:3]] == [
        "40.0%n=-", "42.0%n=-", "55.0%n=-"], r["rows"]
    assert [x["valSr"] for x in r["rows"][:3]] == [
        ["40.0%, game count not available"],
        ["42.0%, game count not available"],
        ["55.0%, game count not available"]], r["rows"]
    assert r["rows"][3]["valSr"] == ["58.0%, 199 games"], r["rows"][3]
    assert not errors, errors[:3]


def test_a_real_payload_paints_as_before(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _text(_REAL))
    _clean(r, snap)
    assert [x["val"] for x in r["rows"]] == [
        "40.0%n=379", "42.0%n=849", "55.0%n=575", "58.0%n=199"], r["rows"]
    assert "(n=2002)." in r["caption"], r["caption"]
    assert r["captionSr"] == ["(2002 games).", "not available"], r
    assert r["chip"] == "late-leaning", r["chip"]
    assert not errors, errors[:3]
