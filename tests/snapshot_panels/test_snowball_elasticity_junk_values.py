"""
tests/snapshot_panels/test_snowball_elasticity_junk_values.py
S144-U-420 (s144 uiux): the Build Insights Snowball tab never paints
markup, "NaN", "Infinity" or a false number from a payload value that is
not a number, reads the route's real thin-bucket threshold, and repaints
when a refresh changes only that threshold.

WHY. web/js/panels/snowball_elasticity.js wrote the route's numbers into
the page as they came. MEASURED on the prior tree with this file
(headless Chromium, /?ui_mock=1#build-insights, Snowball tab, 1920x920,
the fixture replaced by a raw JSON body):
- the caption wrote `min_bucket_n` unescaped, so a string threshold
  rendered as MARKUP (a <b> element inside the caption); a real 0 read as
  5 ("Buckets under 5 games" about a threshold the route never applied)
  and a 1 read "Buckets under 1 games";
- a bucket whose winrate was a non-numeric string or a JSON 1e400 passed
  the null check and painted "NaN%" / "Infinity%";
- a bucket whose winrate_smoothed was junk painted "~NaN%" and gave its
  bar the invalid style "width:NaN%";
- the elasticity chip averaged that NaN into its lean, so a clearly
  snowball-prone checkpoint read "elastic";
- a games count that was a junk string or negative painted "n=0" /
  "n=-3", and a checkpoint `n` of 1e10 painted "n=1410065408" (the `| 0`
  int32 wrap), counts nobody made;
- the repaint signature keyed on the checkpoints only, so a refetch whose
  only change was min_bucket_n kept the stale caption on screen.

Fix (the duration_winrate.js S144-U-417 / U-419 pattern): one finite-number
reader (_finite: a finite number or a numeric string, else null) and a
count reader (a number >= 0 rounded down, else null). A raw winrate that
is not a number reads as the route's null (the smoothed "~xx%" when
games > 0); a smoothed winrate that is not a number is "-" / "not
available" with no bar; the bar falls back to a readable raw winrate when
the smoothed one is junk; a games count that is not one paints "n=-"
beside the hidden "game count not available"; an unreadable checkpoint
`n` drops the head's count; the chip leans on readable rows only; an
unreadable min_bucket_n reads as the route default 5
(core/snowball_elasticity.py MIN_BUCKET_N), a real 0 drops the thin-bucket
sentence, 1 reads "1 game"; min_bucket_n keys the repaint signature.

Drive path: /?ui_mock=1#build-insights, Snowball opened through its real
tab button (the recipe of test_snowball_elasticity_spoken), the fixture
fulfilled with raw text so it can carry 1e400.
"""
import copy
import json

from tests.snapshot_panels.conftest import _WS_STUB

_READ = """() => {
  const host = document.getElementById('bi-snowball-mount');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.se-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const srs = (el) => [...el.querySelectorAll('.se-sr')]
    .map((n) => n.textContent);
  const cps = [...host.querySelectorAll('.se-cp')].map((cp) => {
    const head = cp.querySelector('.se-cp-head');
    const chip = head.querySelector('.se-chip');
    return {
      head: vis(head), headSr: srs(head),
      chip: chip ? vis(chip) : null,
      rows: [...cp.querySelectorAll('.se-row')].map((row) => {
        const val = row.querySelector('.se-val');
        const fill = row.querySelector('.se-fill');
        return {
          val: vis(val), valSr: srs(val), valCls: val.className,
          fillStyle: fill.getAttribute('style'),
          fillW: Math.round(fill.getBoundingClientRect().width),
          trackW: Math.round(fill.parentElement
            .getBoundingClientRect().width),
        };
      }),
    };
  });
  const cap = host.querySelector('.se-caption');
  const empty = host.querySelector('.se-empty');
  return {
    cps,
    caption: cap ? vis(cap) : null,
    capSr: cap ? srs(cap) : [],
    empty: empty ? vis(empty) : null,
    injected: host.querySelectorAll('b, i, img, script').length,
    text: host.textContent,
  };
}"""

