"""
tests/snapshot_panels/test_duration_winrate_min_bucket_n.py
S144-U-419 (s144 uiux): the Build Insights Game Length caption reads the
route's real thin-bucket threshold, and a refreshed payload that changes
only that threshold repaints the caption.

WHY. web/js/panels/duration_winrate.js read `min_bucket_n` as
`_count(...) || 5`, so a real 0 (no bucket is too thin) became 5 and the
caption said "Buckets under 5 games show "-"" about a threshold the route
never applied; a 1 read "Buckets under 1 games". And the repaint
signature in _paint keyed on mode, champion, buckets and n but not on
min_bucket_n, which the caption paints, so a refetch after the 5-minute
cache whose only change was the threshold early-returned and the stale
number stayed on screen. Both measured on the prior tree with this
file (headless Chromium, /?ui_mock=1#build-insights, Game Length tab,
1920x920).

Fix (the U-418 pattern from perf_curve.js): an unreadable min_bucket_n
still reads as the route's default 5 (core/duration_winrate.py
MIN_BUCKET_N); a real 0 drops the thin-bucket sentence; the count goes
through _games() so 1 reads "1 game"; and the signature keys on
min_bucket_n (and n) by their JSON text.
"""
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_duration_winrate_junk_values import (
    _READ,
    _REAL,
    _clean,
    _read,
    _text,
)

_TAIL = "(too thin to trust)."


def test_a_real_zero_threshold_drops_the_thin_bucket_sentence(mock_server,
                                                             pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _text(_REAL, min_n=0))
    _clean(r, snap)
    assert "Buckets under" not in r["caption"], r["caption"]
    assert _TAIL not in r["caption"], r["caption"]
    assert "under 5" not in r["caption"], r["caption"]
    assert r["captionSr"] == ["(2002 games)."], r["captionSr"]
    assert r["caption"].endswith("not a win probability)."), r["caption"]
    assert len(r["rows"]) == 4, r["rows"]
    assert not errors, errors[:3]


def test_a_threshold_of_one_reads_one_game(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, _text(_REAL, min_n=1))
    _clean(r, snap)
    assert 'Buckets under 1 game show "-" (too thin to trust).' in (
        r["caption"]), r["caption"]
    assert not errors, errors[:3]


def test_other_thresholds_read_their_real_value(mock_server, pw_browser):
    for min_n, words in ((9, "9 games"), ("12", "12 games"),
                         (None, "5 games"), ("x", "5 games"),
                         (-2, "5 games"), (7.9, "7 games")):
        r, snap, errors = _read(mock_server, pw_browser,
                                _text(_REAL, min_n=min_n))
        _clean(r, snap)
        assert f'Buckets under {words} show "-" (too thin to trust).' in (
            r["caption"]), (min_n, r["caption"])
        assert not errors, (min_n, errors[:3])


def test_a_refresh_that_changes_only_the_threshold_repaints(mock_server,
                                                           pw_browser):
    """Payload A then B, identical but for min_bucket_n; the second fetch
    happens after the cache TTL (Date.now moved past 5 minutes) and a tab
    round trip, the panel's real refresh path."""
    bodies = [_text(_REAL, min_n=5), _text(_REAL, min_n=9)]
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
    page.route("**/data/ui_mock/duration_winrate.json", _fulfil)
    tab = "#bi-tabs .bi-tab[data-bi-tab='{}']"
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(tab.format("duration"), timeout=10_000)
        page.click(tab.format("duration"))
        page.wait_for_selector("#bi-duration-mount .dw-caption",
                               timeout=10_000)
        first = page.evaluate(_READ)["caption"]
        page.evaluate("""() => {
          const real = Date.now.bind(Date);
          Date.now = () => real() + 6 * 60 * 1000;
        }""")
        page.click(tab.format("snowball"))
        page.click(tab.format("duration"))
        page.wait_for_function("() => document.querySelector("
                               "'#bi-duration-mount .dw-caption')"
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
