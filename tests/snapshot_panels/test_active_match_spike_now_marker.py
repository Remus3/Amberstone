"""tests/snapshot_panels/test_active_match_spike_now_marker.py.

S144-U-479 (s144 uiux cycle 474) - the Active Match spike-curve "now"
marker sits at the live game minute, not at minute 0.

THE DEFECT. /api/state.liveclient is dashboard/_liveclient.py
liveclient_summary(); web/js/main.js hands it to the Active Match render
as ctx.liveclient. The summary sends the game clock as game_time_s and
never a gameData block - only the ?ui_mock=1 Active Match fixtures carry
the raw Live Client envelope (gameData.gameTime). web/js/panels/
active_match.js _renderSpikeCurveFromCtx read lc.gameData.gameTime alone
and fell back to 0, so in a real game the dashed "now" line of the BUILD
pane's power-curve sparkline sat at minute 0 for the whole match.

THE FIX. _amLiveNowMinute(lc): game_time_s first, gameData.gameTime
second (the fixtures), null (no marker) for an absent or junk clock,
rounded to the minute and clamped to the 0..40 axis.

WHAT IS MEASURED (real headless Chromium, the real summary producer):
  - liveclient_summary() over a synthetic raw envelope sends game_time_s
    and no gameData key (the consumer reads what is sent);
  - that summary, fed to _renderSpikeCurveFromCtx with a stubbed
    /api/spike-curve, draws the dashed "now" line at the game minute
    (red on the prior JS: at minute 0);
  - a raw-envelope liveclient (the ui_mock shape) still draws it at its
    gameData minute;
  - a summary with no usable clock draws the curves with no "now" line.

Summoner names are synthetic; champion names are public catalogue names;
no game id, match id, puuid or Riot ID.
"""
from __future__ import annotations

import re
import types

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Real rows out of web/data/champions_index.json byId ({numericKey -> Slug}).
_BY_ID = {
    "222": "Jinx", "412": "Thresh", "64": "LeeSin", "157": "Yasuo",
    "36": "DrMundo", "145": "Kaisa", "25": "Morgana", "121": "Khazix",
    "20": "Nunu", "62": "MonkeyKing",
}
_NAMES = ["Jinx", "Thresh", "Lee Sin", "Yasuo", "Dr. Mundo",
          "Kai'Sa", "Morgana", "Kha'Zix", "Nunu & Willump", "Wukong"]
# The Live Client serves rawChampionName as a localization key.
_RAW = ["Jinx", "Thresh", "LeeSin", "Yasuo", "DrMundo",
        "Kaisa", "Morgana", "Khazix", "Nunu", "MonkeyKing"]


def _raw_envelope(game_time: float) -> dict:
    players = []
    for i, (name, raw) in enumerate(zip(_NAMES, _RAW)):
        players.append({
            "summonerName": f"Player{i + 1}",
            "riotIdGameName": f"Player{i + 1}",
            "championName": name,
            "rawChampionName": f"game_character_displayname_{raw}",
            "team": "ORDER" if i < 5 else "CHAOS",
            "level": 11,
            "items": [],
            "scores": {"kills": 1, "deaths": 1, "assists": 1, "creepScore": 120},
            "position": "",
        })
    return {
        "activePlayer": {
            "summonerName": "Player1",
            "riotIdGameName": "Player1",
            "level": 11,
            "currentGold": 400.0,
            "championStats": {"currentHealth": 900.0, "maxHealth": 1500.0},
        },
        "allPlayers": players,
        "gameData": {"gameTime": game_time, "gameMode": "CLASSIC"},
        "events": {"Events": []},
    }


def _summary(monkeypatch, game_time: float) -> dict:
    from core import liveclient_cache
    from dashboard import _liveclient

    snap = types.SimpleNamespace(data=_raw_envelope(game_time), age_s=0.1)
    monkeypatch.setattr(liveclient_cache, "get", lambda: snap)
    out = _liveclient.liveclient_summary()
    assert out, "liveclient_summary returned nothing for the synthetic envelope"
    return out


def _curve(base: int) -> list[dict]:
    return [{"minute": m, "power": base + 3 * m} for m in range(41)]


_SPIKE_BODY = {
    "ok": True,
    "ally": _curve(10),
    "enemy": _curve(8),
    "peaks": {"ally": 20, "enemy": 25},
    "phases": None,
}


