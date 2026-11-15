"""
S144-U-567 (s144 uiux): under ?ui_mock=1 the Build Insights Game Length tab
draws the curve its selected mode really returns, and the panel never
captions a payload as a mode or a champion it was not computed for.

WHY. web/js/panels/duration_winrate.js asks
GET /api/duration-winrate?mode=<aram|sr|arena>[&champion=<id>]
(core/duration_winrate.compute_duration_winrate over data/rewind_history.db),
but under ?ui_mock=1 its _url() answered every mode and every champion with
the one fixture web/data/ui_mock/duration_winrate.json, the ARAM payload
(measured exact). MEASURED on the prior tree (/?ui_mock=1#build-insights,
Game Length, 1920x920): the SR tab captioned ARAM's 2044 games "over your
own SR games (n=2044)", the ARENA tab drew six ARAM buckets for a mode with
no game past 30 minutes, and typing "Ahri" captioned the same all-champion
ARAM payload "over your own Ahri ARAM games (n=2044)". Measured read-only
over the rewind store, the three mode requests return: ARAM 2044 games
(the existing fixture), SR 698 (35m+ 39.8% over 88), Arena 161 (no game in
the 30-35m or 35m+ bucket).

Fix: under ?ui_mock=1, ARAM keeps duration_winrate.json and SR / ARENA read
duration_winrate_<mode>.json, each the measured payload. A payload whose
own mode or champion is not the one the panel asked for is not drawn: the
panel reads "Game-length stats unavailable." (the mock carries no
per-champion payload, so a champion filter under ?ui_mock=1 reads that). A
payload for the requested champion draws as before.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_KEYS = ["ok", "mode", "champion", "n", "min_bucket_n", "buckets"]
_BUCKET_KEYS = ["label", "lo_s", "hi_s", "wins", "games", "winrate"]
# core/duration_winrate.py DEFAULT_BUCKETS.
_BUCKETS = [("<15m", 0, 900), ("15-20m", 900, 1200), ("20-25m", 1200, 1500),
            ("25-30m", 1500, 1800), ("30-35m", 1800, 2100),
            ("35m+", 2100, None)]
# Measured 2026-11-15 read-only over data/rewind_history.db.
_N = {"aram": 2044, "sr": 698, "arena": 161}
_MODES = ["aram", "sr", "arena"]
_MOUNT = "#bi-duration-mount"


def _path(mode):
    if mode == "aram":
        return _MOCK / "duration_winrate.json"
    return _MOCK / f"duration_winrate_{mode}.json"


def _load(mode):
    return json.loads(_path(mode).read_text(encoding="utf-8"))


def _chip(buckets):
    # duration_winrate.js _tendency.
    rows = [b for b in buckets if b["winrate"] is not None]
    half = len(rows) // 2
    if half < 2:
        return None

    def wmean(rs):
        w = sum(b["games"] for b in rs)
        return sum(b["games"] * b["winrate"] for b in rs) / w

    delta = wmean(rows[len(rows) - half:]) - wmean(rows[:half])
    if delta >= 5:
        return "late-leaning"
    if delta <= -5:
        return "early-leaning"
    return "flat"


def test_premise_every_mode_has_its_own_mock():
    js = (_ROOT / "web/js/panels/duration_winrate.js").read_text(
        encoding="utf-8")
    assert "/data/ui_mock/duration_winrate_${mode}.json" in js
    for mode in _MODES:
        assert _path(mode).is_file(), mode


@pytest.mark.parametrize("mode", _MODES)
def test_each_fixture_is_the_measured_payload_shape(mode):
    body = _load(mode)
    assert list(body) == _KEYS, list(body)
    assert body["ok"] is True and body["mode"] == mode
    assert body["champion"] is None and body["min_bucket_n"] == 5
    assert body["n"] == _N[mode]
    got = [(b["label"], b["lo_s"], b["hi_s"]) for b in body["buckets"]]
    assert got == _BUCKETS
    for b in body["buckets"]:
        assert list(b) == _BUCKET_KEYS, b
        assert 0 <= b["wins"] <= b["games"], b
        # The producer's arithmetic: a bucket under min_bucket_n is null,
        # never a guessed rate.
        want = (round(100.0 * b["wins"] / b["games"], 1)
                if b["games"] >= 5 else None)
        assert b["winrate"] == want, b
    assert sum(b["games"] for b in body["buckets"]) == body["n"]


def test_measured_anchors():
    sr = _load("sr")["buckets"]
    assert (sr[5]["wins"], sr[5]["games"], sr[5]["winrate"]) == (35, 88, 39.8)
    arena = _load("arena")["buckets"]
    assert [b["games"] for b in arena[4:]] == [0, 0]
    assert arena[0]["winrate"] == 100.0
    assert _load("aram")["buckets"][1]["games"] == 849
    assert [_chip(_load(m)["buckets"]) for m in _MODES] == \
        ["flat", "flat", "early-leaning"]


_READ = """() => {
  const host = document.getElementById('bi-duration-mount');
  const cap = host.querySelector('.dw-caption');
  const chip = host.querySelector('.dw-chip > span[aria-hidden]');
  const chart = host.querySelector('.dw-chart');
  const cr = chart ? chart.getBoundingClientRect() : null;
  const empty = host.querySelector('.dw-empty');
  const rows = [...host.querySelectorAll('.dw-row')].map((r) => {
    const lab = r.querySelector('.dw-label');
    const vis = lab.querySelector('span[aria-hidden]');
    const val = r.querySelector('.dw-val');
    return {
      label: vis ? vis.textContent : lab.textContent,
      shown: val.querySelector(':scope > span[aria-hidden]').textContent,
      n: val.querySelector('.dw-n').textContent,
      said: val.querySelector('.dw-sr').textContent,
      width: r.querySelector('.dw-fill').style.width,
      labFs: parseFloat(getComputedStyle(lab).fontSize),
      valFs: parseFloat(getComputedStyle(val).fontSize),
      nFs: parseFloat(getComputedStyle(val.querySelector('.dw-n')).fontSize),
    };
  });
  return {
    mode: (host.querySelector('.dw-mode-btn.is-active') || {}).dataset?.dwMode,
    caption: cap ? cap.textContent : null,
    chip: chip ? chip.textContent : null,
    rows,
    empty: empty ? empty.textContent : null,
    over: host.scrollWidth - host.clientWidth,
    chartBottom: cr ? cr.bottom : null,
    vh: window.innerHeight,
  };
}"""


def _open(mock_server, pw_browser, width, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='duration']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
    page.wait_for_selector(f"{_MOUNT} .dw-chart", timeout=10_000)
    page.wait_for_function(
        "document.querySelectorAll('#dw-champ-list option').length > 0",
        timeout=10_000)
    return ctx, page, errors


def _select(page, mode):
    page.click(f"{_MOUNT} .dw-mode-btn[data-dw-mode='{mode}']")
    page.wait_for_function(
        """(m) => {
          const h = document.getElementById('bi-duration-mount');
          const a = h.querySelector('.dw-mode-btn.is-active');
          const done = h.querySelector('.dw-caption, .dw-empty');
          return a && a.dataset.dwMode === m && done &&
            (done.classList.contains('dw-empty') ||
             done.textContent.includes(' ' + m.toUpperCase() + ' games'));
        }""", arg=mode, timeout=10_000)
    page.wait_for_timeout(100)


def _expected_rows(body):
    out = []
    for b in body["buckets"]:
        wr = b["winrate"]
        shown = "-" if wr is None else f"{wr:.1f}%"
        g = b["games"]
        said = ("not available" if wr is None else shown) + \
            f", {g} game{'' if g == 1 else 's'}"
        width = f"{max(0, min(100, wr)) if wr is not None else 0}%"
        out.append((b["label"], shown, f"n={g}", said, width))
    return out


_VIEWPORTS = [(1920, 920), (1920, 1080)]


@pytest.mark.parametrize("width,height", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_each_mode_draws_its_own_measured_curve(
        mock_server, pw_browser, width, height):
    ctx, page, errors = _open(mock_server, pw_browser, width, height)
    try:
        for mode in ["sr", "arena", "aram"]:
            body = _load(mode)
            _select(page, mode)
            r = page.evaluate(_READ)
            assert r["mode"] == mode, r
            assert r["empty"] is None, (mode, r["empty"])
            assert (f"over your own {mode.upper()} games "
                    f"(n={body['n']}).") in r["caption"], (mode, r["caption"])
            assert f"({body['n']} games)." in r["caption"], mode
            assert r["chip"] == _chip(body["buckets"]), (mode, r["chip"])
            got = [(x["label"], x["shown"], x["n"], x["said"], x["width"])
                   for x in r["rows"]]
            want = _expected_rows(body)
            # The fill width is compared by number ("100%" vs "100.0%").
            assert [g[:4] for g in got] == [w[:4] for w in want], (mode, got)
            assert [float(g[4].rstrip("%")) for g in got] == \
                [float(w[4].rstrip("%")) for w in want], (mode, got)
            for x in r["rows"]:
                assert x["labFs"] >= 16 and x["valFs"] >= 16 and \
                    x["nFs"] >= 16, (mode, x)
            assert r["over"] <= 0, (mode, r["over"])
            assert r["chartBottom"] <= r["vh"], (mode, r)
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


def _filter(page, name):
    page.focus(f"{_MOUNT} .dw-champ-input")
    page.keyboard.type(name)
    page.keyboard.press("Enter")
    page.wait_for_function(
        "document.querySelector('#bi-duration-mount .dw-champ')"
        ".classList.contains('is-filtered')", timeout=10_000)
    page.wait_for_timeout(250)


def test_a_champion_filter_never_captions_the_all_champion_mock(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, 1920, 920)
    try:
        _filter(page, "Ahri")
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert r["caption"] is None, r["caption"]
    assert r["rows"] == [], r["rows"]
    assert r["empty"] == "Game-length stats unavailable.", r["empty"]
    assert not errors, errors[:3]


def test_a_payload_for_the_requested_champion_draws(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, 1920, 920)
    try:
        body = _load("aram")
        body["champion"] = 103  # Ahri in web/data/champions_index.json
        body["n"] = 3
        body["buckets"] = [dict(b, wins=0, games=0, winrate=None)
                           for b in body["buckets"]]
        body["buckets"][1].update(wins=2, games=3)
        doc = json.dumps(body)
        page.route("**/data/ui_mock/duration_winrate.json",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body=doc))
        _filter(page, "Ahri")
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert "over your own Ahri ARAM games (n=3)." in (r["caption"] or ""), r
    assert r["empty"] is None, r["empty"]
    assert len(r["rows"]) == 6, r["rows"]
    assert not errors, errors[:3]


def test_a_payload_for_another_mode_is_not_drawn(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, 1920, 920)
    try:
        doc = _path("aram").read_text(encoding="utf-8")
        page.route("**/data/ui_mock/duration_winrate_arena.json",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body=doc))
        _select(page, "arena")
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert r["caption"] is None, r["caption"]
    assert r["empty"] == "Game-length stats unavailable.", r["empty"]
    assert not errors, errors[:3]
