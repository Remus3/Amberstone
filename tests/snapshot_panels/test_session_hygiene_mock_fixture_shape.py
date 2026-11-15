"""
tests/snapshot_panels/test_session_hygiene_mock_fixture_shape.py
The Session ?ui_mock=1 fixture's SHOULD I QUEUE block is what the
session-hygiene route really answers for the fixture's own games, and an
inert readiness factor whose bucket holds games names them instead of
claiming "no data" (s144 lane uiux, S144-U-469).

Measured before the fix, web/data/ui_mock/session.json `session_hygiene`
against core/session_hygiene.py `compute_session_hygiene` (the dict
dashboard/routes_session_hygiene.py passes through, plus cached and
elapsed_ms):
  - the Session strip and MATCHES list paint SIX games in one session
    (S144-U-466), but the readiness block said n=3, current_session_games 2,
    "next game is #3 this session" and a position tilt of 1 / 1 / 1 games -
    a session two games old under a six-game strip;
  - it lacked the route's other keys (now_ms, session_gap_ms, min_games,
    overall_wins, session_detection, wr_by_hour, wr_by_weekday, rust,
    same_champ_requeue, cached, elapsed_ms) and its rows lacked wins and
    wr_blended;
  - computed for the fixture's own six games (one Saturday session, the last
    ended 24 min before now), the route answers n=6, next game #7, GREEN 50
    at MED confidence on the day-of-week factor (6 Saturday games, +0.0),
    with the rust factor inert on a 3-game bucket. The card painted that
    bucket "no data" (web/js/panels/session_hygiene.js `_factorRow`) though
    it holds 3 games: `_readiness` leaves a factor out whenever its bucket
    holds fewer than min_games (5).

Contract pinned here:
  - the fixture block, minus the route's cached / elapsed_ms, equals
    `compute_session_hygiene` over a synthetic store holding exactly the
    fixture's match rows (game end = the stored timestamp, start = end -
    duration_s; UTC injected so the result does not depend on the box),
    at the block's own now_ms, and it agrees with the Session strip;
  - rendered (headless Chromium, /?ui_mock=1#session): the card paints the
    computed head, notes and counts, the 3-game inert row reads
    "n=3, need 5" and the empty one "no data", and no page error.
Values are synthetic (no real game id, match id, puuid or Riot ID).
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "session.json"

# Data Dragon champion keys (synthetic games; only equality is read, by the
# same-champ requeue tally) and the queue each fixture mode is played in.
_CHAMP_ID = {"Renata Glasc": 888, "Senna": 235, "Jinx": 222,
             "Tristana": 18, "Kai'Sa": 145}
_QUEUE_ID = {"SR": 420, "ARAM": 450, "ARENA": 1700}
_ROUTE_ONLY = ("cached", "elapsed_ms")


def _body():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _end_ms(ts):
    dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def synthetic_store(matches):
    """An in-memory rewind store holding exactly the fixture's games."""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE matches (game_creation_ts INTEGER, game_end_ts "
        "INTEGER, tracked_win INTEGER, tracked_champion_id INTEGER, "
        "queue_id INTEGER)")
    for m in matches:
        end = _end_ms(m["timestamp"])
        conn.execute(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?)",
            (end - m["duration_s"] * 1000, end, int(m["win"] is True),
             _CHAMP_ID[m["champion"]], _QUEUE_ID[m["mode"]]))
    return conn


def computed_block(body, now_ms):
    from core.session_hygiene import compute_session_hygiene

    conn = synthetic_store(body["matches"])
    try:
        return compute_session_hygiene(
            now_ms=now_ms, tz=timezone.utc, conn=conn)
    finally:
        conn.close()


def test_fixture_block_is_what_the_route_computes_for_its_games():
    body = _body()
    hyg = body["session_hygiene"]
    assert isinstance(hyg.get("cached"), bool), hyg.get("cached")
    ms = hyg.get("elapsed_ms")
    assert isinstance(ms, int) and not isinstance(ms, bool) and ms >= 0, ms
    got = {k: v for k, v in hyg.items() if k not in _ROUTE_ONLY}
    want = computed_block(body, hyg["now_ms"])
    assert list(got) == list(want), (list(got), list(want))
    for k in want:
        assert got[k] == want[k], (k, got[k], want[k])


def test_fixture_block_agrees_with_the_session_strip():
    body = _body()
    hyg = body["session_hygiene"]
    games = body["games"]
    last_end = max(_end_ms(m["timestamp"]) for m in body["matches"])
    gap = hyg["now_ms"] - last_end
    assert 0 < gap <= hyg["session_gap_ms"], gap
    assert hyg["n"] == games == len(body["matches"]), (hyg["n"], games)
    det = hyg["session_detection"]
    assert det == {"session_count": 1, "current_session_games": games,
                   "gap_since_last_ms": gap, "in_session": True}, det
    ctx = hyg["readiness"]["context"]
    assert ctx["current_session_games"] == games, ctx
    assert ctx["next_position"] == games + 1, ctx
    notes = [f["note"] for f in hyg["readiness"]["factors"]]
    assert notes[0] == f"next game is #{games + 1} this session", notes
    tilt = [r["games"] for r in hyg["wr_by_session_position"]]
    assert tilt == [1] * games + [0] * (8 - games), tilt
    wins = sum(1 for m in body["matches"] if m["win"] is True)
    assert hyg["overall_wins"] == wins, (hyg["overall_wins"], wins)


_READ = """() => {
  const card = document.getElementById('session-hygiene-card');
  const t = (sel) => (card.querySelector(sel) || {}).textContent;
  return {
    score: t('.sh-score'), state: t('.sh-state'), conf: t('.sh-conf'),
    basis: t('.sh-basis'), caption: t('.sh-caption'),
    factors: [...card.querySelectorAll('.sh-factor')].map((f) => ({
      inert: f.classList.contains('is-inert'),
      note: (f.querySelector('.sh-factor-note') || {}).textContent,
      val: f.querySelector('.sh-factor-val').firstChild.textContent,
      n: (f.querySelector('.sh-factor-n') || {}).textContent,
    })),
    tilt: [...card.querySelectorAll('.sh-tilt-col')].map(
      (c) => c.getAttribute('title')),
  };
}"""


def test_fixture_card_paints_the_computed_read(mock_server, pw_browser):
    body = _body()
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    text = json.dumps(body)
    page.route("**/data/ui_mock/session.json", lambda r: r.fulfill(
        status=200, content_type="application/json", body=text))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#session",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#session-hygiene-card .sh-caption",
                               state="visible", timeout=10_000)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
    assert got["score"] == "50/100", got
    assert got["state"] == "GREEN", got
    assert got["conf"] == "MED", got
    assert got["basis"] == (
        "Based on 1 of 4 context factors with >= 5 games."), got
    assert "62.5% baseline" in got["caption"], got["caption"]
    assert "(n=6)" in got["caption"], got["caption"]
    assert got["factors"] == [
        {"inert": True, "note": "next game is #7 this session",
         "val": "-", "n": "no data"},
        {"inert": True, "note": "0.4h since last game",
         "val": "-", "n": "n=3, need 5"},
        {"inert": True, "note": "local hour 15", "val": "-", "n": "no data"},
        {"inert": False, "note": "Sat", "val": "+0.0pt", "n": "n=6"},
    ], got["factors"]
    assert len(got["tilt"]) == 8, got["tilt"]
    assert got["tilt"][5] == "game #6: - over 1 game", got["tilt"]
    assert got["tilt"][6] == "game #7: - over 0 games", got["tilt"]
