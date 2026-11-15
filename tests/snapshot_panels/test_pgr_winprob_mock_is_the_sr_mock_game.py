"""S144-U-571: the Post Game Review win-probability mock is the curve the
route really returns for the SR mock's own game.

THE DEFECT. web/js/panels/pgr_winprob.js answers ?ui_mock=1 with
web/data/ui_mock/pgr_winprob.json, drawn under the SR Post Game Review mock
(web/data/ui_mock/last_match_sr.json: a 30:32 game the operator's team 100
WON, +7.3k gold, 32 kills to 20). That file was another game: 21 events
running to 39:27, the operator's win probability ending at 5.0%, so the
card drew a lost game nine minutes longer than the page around it, with an
x axis ending "39:27", a red "behind" fill and "fallback estimator" (its
model was null, which GET /api/post-game-wpa never sends: the route always
names "trained" or "fallback", and adds totals and you_flagged).

THE RULING. The SR mock's timeline
(tests/fixtures/match_v5_timeline_sr_ui_mock.json, S144-U-531) now also
carries the recorded game's CHAMPION_KILLs, re-seated with their assists
and thinned evenly per side to the fixture's team kills (32 / 20), and
pgr_winprob.json is exactly the route's payload over that timeline: the
timeline stored through the rewind store's own writer
(scripts/rewind_scraper SCHEMA / parse_frame / parse_event / insert_rows)
under the timeline's match id, then GET /api/post-game-wpa through
dashboard/routes_post_game_wpa with the tracked model. Only elapsed_ms is
not compared (a timing).

Synthetic ids only (RM-906).
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WEB = ROOT / "web"
MOCK = WEB / "data" / "ui_mock" / "pgr_winprob.json"
LAST_SR = WEB / "data" / "ui_mock" / "last_match_sr.json"
TIMELINE = ROOT / "tests" / "fixtures" / "match_v5_timeline_sr_ui_mock.json"

VIEWPORTS = [(1920, 1080), (1920, 920)]

_WS_STUB = """
(() => {
  class FakeWS {
    constructor() { this.readyState = 0; }
    send() {} close() {}
    addEventListener() {} removeEventListener() {}
  }
  window.WebSocket = FakeWS;
})();
"""


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _enriched():
    return _load(LAST_SR)["match"]["enriched"]


def _timeline_events():
    return [e for f in _load(TIMELINE)["info"]["frames"] for e in f["events"]]


class _Stub:
    def __init__(self, path: str):
        self.path = path
        self.sent: list[tuple[int, bytes]] = []

    def _send(self, status, body, content_type="application/json"):
        self.sent.append((status, body))


def _derive(tmp_path: Path, monkeypatch) -> dict:
    """GET /api/post-game-wpa over the SR mock's timeline, stored the way
    the rewind store stores a Match-V5 timeline."""
    from scripts.rewind_scraper import (
        SCHEMA, insert_rows, parse_event, parse_frame,
    )
    from dashboard import routes_post_game_wpa as route

    tl = _load(TIMELINE)
    mid = tl["metadata"]["matchId"]
    db = tmp_path / "rewind_history.db"
    conn = sqlite3.connect(str(db))
    try:
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO matches(match_id, queue_id, map_id, "
                     "has_timeline) VALUES (?, 420, 11, 1)", (mid,))
        frames, events = [], []
        for fr in tl["info"]["frames"]:
            frames.extend(parse_frame(fr, mid))
            events.extend(parse_event(ev, mid) for ev in fr["events"])
        insert_rows(conn, "timeline_frames", frames)
        insert_rows(conn, "timeline_events", events)
        conn.commit()
    finally:
        conn.close()
    monkeypatch.setattr(route, "_REWIND_DB", db)
    monkeypatch.setattr(route, "_you_flagged", lambda _m: [])
    route._CACHE.clear()
    h = _Stub(f"/api/post-game-wpa?match_id={mid}")
    route._serve_post_game_wpa(h)
    route._CACHE.clear()
    assert len(h.sent) == 1 and h.sent[0][0] == 200, h.sent
    return json.loads(h.sent[0][1])


def test_premise_the_timeline_kills_land_on_the_roster():
    roster = _enriched()["roster"]
    end_ms = _load(TIMELINE)["info"]["frames"][-1]["timestamp"]
    kills = [e for e in _timeline_events() if e["type"] == "CHAMPION_KILL"]
    by_side = {100: 0, 200: 0}
    deaths = {100: 0, 200: 0}
    for k in kills:
        assert 0 < k["timestamp"] <= end_ms, k
        by_side[100 if k["killerId"] <= 5 else 200] += 1
        deaths[100 if k["victimId"] <= 5 else 200] += 1
        assert (k["killerId"] <= 5) != (k["victimId"] <= 5), k
        same = [a for a in k["assistingParticipantIds"]
                if (a <= 5) == (k["killerId"] <= 5)]
        assert same == k["assistingParticipantIds"], k
    for team in (100, 200):
        rows = [r for r in roster if r["team_id"] == team]
        assert by_side[team] == sum(r["kills"] for r in rows) > 0
        assert deaths[team] == sum(r["deaths"] for r in rows)
    # The ribbon's First Blood is unchanged: still the 3:08 ally kill.
    first = min(kills, key=lambda e: e["timestamp"])
    assert (first["timestamp"], first["killerId"], first["victimId"]) == (
        188360, 1, 6)


def test_the_mock_is_the_route_payload(tmp_path, monkeypatch):
    got = _derive(tmp_path, monkeypatch)
    mock = _load(MOCK)
    assert list(mock.keys()) == list(got.keys())
    got.pop("elapsed_ms")
    mock.pop("elapsed_ms")
    assert mock == got


def test_the_curve_is_the_game_the_page_draws():
    mock = _load(MOCK)
    enr = _enriched()
    assert enr["team_id"] == 100 and enr["win"] is True
    evs = mock["events"]
    assert mock["model"] == "trained" and mock["ok"] is True
    assert mock["event_count"] == len(evs) == len(_timeline_events())
    assert all(0 < e["game_time"] <= enr["game_duration_s"] for e in evs)
    # Team 100 won: the operator's win probability ends ahead.
    assert evs[-1]["prob_after"] > 0.5
    assert mock["you_flagged"] == [] and mock["cached"] is False


def _fmt(sec: int) -> str:
    return f"{sec // 60}:{sec % 60:02d}"


@pytest.mark.parametrize("vp", VIEWPORTS, ids=lambda v: f"{v[0]}x{v[1]}")
def test_the_card_draws_the_mock_game(mock_server, pw_browser, vp):
    mock = _load(MOCK)
    evs = mock["events"]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#pgr-winprob-mount .pwp-line",
                               state="attached", timeout=15_000)
        got = page.evaluate(
            """(() => {
              const m = document.getElementById('pgr-winprob-mount');
              const q = (s) => m.querySelector(s);
              const sub = q('.pwp-sub');
              const pts = q('.pwp-line').getAttribute('points').trim()
                .split(/\\s+/);
              return {
                hidden: m.hidden,
                visible: m.checkVisibility(),
                sub: sub.textContent,
                subPx: parseFloat(getComputedStyle(sub).fontSize),
                titlePx: parseFloat(getComputedStyle(q('.pwp-title')).fontSize),
                end: q('.pwp-xlab-end').textContent,
                area: q('.pwp-area').getAttribute('class'),
                points: pts.length,
                lastY: parseFloat(pts[pts.length - 1].split(',')[1]),
                dots: m.querySelectorAll('.pwp-dot').length,
                titles: [...m.querySelectorAll('.pwp-dot title')]
                  .map((t) => t.textContent),
                overflow: document.documentElement.scrollWidth
                  - document.documentElement.clientWidth,
              };
            })()""")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["visible"] and not got["hidden"]
    assert got["sub"] == (f"your win probability over the match . "
                          f"{len(evs)} events . model v{mock['model_version']}")
    assert got["subPx"] >= 16 and got["titlePx"] >= 16
    assert got["end"] == _fmt(max(e["game_time"] for e in evs))
    assert "pwp-area-ally" in got["area"]
    assert got["points"] == len(evs)
    # viewBox 0..180, plot 12..158, 50% at y 85: the last point sits above.
    assert got["lastY"] < 85
    tops = [p["game_time"] for p in mock["top_phases"]]
    assert got["dots"] >= len(tops)
    assert got["overflow"] <= 0
    for t in tops:
        assert any(f" {_fmt(t)} " in s for s in got["titles"]), (t, got)
