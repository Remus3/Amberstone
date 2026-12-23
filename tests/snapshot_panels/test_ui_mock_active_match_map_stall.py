"""
tests/snapshot_panels/test_ui_mock_active_match_map_stall.py
The Active Match MAP pane's status line when the vision feed stalls
(session 144, lane uiux, S144-U-221).

core/vision_tracker.py stamps each state it writes with t_now = time.time()
(every 0.75 s). When the Live Client relay goes stale (age past
_RELAY_MAX_AGE_S) the tracker resets in memory but stops writing, so
data/vision_state.json keeps its last in-game state and /api/vision-state
(dashboard/routes_diag.py _serve_vision_state) keeps serving it with a 200.
The status line repainted that same answer every 500 ms: "9:47 - 4 on bridge
- 1 dead" for the rest of the game, a count of enemies the feed no longer
watched. A poll that failed with an answer cached kept the last line too.

The pane now times how long the feed has gone without a new t_now (on the
page clock, so no skew between the box and the viewer) and past 10 s reads
"vision feed stalled at 9:47 - Ns ago". A feed whose t_now keeps moving
keeps its counts (the positive control), and a stalled feed that starts
writing again gets them back.

S144-U-222: the rest of the pane read the same frozen answer as live. The
per-enemy roster kept "on bridge" in green and a "DEAD 18s" respawn countdown
that never ticked, and in SR the gank band kept "WARN Nidalee missing 25s -
ward / back off" up for the rest of the game. While the feed is stalled every
roster row reads "no feed" in a neutral state and the gank band stands down;
both come back with the feed.

S144-U-228: the SR canvas under the roster kept drawing the frozen answer as
live too. Ahri stayed a bright dot with a white ring at her last position, the
mark of an enemy the feed sees right now, and Nidalee kept a red "Nidale 25s"
MIA badge whose seconds never moved. While the feed is stalled every enemy
with a last position is drawn as a faint last-known dot (the ghost floor a
long-missing enemy already gets) and no MIA badge is drawn; both come back
with the feed.

Time moves with Playwright's clock (installed before navigation). Drive
path: /?ui_mock=1&mode=<mayhem|sr>#active-match with an empty /api/state.
S144-Q-524: the clock is stopped once the pane is up, so only the test moves
the feed's age. It used to run on while a tick waited for its answer, and an
answer 700 ms late read as a stall 5 s in.
"""
import json
import re
import struct
import zlib

import pytest

from tests.snapshot_panels._answer_watch import close_watched, freeze_clock
from tests.snapshot_panels.conftest import _WS_STUB

_ENEMIES = ["Sett", "Jinx", "Brand", "Malphite", "Lux"]

_STATUS_JS = (
    "() => (document.getElementById('am-map-status') || {}).textContent || ''"
)
_FRESH = "9:47 - 4 on bridge - 1 dead"
_STALLED = re.compile(r"^vision feed stalled at 9:47 - (\d+)s ago$")

_ROSTER_JS = """() => Array.from(document.querySelectorAll(
  '#am-map-roster .am-mr-row')).map((r) => [
    (r.querySelector('.am-mr-name') || {}).textContent || '',
    r.dataset.state || '',
    (r.querySelector('.am-mr-state') || {}).textContent || ''])"""
_ROSTER_FRESH = [
    [n, "dead", "DEAD 18s"] if n == "Lux" else [n, "ok", "on bridge"]
    for n in _ENEMIES
]
_ROSTER_STALE = [[n, "stale", "no feed"] for n in _ENEMIES]

_GANK_JS = """() => { const g = document.getElementById('am-map-gank');
  return g && getComputedStyle(g).display !== 'none' ? g.textContent : ''; }"""
_SR_FRESH = "9:47 - 1 visible - 1 MIA - 0 dead"
_SR_GANK = "WARN Nidalee missing 25s - ward / back off"


def _png(w, h):
    raw = b"".join(b"\x00" + b"\x40\x80\x40" * w for _ in range(h))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


_MAP_PNG = _png(512, 512)


def _vs(t_now):
    """A Mayhem state at the fixture's 9:47, shaped like
    core/vision_tracker.py state(): KIWI, no positions, one enemy dead."""
    return {
        "t_now": t_now, "game_time": 587.0, "game_mode": "KIWI",
        "active_team": "ORDER",
        "enemies": {
            name: {"champion": name, "team": "CHAOS", "level": 12,
                   "is_dead": name == "Lux",
                   "respawn_in_s": 18.0 if name == "Lux" else None,
                   "visible": name != "Lux", "missing_for_s": None,
                   "last_seen_pos": None, "last_seen_t": 587.0,
                   "last_seen_zone": "on_bridge"}
            for name in _ENEMIES
        },
        "summary": {"visible_count": 4, "missing_count": 0, "dead_count": 1,
                    "total": 5},
    }


