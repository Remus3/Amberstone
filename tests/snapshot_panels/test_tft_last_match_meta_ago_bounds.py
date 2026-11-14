"""
tests/snapshot_panels/test_tft_last_match_meta_ago_bounds.py
S144-U-455 (s144 uiux): the TFT Post Game Review meta line says how long ago
the game ended only when the stored time is an honest local time stamp that
is not in the future, and otherwise reads "TFT" alone.

WHY. web/js/panels/last_match.js _renderTftLastMatch painted
`TFT - ${_fmtAgo(m.timestamp)}`. The shared _fmtAgo runs Date.parse over
String(timestamp) and reads any delta under a minute as "just now", so a
stamp in the future (clock skew, or a junk value that parses) read "TFT -
just now" however far ahead it was, the year alone "2026" parsed as 1 Jan
and read "TFT - <n>d ago", "12345" parsed as the year 12345 and read "just
now", a list holding a stamp parsed through its String() form, a rolled-over
day ("2026-02-30" is 2 Mar) read as a real day, a stamp before TFT existed
read "<thousands>d ago", and a missing one painted the dangling "TFT - -".
S144-U-449 / -450 / -452 / -453 / -454 closed the same class for the rest of
the review.

Bound. The store writes ended_at_effective with tft/tft_placement.py _TS_FMT
"%Y-%m-%d %H:%M:%S" in local time (dashboard/builders_last_match.py passes
it on as timestamp). A stamp is honest when it is a string of exactly that
shape (a "T" separator is also read), its fields name a real local time (no
roll-over), its year is 2019 or later (TFT shipped in 2019) and it is at
most 300 s in the future (clock skew reads "just now"). Anything else
leaves the time out: the meta line reads "TFT". The thresholds of the "ago"
text are the shared ones (under 60 s "just now", then m / h / d ago).

The page clock is frozen (Date.now) at 2026-11-14 12:00:00 in a UTC browser
context, so every case is deterministic.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_STOCK = _MOCK / "last_match_tft.json"
_MERGED = _MOCK / "last_match_tft_merged.json"

_NOW = datetime(2026, 11, 14, 12, 0, 0)
_NOW_MS = 1794657600000  # Date.UTC(2026, 10, 14, 12, 0, 0)
_FREEZE = f"Date.now = () => {_NOW_MS};"

_READ = """() => ({
  meta: document.getElementById('lm-meta').textContent,
  sub: document.querySelector('#lm-tft .lm-tft-sub').textContent,
  board: document.querySelectorAll('#lm-tft .lm-tft-board > li.lm-tft-unit').length,
})"""


def _stamp(dt, sep=" "):
    return dt.strftime(f"%Y-%m-%d{sep}%H:%M:%S")


def _render(mock_server, pw_browser, body, mode="tft_merged"):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920},
                                 timezone_id="UTC")
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_FREEZE)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    name = "last_match_tft.json" if mode == "tft" else "last_match_tft_merged.json"
    page.route(
        f"**/data/ui_mock/{name}",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "!!document.querySelector('#lm-tft .lm-tft-hero .lm-tft-place')",
            timeout=10_000,
        )
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _with(ts):
    body = json.loads(_MERGED.read_text(encoding="utf-8"))
    body["match"]["timestamp"] = ts
    return body


def test_the_frozen_clock_is_the_one_the_cases_are_built_on():
    assert _NOW_MS == int((_NOW - datetime(1970, 1, 1)).total_seconds() * 1000)


@pytest.mark.parametrize(("fixture", "mode", "want"), [
    (_STOCK, "tft", "TFT - 19d ago"),
    (_MERGED, "tft_merged", "TFT - 19d ago"),
])
def test_the_stored_games_keep_their_time(mock_server, pw_browser, fixture, mode, want):
    body = json.loads(fixture.read_text(encoding="utf-8"))
    out = _render(mock_server, pw_browser, body, mode)
    assert out["meta"] == want, out
    assert out["sub"] == "TFT - Set 18", out
    assert out["board"] == 9, out


@pytest.mark.parametrize(("delta_s", "want"), [
    (0, "TFT - just now"),
    (59, "TFT - just now"),
    (60, "TFT - 1m ago"),
    (5 * 60, "TFT - 5m ago"),
    (3 * 3600, "TFT - 3h ago"),
    (2 * 86400 + 5, "TFT - 2d ago"),
    (400 * 86400, "TFT - 400d ago"),
    (-60, "TFT - just now"),
    (-300, "TFT - just now"),
])
def test_an_honest_stamp_says_how_long_ago(mock_server, pw_browser, delta_s, want):
    out = _render(mock_server, pw_browser, _with(_stamp(_NOW - timedelta(seconds=delta_s))))
    assert out["meta"] == want, (delta_s, out)


def test_a_t_separated_stamp_is_read_the_same(mock_server, pw_browser):
    out = _render(mock_server, pw_browser,
                  _with(_stamp(_NOW - timedelta(hours=3), sep="T")))
    assert out["meta"] == "TFT - 3h ago", out


_JUNK_TS = [
    _stamp(_NOW + timedelta(seconds=301)),
    _stamp(_NOW + timedelta(hours=1)),
    "2099-01-01 00:00:00",
    "2018-12-31 23:59:59",
    "1970-01-01 00:00:00",
    "2026-02-30 10:00:00",
    "2026-11-14 24:00:00",
    "2026-11-14 10:00:00Z",
    "2026-11-14 10:00:00.123",
    " 2026-11-14 10:00:00",
    "2026-11-14",
    "2026",
    "12345",
    "abc",
    "",
    None,
    True,
    1794657600,
    {"ts": "2026-11-14 10:00:00"},
    ["2026-11-14 10:00:00"],
]


@pytest.mark.parametrize("junk", _JUNK_TS)
def test_a_stamp_that_is_no_honest_time_leaves_the_time_out(mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _with(junk))
    assert out["meta"] == "TFT", (junk, out)
    assert out["sub"] == "TFT - Set 18", out
    assert out["board"] == 9, out
