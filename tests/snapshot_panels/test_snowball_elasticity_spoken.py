"""
tests/snapshot_panels/test_snowball_elasticity_spoken.py
S144-U-405 (s144 uiux): the Build Insights Snowball tab speaks its values.
Each checkpoint chart is a named list of gold-lead buckets, each bucket
says its gold range, win % and game count in words, the elasticity chip
says what its word means, the checkpoint's "n=630" is "630 games", and
the caption says what "~xx%" and "-" really mean.

WHY. web/js/panels/snowball_elasticity.js painted every bucket as three
plain divs (label | bar | value with an inline "n=<games>" span) inside a
plain div, the chip as a bare word with its meaning only in title=, and the
checkpoint head's game count as "n=<n>". MEASURED on the prior tree
(Playwright aria snapshot, /?ui_mock=1#build-insights, Snowball tab,
1920x920): no list and no rows; a bucket read "Behind 2.5k+ 11.5%n=87"
("2.5 k plus", "11.5 percent n equals 87"); a thin bucket "~40%n=3"; an
empty one "-n=0"; the chip a bare "snowball-prone"; the head "n=630".
The caption also claimed 'buckets under 5 games show "-"', which the
code never did: core/snowball_elasticity.py serves winrate_smoothed
whenever games > 0, so a bucket under 5 games paints "~xx%", and only an
EMPTY bucket paints "-".

Fix: each .se-chart is role=list named "Win % by team gold lead at 10
minutes" (20), each .se-row a listitem, the bar aria-hidden. The bucket
label stays painted and aria-hidden beside a visually hidden gold range
read from the bucket's own bounds (lo inclusive, hi exclusive or null,
core/snowball_elasticity.py DEFAULT_BUCKETS): "behind by more than 2500
gold", "behind by 800 to 2500 gold", "within 800 gold", "ahead by 800 to
2500 gold", "ahead by 2500 gold or more"; a bucket whose bounds do not make
a range keeps its label spoken. The value and its "n=" stay painted and
aria-hidden beside ONE hidden run ("41.4%, 133 games", "about 40%, 3
games", "not available, 0 games"). The chip's word stays painted and
aria-hidden beside a hidden "Gold lead elasticity: <word>, <meaning>"; the
title stays for the mouse. The head's "n=630" is spoken "630 games". The
caption is corrected in paint and its "~xx%" / "-" are spoken "about xx%" /
"not available".

Drive path: /?ui_mock=1#build-insights, Snowball opened through its real
tab button (the recipe of test_duration_winrate_row_spoken).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web/data/ui_mock/snowball_elasticity.json")
_VIEWPORTS = [(1920, 920), (923, 1280), (400, 800)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

_BOUNDS = [("behind_big", None, -2500), ("behind", -2500, -800),
           ("even", -800, 800), ("ahead", 800, 2500),
           ("ahead_big", 2500, None)]


def _bkt(i, wins, games, wr, sm):
    label, lo, hi = _BOUNDS[i]
    return {"label": label, "lo": lo, "hi": hi, "wins": wins,
            "games": games, "winrate": wr, "winrate_smoothed": sm}


# 10 min: an EMPTY bucket (behind_big) and a THIN one (ahead_big, 3 games,
# winrate null, Laplace (1+1)/(3+2) = 40.0) the way the route serves them;
# ahead 69.4 vs behind 41.5 -> snowball-prone. 20 min: ahead 58.8 vs behind
# 53.0, a 5.8 point spread -> comeback-prone.
_THIN = {
    "ok": True, "mode": "sr", "min_bucket_n": 5,
    "checkpoints": [
        {"key": "10min", "target_ms": 600000, "n": 462, "buckets": [
            _bkt(0, 0, 0, None, None),
            _bkt(1, 55, 133, 41.4, 41.5),
            _bkt(2, 90, 178, 50.6, 50.6),
            _bkt(3, 104, 148, 70.3, 70.0),
            _bkt(4, 1, 3, None, 40.0),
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

_RANGES = ["behind by more than 2500 gold", "behind by 800 to 2500 gold",
           "within 800 gold", "ahead by 800 to 2500 gold",
           "ahead by 2500 gold or more"]

_READ = """() => {
  const host = document.getElementById('bi-snowball-mount');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.se-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const srs = (el) => [...el.querySelectorAll('.se-sr')]
    .map((n) => n.textContent);
  const hid = (el) => [...el.querySelectorAll('[aria-hidden="true"]')]
    .map((n) => n.textContent);
  const box = (el) => {
    const b = el.getBoundingClientRect();
    return [b.x, b.y, b.width, b.height].map((v) => Math.round(v * 100) / 100);
  };
  const cps = [...host.querySelectorAll('.se-cp')].map((cp) => {
    const chart = cp.querySelector('.se-chart');
    const head = cp.querySelector('.se-cp-head');
    const chip = head.querySelector('.se-chip');
    return {
      role: chart.getAttribute('role'),
      name: chart.getAttribute('aria-label'),
      head: vis(head), headSr: srs(head), headHidden: hid(head),
      chip: chip ? {vis: vis(chip), sr: srs(chip), hidden: hid(chip),
                    title: chip.getAttribute('title'),
                    color: getComputedStyle(chip).color,
                    box: box(chip)} : null,
      rows: [...cp.querySelectorAll('.se-row')].map((row) => {
        const lab = row.querySelector('.se-label');
        const val = row.querySelector('.se-val');
        const trk = row.querySelector('.se-track');
        return {
          role: row.getAttribute('role'), h: row.getBoundingClientRect().height,
          label: vis(lab), labelSr: srs(lab), labelHidden: hid(lab),
          val: vis(val), valSr: srs(val), valHidden: hid(val),
          valColor: getComputedStyle(val).color,
          trackHidden: trk.getAttribute('aria-hidden'),
          boxes: [box(lab), box(trk), box(val)],
        };
      }),
    };
  });
  const srBoxes = [...host.querySelectorAll('.se-sr')].map((n) => {
    const b = n.getBoundingClientRect();
    return [b.width, b.height, getComputedStyle(n).position];
  });
  const cap = host.querySelector('.se-caption');
  return {
    cps, srBoxes,
    caption: cap ? vis(cap) : null,
    capSr: cap ? srs(cap) : [],
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _open(mock_server, pw_browser, body=None, width=1920, height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if body is not None:
        page.route(
            "**/data/ui_mock/snowball_elasticity.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(body)),
        )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='snowball']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='snowball']")
    return ctx, page, errors


def _read(mock_server, pw_browser, body=None, width=1920, height=920,
          ready=".se-row"):
    ctx, page, errors = _open(mock_server, pw_browser, body=body,
                              width=width, height=height)
    try:
        page.wait_for_selector(f"#bi-snowball-mount {ready}", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#bi-snowball-mount").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _lines(snap):
    return [ln.strip() for ln in snap.splitlines()]


def _items(snap):
    return [ln[len("- listitem: "):] for ln in _lines(snap)
            if ln.startswith("- listitem: ")]


def test_each_checkpoint_is_a_named_list_of_buckets(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    assert [c["role"] for c in r["cps"]] == ["list", "list"], r["cps"]
    assert [c["name"] for c in r["cps"]] == [
        "Win % by team gold lead at 10 minutes",
        "Win % by team gold lead at 20 minutes"], r["cps"]
    for c in r["cps"]:
        assert [x["role"] for x in c["rows"]] == ["listitem"] * 5, c["rows"]
        assert {x["trackHidden"] for x in c["rows"]} == {"true"}, c["rows"]
    lines = _lines(snap)
    assert '- list "Win % by team gold lead at 10 minutes":' in lines, snap
    assert '- list "Win % by team gold lead at 20 minutes":' in lines, snap
    assert not errors, errors[:3]


def test_each_bucket_speaks_its_range_win_rate_and_games(mock_server, pw_browser):
    _, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    assert _items(snap) == [
        "behind by more than 2500 gold not available, 0 games",
        "behind by 800 to 2500 gold 41.4%, 133 games",
        "within 800 gold 50.6%, 178 games",
        "ahead by 800 to 2500 gold 70.3%, 148 games",
        "ahead by 2500 gold or more about 40%, 3 games",
        "behind by more than 2500 gold 50.0%, 10 games",
        "behind by 800 to 2500 gold 55.0%, 20 games",
        "within 800 gold 50.0%, 30 games",
        "ahead by 800 to 2500 gold 60.0%, 20 games",
        "ahead by 2500 gold or more 60.0%, 10 games",
    ], snap
    # No "n=", no "~", no "k+" and no bare dash reaches the tree anywhere.
    flat = " ".join(_lines(snap))
    for bad in ("n=", "~", "2.5k", "-n"):
        assert bad not in flat, (bad, snap)
    assert not errors, errors[:3]


def test_the_painted_values_are_unchanged(mock_server, pw_browser):
    r, _, errors = _read(mock_server, pw_browser, body=_THIN)
    rows = r["cps"][0]["rows"]
    assert [x["label"] for x in rows] == [
        "Behind 2.5k+", "Behind", "Even", "Ahead", "Ahead 2.5k+"], rows
    assert [x["val"] for x in rows] == [
        "-n=0", "41.4%n=133", "50.6%n=178", "70.3%n=148", "~40%n=3"], rows
    assert [x["valHidden"] for x in rows] == [
        ["-", "n=0"], ["41.4%", "n=133"], ["50.6%", "n=178"],
        ["70.3%", "n=148"], ["~40%", "n=3"]], rows
    assert [x["valSr"] for x in rows] == [
        ["not available, 0 games"], ["41.4%, 133 games"],
        ["50.6%, 178 games"], ["70.3%, 148 games"],
        ["about 40%, 3 games"]], rows
    assert [x["labelSr"] for x in rows] == [[t] for t in _RANGES], rows
    assert [x["labelHidden"] for x in rows] == [
        [x["label"]] for x in rows], rows
    # Every hidden word is a 1px clipped absolute box, drawn nowhere: two
    # per row, two per head (chip + game count), two in the caption.
    assert len(r["srBoxes"]) == 2 * 10 + 2 * 2 + 2, r["srBoxes"]
    for w, h, pos in r["srBoxes"]:
        assert w <= 1 and h <= 1 and pos == "absolute", r["srBoxes"]
    assert not errors, errors[:3]


def test_a_one_game_bucket_says_one_game(mock_server, pw_browser):
    body = json.loads(json.dumps(_THIN))
    body["checkpoints"][0]["buckets"][4].update(
        wins=1, games=1, winrate=None, winrate_smoothed=66.7)
    _, snap, errors = _read(mock_server, pw_browser, body=body)
    assert "ahead by 2500 gold or more about 67%, 1 game" in _items(snap), snap
    assert not errors, errors[:3]


def test_the_chip_says_what_its_word_means(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    c10, c20 = (c["chip"] for c in r["cps"])
    assert c10["vis"] == "snowball-prone" and c20["vis"] == "comeback-prone"
    assert c10["hidden"] == ["snowball-prone"], c10
    assert c10["sr"] == [
        "Gold lead elasticity: snowball-prone, you win far more of the "
        "games you lead than the games you trail"], c10
    assert c20["sr"] == [
        "Gold lead elasticity: comeback-prone, you win the games you trail "
        "nearly as often as the games you lead"], c20
    assert c10["title"].startswith("gold-lead elasticity:"), c10
    flat = " ".join(_lines(snap))
    assert "Gold lead elasticity: snowball-prone" in flat, snap
    assert not errors, errors[:3]


def test_the_elastic_chip_says_what_its_word_means(mock_server, pw_browser):
    body = json.loads(json.dumps(_THIN))
    # 20 min: ahead 58.8 vs behind 45.0 -> a 13.8 point spread -> elastic.
    for i in (0, 1):
        body["checkpoints"][1]["buckets"][i].update(winrate_smoothed=45.0)
    r, _, errors = _read(mock_server, pw_browser, body=body)
    chip = r["cps"][1]["chip"]
    assert chip["vis"] == "elastic", chip
    assert chip["sr"] == [
        "Gold lead elasticity: elastic, you win more of the games you lead "
        "than the games you trail, and a deficit stays winnable"], chip
    assert not errors, errors[:3]


def test_the_head_speaks_its_game_count(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    head = r["cps"][0]
    assert head["head"] == "10 minsnowball-pronen=462", head
    assert "n=462" in head["headHidden"], head
    assert "462 games" in head["headSr"], head
    flat = " ".join(_lines(snap))
    assert "462 games" in flat and "90 games" in flat, snap
    assert not errors, errors[:3]


def test_the_caption_says_what_its_marks_mean(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    cap = r["caption"]
    # Painted copy matches the code: a bucket under min_bucket_n paints
    # "~xx%", only an empty bucket paints "-".
    assert 'buckets under 5 games show "-"' not in cap, cap
    assert ('Buckets under 5 games are too thin to trust: their win % is '
            'shrunk (Laplace) and shown as ~xx%; an empty bucket shows "-".'
            in cap), cap
    assert r["capSr"] == ["about xx%;", "not available."], r["capSr"]
    flat = " ".join(_lines(snap))
    assert "shown as about xx%; an empty bucket shows not available." \
        in flat, snap
    assert not errors, errors[:3]


def test_a_bucket_without_a_range_keeps_its_label_spoken(mock_server, pw_browser):
    body = json.loads(json.dumps(_THIN))
    # lo above hi, and a both-open bucket: neither makes a range.
    body["checkpoints"][0]["buckets"][1].update(lo=-800, hi=-2500)
    body["checkpoints"][0]["buckets"][2].update(lo=None, hi=None)
    r, snap, errors = _read(mock_server, pw_browser, body=body)
    for row, label in zip(r["cps"][0]["rows"][1:3], ("Behind", "Even"),
                          strict=True):
        assert row["label"] == label, row
        assert row["labelSr"] == [] and row["labelHidden"] == [], row
    assert "Behind 41.4%, 133 games" in _items(snap), snap
    assert not errors, errors[:3]


def test_an_unknown_checkpoint_key_stays_inside_its_list_name(
        mock_server, pw_browser):
    # The list name falls back to the payload's own key; _esc escapes '"'
    # so a quote cannot break out of the aria-label attribute.
    body = json.loads(json.dumps(_THIN))
    body["checkpoints"][1]["key"] = '15min" data-x="1'
    r, _, errors = _read(mock_server, pw_browser, body=body)
    assert r["cps"][1]["name"] == (
        'Win % by team gold lead at 15min" data-x="1'), r["cps"][1]
    assert not errors, errors[:3]


def test_every_stock_bucket_is_spoken_from_its_bounds(mock_server, pw_browser):
    r, _, errors = _read(mock_server, pw_browser)
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    for cp, want in zip(r["cps"], body["checkpoints"], strict=True):
        assert [x["labelSr"] for x in cp["rows"]] == [[t] for t in _RANGES]
        assert [x["valSr"] for x in cp["rows"]] == [
            [f"{b['winrate']:.1f}%, {b['games']} games"]
            for b in want["buckets"]], cp["rows"]
    assert not errors, errors[:3]


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_chart_paints_as_before(mock_server, pw_browser, width, height):
    r, _, errors = _read(mock_server, pw_browser, body=_THIN,
                         width=width, height=height)
    for c in r["cps"]:
        assert len({round(x["h"], 2) for x in c["rows"]}) == 1, c["rows"]
        for x in c["rows"]:
            lab, track, val = x["boxes"]
            if width > 480:
                # label | bar | value on one line.
                assert lab[0] < track[0] < val[0], x
                assert abs(lab[1] - val[1]) <= 4, x
            else:
                # RM-1778 stack: label and value on line one, bar below.
                assert lab[0] < val[0] and track[1] > lab[1], x
        assert c["chip"]["box"][3] > 0, c["chip"]
    assert r["overflow"] <= 0, r["overflow"]
    assert not errors, errors[:3]


def test_the_empty_state_carries_no_hidden_text(mock_server, pw_browser):
    body = {"ok": True, "mode": "sr", "min_bucket_n": 5, "checkpoints": []}
    r, _, errors = _read(mock_server, pw_browser, body=body, ready=".se-empty")
    assert r["cps"] == [] and r["srBoxes"] == [] and r["caption"] is None, r
    assert not errors, errors[:3]