def _vs_sr(t_now):
    """An SR state at 9:47: Ahri seen mid, Nidalee 25 s gone from the river
    (the gank band's jungler shape)."""
    return {
        "t_now": t_now, "game_time": 587.0, "game_mode": "CLASSIC",
        "active_team": "ORDER",
        "enemies": {
            "Ahri": {"champion": "Ahri", "team": "CHAOS", "level": 9,
                     "is_dead": False, "respawn_in_s": None, "visible": True,
                     "missing_for_s": None,
                     "last_seen_pos": {"x": 7400, "z": 7400},
                     "last_seen_t": 587.0, "last_seen_zone": "MID"},
            "Nidalee": {"champion": "Nidalee", "team": "CHAOS", "level": 8,
                        "is_dead": False, "respawn_in_s": None,
                        "visible": False, "missing_for_s": 25.0,
                        "last_seen_pos": {"x": 9800, "z": 4400},
                        "last_seen_t": 562.0, "last_seen_zone": "RIVER"},
        },
        "summary": {"visible_count": 1, "missing_count": 1, "dead_count": 0,
                    "total": 2},
    }


class _Feed:
    """The /api/vision-state stand-in.

    kind: 'live' writes a new t_now on
    every poll, 'frozen' serves one file forever, 'dead' answers 503.
    (main.js's Home minimap polls the same route, so a feed switches state
    by an explicit call, never by a hit count.) hold_ms keeps back every
    answer."""

    hold_ms = 0

    def __init__(self, kind, shape=_vs):
        self.kind = kind
        self.shape = shape
        self.hits = 0

    def __call__(self, route):
        self.hits += 1
        hit, kind = self.hits, self.kind
        if self.hold_ms:
            route.request.frame.page.wait_for_timeout(self.hold_ms)
        if kind == "dead":
            route.fulfill(status=503, content_type="application/json",
                          body="{}")
            return
        t_now = 1_700_000_000.0 + (hit if kind == "live" else 0)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(self.shape(t_now)))


# The open-request count, measured in the page: wraps window.fetch and counts
# the /api/vision-state requests active_match.js sends (by the caller's stack;
# main.js's Home minimap polls the same route) until each is answered in full,
# fails, or its signal aborts. test_ui_mock_active_match_map_hung_feed.py reads it too.
_COUNT_JS = r"""
(() => {
  const s = { open: 0, max: 0, started: 0 };
  window.__amVs = s;
  const orig = window.fetch;
  window.fetch = function (input, opts) {
    const p = orig.apply(this, arguments);
    const url = String((input && input.url) || input);
    if (url.indexOf('/api/vision-state') < 0) return p;
    if (String(new Error().stack).indexOf('active_match.js') < 0) return p;
    s.started += 1;
    s.open += 1;
    if (s.open > s.max) s.max = s.open;
    let closed = false;
    const close = () => { if (!closed) { closed = true; s.open -= 1; } };
    const sig = opts && opts.signal;
    if (sig) sig.addEventListener('abort', close);
    p.then((r) => r.clone().arrayBuffer()).then(close, close);
    return p;
  };
})();
"""

# web/js/panels/active_match.js _AM_TICK_MS: the poll's setInterval period.
_TICK_MS = 500