@pytest.fixture
def page(mock_server, pw_browser):
    import json as _json

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
    )
    pg = ctx.new_page()
    pg.add_init_script(_WS_STUB)
    errors: list[str] = []
    pg.on("pageerror", lambda err: errors.append(str(err)))
    pg.route(
        "**/api/spike-curve*",
        lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=_json.dumps(_SPIKE_BODY),
        ),
    )
    # Home view: the Active Match render loop does not repaint the mount
    # behind the test's back; #am-spike-curve is static markup either way.
    pg.goto(mock_server.url + "/?ui_mock=1#home",
            wait_until="domcontentloaded", timeout=15_000)
    pg.wait_for_function("() => !!document.getElementById('am-spike-curve')",
                         timeout=15_000)
    yield pg, errors
    ctx.close()


def _now_minute_drawn(pg, lc: dict) -> dict:
    """Drive _renderSpikeCurveFromCtx until the curve lands; return the
    minute the dashed "now" line sits at (None when none is drawn)."""
    return pg.evaluate(
        """async ({lc, byId}) => {
          const items = await import('/js/lib/items_index.js');
          items.CHAMPS.byId = { ...byId };
          items.CHAMPS.version = 'spk-now-' + Math.random();
          items.CHAMPS.ready = true;
          const sc = await import('/js/panels/spike_curve.js');
          sc._resetSpikeCurve();
          const am = await import('/js/panels/active_match.js');
          const mount = document.getElementById('am-spike-curve');
          mount.innerHTML = '';
          let svg = null;
          for (let i = 0; i < 60 && !svg; i++) {
            am.__test._renderSpikeCurveFromCtx({ mode: 'sr', liveclient: lc });
            svg = mount.querySelector('svg.spk-svg');
            if (!svg) await new Promise((r) => setTimeout(r, 50));
          }
          if (!svg) return { svg: false, state: mount.dataset.spkState || '' };
          const plot = svg.querySelector('svg.spk-plot');
          const w = Number((plot.getAttribute('viewBox') || '').split(/\\s+/)[2]);
          const now = Array.from(svg.querySelectorAll('line'))
            .filter((l) => l.getAttribute('stroke-dasharray') === '3,2');
          const xs = now.map((l) => Number(l.getAttribute('x1')));
          // xFn = _scale(0, 40, 0, w): minute m -> m * w / 40.
          const minutes = xs.map((x) => Math.round(x * 40 / w));
          return { svg: true, count: now.length, minutes };
        }""",
        {"lc": lc, "byId": _BY_ID},
    )


def test_the_summary_sends_game_time_s_and_no_game_data(monkeypatch):
    out = _summary(monkeypatch, 1122.4)
    assert out.get("game_time_s") == 1122
    assert "gameData" not in out, sorted(out)
    assert len(out.get("allPlayers") or []) == 10


def test_the_live_summary_draws_now_at_the_game_minute(monkeypatch, page):
    pg, errors = page
    lc = _summary(monkeypatch, 1122.4)  # 18:42 -> minute 19
    r = _now_minute_drawn(pg, lc)
    assert r["svg"], f"the curve never rendered: {r}"
    assert r["count"] == 1, r
    assert r["minutes"] == [19], (
        f"the 'now' line sits at minute {r['minutes']} for an 18:42 game "
        "(the summary sends game_time_s, never gameData)"
    )
    assert errors == []


def test_a_late_live_game_clamps_to_the_axis_end(monkeypatch, page):
    pg, errors = page
    lc = _summary(monkeypatch, 2950.0)  # 49:10
    r = _now_minute_drawn(pg, lc)
    assert r["svg"] and r["minutes"] == [40], r
    assert errors == []


def test_the_raw_envelope_ui_mock_shape_still_draws_now(page):
    pg, errors = page
    lc = _raw_envelope(738.0)  # the ui_mock fixtures' shape: gameData only
    r = _now_minute_drawn(pg, lc)
    assert r["svg"] and r["minutes"] == [12], r
    assert errors == []


def test_no_usable_clock_draws_the_curve_without_a_now_line(monkeypatch, page):
    pg, errors = page
    lc = _summary(monkeypatch, 600.0)
    lc["game_time_s"] = "600"   # junk: not a number
    lc.pop("game_time", None)
    r = _now_minute_drawn(pg, lc)
    assert r["svg"], r
    assert r["count"] == 0, f"a 'now' line was drawn for an unknown clock: {r}"
    assert errors == []


def test_the_reader_names_both_clock_keys():
    """The consumer reads the producer's key; the fixture key stays a fallback."""
    from pathlib import Path

    src = (Path(__file__).resolve().parents[2] / "web" / "js" / "panels"
           / "active_match.js").read_text(encoding="utf-8")
    body = re.search(r"function _amLiveNowMinute\(lc\) \{(.*?)\n\}", src, re.S)
    assert body, "_amLiveNowMinute missing"
    text = body.group(1)
    assert text.index("lc.game_time_s") < text.index("gd.gameTime")