_BOUNDS = [("behind_big", None, -2500), ("behind", -2500, -800),
           ("even", -800, 800), ("ahead", 800, 2500),
           ("ahead_big", 2500, None)]


def _bkt(i, wins, games, wr, sm):
    label, lo, hi = _BOUNDS[i]
    return {"label": label, "lo": lo, "hi": hi, "wins": wins,
            "games": games, "winrate": wr, "winrate_smoothed": sm}


# Real value shapes (the route's own math): 10 min ahead 76.2 vs behind
# 30.0 -> a 46 point spread, snowball-prone; 20 min a 5.8 point spread,
# comeback-prone.
_REAL = {
    "ok": True, "mode": "sr", "min_bucket_n": 5,
    "checkpoints": [
        {"key": "10min", "target_ms": 600000, "n": 630, "buckets": [
            _bkt(0, 10, 87, 11.5, 12.4),
            _bkt(1, 55, 133, 41.4, 41.5),
            _bkt(2, 90, 178, 50.6, 50.6),
            _bkt(3, 104, 148, 70.3, 70.0),
            _bkt(4, 74, 84, 88.1, 87.2),
        ]},
        {"key": "20min", "target_ms": 1200000, "n": 90, "buckets": [
            _bkt(0, 5, 10, 50.0, 50.0),
            _bkt(1, 11, 20, 55.0, 54.5),
            _bkt(2, 15, 30, 50.0, 50.0),
            _bkt(3, 12, 20, 60.0, 59.1),
            _bkt(4, 6, 10, 60.0, 58.3),
        ]},
    ],
}

_INF = "__INF__"


def _text(body):
    """JSON text; the _INF marker becomes a bare 1e400 (JS reads Infinity)."""
    return json.dumps(body).replace(f'"{_INF}"', "1e400")


def _body(**kw):
    """A deep copy of _REAL; min_n= replaces its min_bucket_n."""
    b = copy.deepcopy(_REAL)
    if "min_n" in kw:
        b["min_bucket_n"] = kw["min_n"]
    return b


def _set(body, cp, i, **fields):
    body["checkpoints"][cp]["buckets"][i].update(fields)
    return body


def _open(mock_server, pw_browser, text):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/snowball_elasticity.json",
        lambda route: route.fulfill(status=200,
                                    content_type="application/json",
                                    body=text),
    )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='snowball']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='snowball']")
    return ctx, page, errors


