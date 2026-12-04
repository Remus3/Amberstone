"""
tests/snapshot_panels/test_arena_spike_curve_hidden_s144u665.py
S144-U-665 (session 144, lane uiux): the Active Match spike curve is not
drawn in an Arena game, and its route is not asked there.

THE DEFECT. The BUILD pane's spike curve (#am-spike-curve, web/js/panels/
spike_curve.js) draws two five-champion team power curves from
/api/spike-curve. The route (dashboard/routes_spike_curve.py) answers 400
unless ally and enemy each carry exactly 5 champion ids, and
_renderSpikeCurveFromCtx (web/js/panels/active_match.js) draws the curve
only when liveclient.allPlayers holds exactly 10 players split 5 / 5. An
Arena game is teams of two (the ui_mock Arena roster is 12 players, six
teams of two; a live Arena lobby is never a 5 v 5), so in Arena the strip
could never draw a curve: it read "power curve unavailable" for the whole
game. Measured headless on the recorded Arena row
(fixtures/arena_served.json) with a liveclient block, and under
?ui_mock=1&mode=arena: #am-spike-curve displayed "power curve
unavailable". S144-U-663 hid the ward strip in Arena for the same reason
(a promise the mode cannot keep).

THE FIX. _renderSpikeCurveFromCtx hides the strip in Arena as it does for
a mode with no spike-curve backend (TFT). The spike MARKERS strip is per
champion (level and finished items), works in Arena and is kept.
panel_visibility.js stops offering the Spike Curve row on the ARENA tab
(S144-U-664 rule: a row only where its panel can draw).

Reverses if: the route accepts a roster other than 5 v 5 (the premise
test fails first), or the Arena roster becomes two teams of five.
"""
import copy
import json
from pathlib import Path

from dashboard import routes_spike_curve, routes_spike_markers
from tests.snapshot_panels.conftest import _WS_STUB

_HERE = Path(__file__).parent
_ROOT = _HERE.parent.parent
_SERVED = _HERE / "fixtures" / "arena_served.json"
_MOCK = _ROOT / "web" / "data" / "ui_mock" / "active_match_arena.json"
_LIVE = _ROOT / "web" / "data" / "ui_mock" / "active_match_arena_live.json"


class _Stub:
    def __init__(self, path):
        self.path = path
        self.status = None
        self.body = b""

    def _send(self, status, body, content_type):
        self.status = status
        self.body = body


def _served_live() -> dict:
    """The recorded Arena row plus its own game's liveclient block (the
    served-shape twin, S144-U-668 / S144-U-673), as a live tick."""
    d = json.loads(_SERVED.read_text(encoding="utf-8"))
    out = copy.deepcopy(d)
    out["liveclient"] = json.loads(_LIVE.read_text(encoding="utf-8"))["liveclient"]
    return out


def _render(pw_browser, mock_server, data, query=""):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    asked: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("request", lambda req: asked.append(req.url)
            if "/api/spike-" in req.url else None)
    try:
        page.goto(mock_server.url + "/" + query + "#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0"
            " && document.querySelector('#view-active-match .am-map-shell')",
            timeout=10_000)
        # Two state ticks and the champion index: long enough for a fetch.
        page.wait_for_timeout(1500)
        got = page.evaluate(
            "() => { const out = {};"
            " for (const id of ['am-spike-curve', 'am-spike-markers']) {"
            "  const w = document.getElementById(id);"
            "  out[id] = { display: getComputedStyle(w).display,"
            "   visible: w.checkVisibility(),"
            "   text: (w.textContent || '').trim() }; }"
            " return out; }")
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, errors[:3]
    curve = [u for u in asked if "/api/spike-curve" in u]
    markers = [u for u in asked if "/api/spike-markers" in u]
    return got, curve, markers


def test_premise_route_refuses_any_roster_but_five_v_five():
    routes_spike_curve._reset_caches()
    # Two Arena duos (Jinx + Karma v Garen + Lulu): the route cannot answer.
    h = _Stub("/api/spike-curve?ally=222,43&enemy=86,117&mode=ARENA")
    routes_spike_curve._serve_spike_curve(h)
    assert h.status == 400, h.status
    body = json.loads(h.body.decode("utf-8"))
    assert body["ally_count"] == 2 and body["enemy_count"] == 2, body


def test_premise_markers_route_takes_arena():
    assert "ARENA" in routes_spike_markers._SUPPORTED_MODES


def test_premise_no_arena_team_reaches_five():
    # The audit roster (?ui_mock=1&mode=arena) keeps the duo team ids.
    lc = json.loads(_MOCK.read_text(encoding="utf-8"))["liveclient"]
    teams: dict = {}
    for p in lc["allPlayers"]:
        teams[p["team"]] = teams.get(p["team"], 0) + 1
    assert len(lc["allPlayers"]) != 10, len(lc["allPlayers"])
    assert max(teams.values()) == 2, teams


def test_premise_served_twin_is_not_five_v_five():
    # The served-shape twin (S144-U-668) the served-row cases splice in:
    # the Live Client folds an Arena lobby into ORDER / CHAOS, so its team
    # split is not duos (ORDER 6 / CHAOS 12), but it is still not the 10
    # players split 5 / 5 the curve needs (S144-U-673).
    lc = json.loads(_LIVE.read_text(encoding="utf-8"))["liveclient"]
    teams: dict = {}
    for p in lc["allPlayers"]:
        teams[p["team"]] = teams.get(p["team"], 0) + 1
    assert len(lc["allPlayers"]) != 10, len(lc["allPlayers"])
    assert sorted(teams.values()) != [5, 5], teams


def test_served_arena_row_hides_the_curve_and_never_asks(mock_server,
                                                         pw_browser):
    got, asked, _markers = _render(pw_browser, mock_server, _served_live())
    curve = got["am-spike-curve"]
    assert curve["display"] == "none", got
    assert not curve["visible"], got
    assert curve["text"] == "", got
    assert asked == [], asked


def test_ui_mock_arena_hides_the_curve_and_keeps_the_markers(mock_server,
                                                             pw_browser):
    got, asked, markers = _render(pw_browser, mock_server, {},
                                  query="?ui_mock=1&mode=arena")
    assert got["am-spike-curve"]["display"] == "none", got
    assert asked == [], asked
    # The per-champion markers strip is not gated off in Arena: it asks its
    # route in ARENA mode (the mock server does not answer it, so the strip
    # itself stays empty here).
    assert any("mode=ARENA" in u for u in markers), markers


def test_sr_keeps_the_curve(mock_server, pw_browser):
    got, _asked, _markers = _render(pw_browser, mock_server, {},
                                    query="?ui_mock=1&mode=sr")
    curve = got["am-spike-curve"]
    assert curve["display"] != "none", got
    assert curve["visible"], got