def _open(pw_browser, mock_server, feed, mode="mayhem", fresh=_FRESH,
          count=True):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    if count:
        page.add_init_script(_COUNT_JS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/vision-state*", feed)
    page.route("**/img/map/*", lambda r: r.fulfill(
        status=200, content_type="image/png", body=_MAP_PNG))
    page.goto(
        mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "(document.getElementById('am-sub')?.dataset.amState || '')"
        " === 'live'",
        timeout=10_000,
    )
    page.wait_for_function(
        f"({_STATUS_JS})() === {json.dumps(fresh)}", timeout=10_000,
    )
    freeze_clock(page)
    if count:
        # RM-2316: stopping the clock fires one more poll. Left open, it was
        # answered by whichever kind the test switched the feed to next, or by
        # the live one, so the page's request times moved by 500 ms per run.
        _answered(page)
    return ctx, page, errors


def _answered(page):
    """Wait until the pane's poll has no request open."""
    page.wait_for_function("() => window.__amVs.open === 0", timeout=5_000)


def _land(page):
    """Let the polls the clock fired land, then read the status line."""
    _answered(page)
    page.clock.run_for(_TICK_MS)
    _answered(page)
    page.wait_for_timeout(100)      # the page's own turn to paint
    return page.evaluate(_STATUS_JS)


def _advance(page, ms):
    """Run the page clock forward, then let the polls it fired land.

    s181: tick by tick (_advance_answered), never one run_for(ms). After a
    feed switch the first frozen answer still carries a NEW t_now (the live
    feed's last one differs), so it counts as an advance at the page time it
    LANDS. With one run_for, a slow runner kept that request open through
    the whole span and it landed at the end: stale age 0, the fresh line
    "9:47 - 1 visible - 1 MIA - 0 dead" instead of "vision feed stalled"
    (CI run 47497669412, the [frozen] gank-band case). Settling each tick
    makes the landing time a property of the poll, not of the runner."""
    return _advance_answered(page, ms)


def _advance_answered(page, ms):
    """Run the page clock forward one poll tick at a time, and let each
    tick's request settle before the next tick fires.

    s172: one clock.run_for(ms) fires every tick in the span, and a tick that
    finds a request still open sends nothing, so how many requests a long run
    sends depends on how much REAL time the run spends between timers. The
    Playwright 1.64 clock yielded a real setTimeout after each timer;
    1.65 (Dependabot #34) yields a postTask, so a 6 s run sent 6 or 7
    requests where it had sent 8 or more, and on the CI runner a 15 s run
    reached only 6 hits. Stepping tick by tick and waiting on the page's own
    open-request count makes the number of requests a property of the poll,
    not of the clock's yield or the runner's speed. Needs _open(count=True).
    """
    assert page.evaluate("() => !!window.__amVs"), (
        "premise: the request counter is installed"
    )
    for _ in range(ms // _TICK_MS):
        page.clock.run_for(_TICK_MS)
        _answered(page)
    return _land(page)


def test_a_live_feed_keeps_its_counts(mock_server, pw_browser):
    """Positive control: t_now moves on every poll, so 15 s on the line
    still paints the counts."""
    feed = _Feed("live")
    ctx, page, errors = _open(pw_browser, mock_server, feed, count=True)
    try:
        got = _advance_answered(page, 15_000)
        assert got == _FRESH, got
        assert feed.hits > 10, feed.hits
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


@pytest.mark.parametrize("hold_ms", [0, 700], ids=["at_once", "held"])
@pytest.mark.parametrize("kind", ["frozen", "dead"])
def test_a_stalled_feed_says_so_instead_of_repeating_its_counts(
    kind, hold_ms, mock_server, pw_browser
):
    """frozen: the tracker stopped writing and the server keeps serving its
    last file. dead: the poll itself fails with an answer cached. held: the
    answers of the first 5 s come 700 ms late, which must not age the feed."""
    feed = _Feed("live")
    ctx, page, errors = _open(pw_browser, mock_server, feed)
    try:
        feed.kind = kind
        # Under the 10 s threshold the last counts still stand.
        feed.hold_ms = hold_ms
        got = _advance(page, 5_000)
        feed.hold_ms = 0
        assert got == _FRESH, (kind, got)
        assert page.evaluate(_ROSTER_JS) == _ROSTER_FRESH, kind
        got = _advance(page, 10_000)
        m = _STALLED.match(got)
        assert m, (kind, got)
        assert 11 <= int(m.group(1)) <= 20, (kind, got)
        assert "on bridge" not in got and "dead" not in got, got
        # S144-U-222: no roster row reads the frozen answer as live.
        assert page.evaluate(_ROSTER_JS) == _ROSTER_STALE, kind
        # The line is drawn, not collapsed.
        assert page.evaluate(
            "document.getElementById('am-map-status').offsetHeight > 0"
        )
        # The tracker writes again: the counts come back.
        feed.kind = "live"
        got = _advance(page, 1_000)
        assert got == _FRESH, (kind, got)
        assert page.evaluate(_ROSTER_JS) == _ROSTER_FRESH, kind
    finally:
        close_watched(ctx, page, ())
    assert not errors, errors[:3]


def test_a_stale_roster_row_reads_neutral_not_live(mock_server, pw_browser):
    """The "no feed" mark paints in the dim text colour at normal weight, not
    the live green / red / amber of a row the feed vouches for."""
    feed = _Feed("live")
    ctx, page, errors = _open(pw_browser, mock_server, feed)
    try:
        feed.kind = "frozen"
        _advance(page, 15_000)
        styles = page.evaluate("""() => {
          const probe = document.createElement('span');
          probe.style.color = 'var(--text-dim)';
          document.getElementById('am-map-roster').appendChild(probe);
          const dim = getComputedStyle(probe).color;
          probe.remove();
          return {dim, rows: Array.from(document.querySelectorAll(
            '#am-map-roster .am-mr-row .am-mr-state')).map((s) => [
              getComputedStyle(s).color, getComputedStyle(s).fontWeight])};
        }""")
        assert len(styles["rows"]) == len(_ENEMIES), styles
        for color, weight in styles["rows"]:
            assert color == styles["dim"], styles
            assert weight == "400", styles
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


@pytest.mark.parametrize("kind", ["frozen", "dead"])
def test_sr_gank_band_stands_down_while_the_feed_is_stalled(
    kind, mock_server, pw_browser
):
    """SR: a jungler 25 s gone from the river raises the gank band while the
    feed is live (the positive control); a stalled feed takes it down and
    marks the roster, and the feed's return brings both back."""
    feed = _Feed("live", _vs_sr)
    ctx, page, errors = _open(pw_browser, mock_server, feed, mode="sr",
                              fresh=_SR_FRESH)
    try:
        page.wait_for_function(
            f"({_GANK_JS})() === {json.dumps(_SR_GANK)}", timeout=10_000)
        assert page.evaluate(_ROSTER_JS) == [
            ["Ahri", "ok", "MID"], ["Nidalee", "mia", "MIA 25s"]]
        feed.kind = kind
        got = _advance(page, 15_000)
        assert _STALLED.match(got), (kind, got)
        assert page.evaluate(_GANK_JS) == "", kind
        assert page.evaluate(_ROSTER_JS) == [
            ["Ahri", "stale", "no feed"], ["Nidalee", "stale", "no feed"]]
        feed.kind = "live"
        got = _advance(page, 1_000)
        assert got == _SR_FRESH, (kind, got)
        assert page.evaluate(_GANK_JS) == _SR_GANK, kind
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


# S144-U-228: the SR canvas layer. Ahri sits at the world centre and Nidalee
# at (9800, 4400) on the 14800 CLASSIC map; a dot's centre pixel alpha says
# how it was drawn (0.95 live, 0.25 the ghost floor), and the MIA badge is the
# only rgba(185, 28, 28, 0.85) fill on the layer (S144-U-230; it was
# rgba(220, 38, 38, 0.85)).
_CANVAS_JS = """() => {
  const cv = document.getElementById('am-map-overlay');
  if (!cv || getComputedStyle(cv).display === 'none'
      || cv.width < 4 || cv.height < 4) return null;
  const ctx = cv.getContext('2d');
  const w = cv.width, h = cv.height;
  const at = (x, z) => ctx.getImageData(
    Math.round(x / 14800 * w), Math.round(h - z / 14800 * h), 1, 1).data[3];
  const d = ctx.getImageData(0, 0, w, h).data;
  let badge = 0;
  for (let i = 0; i < d.length; i += 4) {
    if (d[i] >= 170 && d[i + 1] <= 60 && d[i + 2] <= 60
        && d[i + 3] >= 180) badge++;
  }
  return {ahri: at(7400, 7400), nidalee: at(9800, 4400), badge};
}"""
_LIVE_ALPHA = 200     # 0.95 -> 242
_GHOST_ALPHA = 80     # the 0.25 ghost floor -> 64


@pytest.mark.parametrize("kind", ["frozen", "dead"])
def test_sr_canvas_draws_last_known_dots_while_the_feed_is_stalled(
    kind, mock_server, pw_browser
):
    """Live (the positive control): Ahri is a bright dot and Nidalee a ghost
    with a red MIA badge. Stalled: both are faint last-known dots, still at
    their last positions, and no badge is drawn. The feed's return brings the
    live dot and the badge back."""
    feed = _Feed("live", _vs_sr)
    ctx, page, errors = _open(pw_browser, mock_server, feed, mode="sr",
                              fresh=_SR_FRESH)
    try:
        page.wait_for_function(
            f"(({_CANVAS_JS})() || {{}}).badge > 0", timeout=10_000)
        live = page.evaluate(_CANVAS_JS)
        assert live["ahri"] >= _LIVE_ALPHA, live
        assert 0 < live["nidalee"] <= _GHOST_ALPHA, live
        feed.kind = kind
        got = _advance(page, 15_000)
        assert _STALLED.match(got), (kind, got)
        stale = page.evaluate(_CANVAS_JS)
        assert stale is not None, kind
        assert 0 < stale["ahri"] <= _GHOST_ALPHA, (kind, stale)
        assert 0 < stale["nidalee"] <= _GHOST_ALPHA, (kind, stale)
        assert stale["badge"] == 0, (kind, stale)
        feed.kind = "live"
        got = _advance(page, 1_000)
        assert got == _SR_FRESH, (kind, got)
        back = page.evaluate(_CANVAS_JS)
        assert back["ahri"] >= _LIVE_ALPHA, (kind, back)
        assert back["badge"] > 0, (kind, back)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