def _read(mock_server, pw_browser, text, ready=".se-row"):
    ctx, page, errors = _open(mock_server, pw_browser, text)
    try:
        page.wait_for_selector(f"#bi-snowball-mount {ready}", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return r, errors


def _clean(r):
    for bad in ("NaN", "Infinity", "[object Object]", "undefined",
                "<b>", "n=-3", "1410065408"):
        assert bad not in r["text"], (bad, r["text"])
    assert r["injected"] == 0, r["text"]


def test_the_real_shapes_paint_as_before(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _text(_REAL))
    _clean(r)
    rows = r["cps"][0]["rows"]
    assert [x["val"] for x in rows] == [
        "11.5%n=87", "41.4%n=133", "50.6%n=178", "70.3%n=148",
        "88.1%n=84"], rows
    assert [x["chip"] for x in r["cps"]] == [
        "snowball-prone", "comeback-prone"], r["cps"]
    assert r["cps"][0]["head"] == "10 minsnowball-pronen=630", r["cps"][0]
    assert ('Buckets under 5 games are too thin to trust: their win % is '
            'shrunk (Laplace) and shown as ~xx%; an empty bucket shows "-".'
            in r["caption"]), r["caption"]
    assert r["capSr"] == ["about xx%;", "not available."], r["capSr"]
    assert not errors, errors[:3]


def test_a_junk_raw_winrate_reads_as_the_smoothed_value(mock_server,
                                                       pw_browser):
    body = _body()
    _set(body, 0, 1, winrate="abc")
    _set(body, 0, 2, winrate=_INF)
    _set(body, 0, 3, winrate={"v": 1})
    _set(body, 0, 4, winrate=True)
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    rows = r["cps"][0]["rows"]
    assert [x["val"] for x in rows[1:]] == [
        "~42%n=133", "~51%n=178", "~70%n=148", "~87%n=84"], rows
    assert [x["valSr"] for x in rows[1:]] == [
        ["about 42%, 133 games"], ["about 51%, 178 games"],
        ["about 70%, 148 games"], ["about 87%, 84 games"]], rows
    assert {x["valCls"] for x in rows[1:]} == {"se-val se-dim"}, rows
    assert not errors, errors[:3]


def test_a_junk_smoothed_winrate_is_not_available(mock_server, pw_browser):
    body = _body()
    # A thin bucket (raw null) whose smoothed value is junk: "-", no bar.
    _set(body, 0, 2, winrate=None, games=3, winrate_smoothed="abc")
    _set(body, 0, 4, winrate=None, games=3, winrate_smoothed=_INF)
    # A full bucket whose smoothed value is junk: the bar falls back to the
    # readable raw winrate instead of an invalid width.
    _set(body, 0, 3, winrate_smoothed="x")
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    rows = r["cps"][0]["rows"]
    for x in (rows[2], rows[4]):
        assert x["val"] == "-n=3", x
        assert x["valSr"] == ["not available, 3 games"], x
        assert x["fillStyle"] == "width:0%", x
        assert x["fillW"] == 0, x
    assert rows[3]["val"] == "70.3%n=148", rows[3]
    assert rows[3]["fillStyle"] == "width:70.3%", rows[3]
    for x in rows:
        assert "NaN" not in x["fillStyle"], x
    assert not errors, errors[:3]


def test_a_junk_games_count_is_not_a_count(mock_server, pw_browser):
    body = _body()
    _set(body, 0, 1, games="x")
    _set(body, 0, 2, games=-3)
    _set(body, 0, 3, games={"n": 2})
    _set(body, 0, 4, games="84")
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    rows = r["cps"][0]["rows"]
    assert [x["val"] for x in rows[1:]] == [
        "41.4%n=-", "50.6%n=-", "70.3%n=-", "88.1%n=84"], rows
    assert [x["valSr"] for x in rows[1:]] == [
        ["41.4%, game count not available"],
        ["50.6%, game count not available"],
        ["70.3%, game count not available"],
        ["88.1%, 84 games"]], rows
    assert not errors, errors[:3]


def test_the_chip_leans_on_readable_rows_only(mock_server, pw_browser):
    body = _body()
    # 10 min: one ahead bucket's smoothed value is junk; the readable ahead
    # bucket (87.2) against behind (30.0 weighted) is still snowball-prone.
    _set(body, 0, 3, winrate_smoothed="abc")
    # 20 min: every ahead bucket unreadable -> no lean, no chip.
    _set(body, 1, 3, winrate_smoothed=_INF)
    _set(body, 1, 4, games="x")
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    assert r["cps"][0]["chip"] == "snowball-prone", r["cps"][0]
    assert r["cps"][1]["chip"] is None, r["cps"][1]
    assert not errors, errors[:3]


def test_an_unreadable_checkpoint_n_drops_the_head_count(mock_server,
                                                        pw_browser):
    body = _body()
    body["checkpoints"][0]["n"] = "<b>630</b>"
    body["checkpoints"][1]["n"] = 1e10
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    c10, c20 = r["cps"]
    assert c10["head"] == "10 minsnowball-prone", c10
    assert c10["headSr"] == [
        "Gold lead elasticity: snowball-prone, you win far more of the "
        "games you lead than the games you trail"], c10
    assert c20["head"] == "20 mincomeback-pronen=10000000000", c20
    assert "10000000000 games" in c20["headSr"], c20
    assert len(c10["rows"]) == 5, c10
    assert not errors, errors[:3]


def test_a_numeric_string_n_still_counts(mock_server, pw_browser):
    body = _body()
    body["checkpoints"][0]["n"] = "630"
    body["checkpoints"][1]["n"] = None
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    assert r["cps"][0]["head"] == "10 minsnowball-pronen=630", r["cps"]
    assert r["cps"][1]["head"] == "20 mincomeback-prone", r["cps"]
    assert not errors, errors[:3]


def test_a_markup_threshold_never_renders_as_markup(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser,
                      _text(_body(min_n="<b>9</b>")))
    _clean(r)
    assert "Buckets under 5 games are too thin" in r["caption"], r["caption"]
    assert not errors, errors[:3]


def test_a_real_zero_threshold_drops_the_thin_bucket_sentence(mock_server,
                                                             pw_browser):
    r, errors = _read(mock_server, pw_browser, _text(_body(min_n=0)))
    _clean(r)
    cap = r["caption"]
    assert "Buckets under" not in cap and "too thin" not in cap, cap
    assert "~xx%" not in cap, cap
    assert 'own SR games. An empty bucket shows "-". The snowball chip' \
        in cap, cap
    assert r["capSr"] == ["not available."], r["capSr"]
    assert not errors, errors[:3]


def test_other_thresholds_read_their_real_value(mock_server, pw_browser):
    for min_n, words in ((1, "1 game"), (9, "9 games"), ("12", "12 games"),
                         (None, "5 games"), ("x", "5 games"),
                         (-2, "5 games"), (7.9, "7 games")):
        r, errors = _read(mock_server, pw_browser, _text(_body(min_n=min_n)))
        _clean(r)
        assert f"Buckets under {words} are too thin to trust" in (
            r["caption"]), (min_n, r["caption"])
        assert not errors, (min_n, errors[:3])


def test_junk_containers_paint_no_error(mock_server, pw_browser):
    # checkpoints not a list -> the empty state, never a thrown _html.
    body = _body()
    body["checkpoints"] = {"10min": 1}
    r, errors = _read(mock_server, pw_browser, _text(body), ready=".se-empty")
    assert r["empty"] == "Not enough SR games tracked yet.", r
    assert not errors, errors[:3]
    # A checkpoint whose buckets is not a list draws no rows; the other
    # checkpoint still draws.
    body = _body()
    body["checkpoints"][1]["buckets"] = {"a": 1}
    r, errors = _read(mock_server, pw_browser, _text(body))
    _clean(r)
    assert [len(c["rows"]) for c in r["cps"]] == [5, 0], r["cps"]
    assert not errors, errors[:3]


def test_a_refresh_that_changes_only_the_threshold_repaints(mock_server,
                                                           pw_browser):
    """Payload A then B, identical but for min_bucket_n; the second fetch
    happens after the cache TTL (Date.now moved past 5 minutes) and a tab
    round trip, the panel's real refresh path."""
    bodies = [_text(_body(min_n=5)), _text(_body(min_n=9))]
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
    page.route("**/data/ui_mock/snowball_elasticity.json", _fulfil)
    tab = "#bi-tabs .bi-tab[data-bi-tab='{}']"
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(tab.format("snowball"), timeout=10_000)
        page.click(tab.format("snowball"))
        page.wait_for_selector("#bi-snowball-mount .se-caption",
                               timeout=10_000)
        first = page.evaluate(_READ)["caption"]
        page.evaluate("""() => {
          const real = Date.now.bind(Date);
          Date.now = () => real() + 6 * 60 * 1000;
        }""")
        page.click(tab.format("duration"))
        page.click(tab.format("snowball"))
        page.wait_for_function("() => document.querySelector("
                               "'#bi-snowball-mount .se-caption')"
                               ".textContent.includes('under 9')",
                               timeout=5_000)
        second = page.evaluate(_READ)["caption"]
    finally:
        page.close()
        ctx.close()
    assert served == [0, 1], served
    assert "Buckets under 5 games" in first, first
    assert "Buckets under 9 games" in second, second
    assert "under 5" not in second, second
    assert not errors, errors[:3]
