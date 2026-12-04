"""
tests/snapshot_panels/test_arena_spike_markers_kept_s144u666.py
S144-U-666 (session 144, lane uiux): the Active Match power-spike MARKERS
strip stays drawn in an Arena game, and what it draws is the route's answer.

THE QUESTION. S144-U-663 hid the ward-heat strip in Arena and S144-U-665
hid the spike CURVE there, each because the mode could not keep the
promise (no lanes; no 5 v 5 roster). The markers strip (#am-spike-markers,
web/js/panels/spike_markers.js) is the next widget in that pane, and its
thresholds come from SR: level 6 / 11 / 16 (R unlock, R ranks 2 and 3) and
1 / 2 / 3 finished items. Does an Arena game ever reach them?

MEASURED (session 144, read-only, the match store data/rewind_history.db,
154 Arena games with timeline frames, queues 1700 / 1710): an Arena
champion starts at level 3 and the per-minute mean level is 4.9 at minute
3, 6.9 at minute 5, 11.4 at minute 10 and 16.1 at minute 22 (games average
23 minutes, final level 9 to 18 and past it with augments). Over the 2048
final Arena inventories of patch 15 and later, 1932 hold at least one
finished item (a cost of 2000 g or more in web/data/items_costs.json, the
cut active_match.js _amCompletedItemCount uses) and 1259 hold three or
more. So every level and
item threshold is crossed inside a normal Arena game: the strip is
meaningful there, and the RULING is to keep it (no hide, unlike the ward
strip and the curve).

Pinned here, so a later "hide it in Arena like the curve" edit fails:
  - premise: the real route (dashboard/routes_spike_markers.py) answers
    mode=ARENA with the three level and three item thresholds;
  - under ?ui_mock=1&mode=arena (Jinx, level 9) and on the recorded Arena
    row (fixtures/arena_served.json, coach level 15) the page asks the
    route in ARENA mode at the coach's level, the strip is visible, and
    each cell's state is the one the real route's answer gives it.

Reverses if: Riot changes Arena levelling so that level 6 / 11 / 16 is
not reached in a normal game (re-measure the store), or the route stops
taking ARENA (the premise fails first).
"""
import copy
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from dashboard import routes_spike_markers
from tests.snapshot_panels.conftest import _WS_STUB

_HERE = Path(__file__).parent
_ROOT = _HERE.parent.parent
_SERVED = _HERE / "fixtures" / "arena_served.json"
_LIVE = _ROOT / "web" / "data" / "ui_mock" / "active_match_arena_live.json"


class _Req:
    def __init__(self, path):
        self.path = path


def _route_answer(path: str) -> dict:
    """The real /api/spike-markers answer for a request path."""
    status, body = routes_spike_markers._build(_Req(path), time.monotonic())
    assert status == 200, (status, body[:200])
    return json.loads(body.decode("utf-8"))


def _live_lc() -> dict:
    """The served-shape twin's liveclient (S144-U-668): Vayne at 18:27, the
    same game as the recorded coach row."""
    return json.loads(_LIVE.read_text(encoding="utf-8"))["liveclient"]


def _served_live() -> dict:
    """The recorded Arena row plus its own game's liveclient block (the
    served-shape twin, S144-U-668 / S144-U-673), as a live tick."""
    d = json.loads(_SERVED.read_text(encoding="utf-8"))
    out = copy.deepcopy(d)
    out["liveclient"] = json.loads(_LIVE.read_text(encoding="utf-8"))["liveclient"]
    return out


_READ = """() => {
  const w = document.getElementById('am-spike-markers');
  const cells = Array.from(w.querySelectorAll('.spm-cell')).map((c) => ({
    mark: (c.querySelector('.spm-mark') || {}).textContent || '',
    state: c.dataset.spmState || '',
  }));
  return { visible: w.checkVisibility(), hidden: w.hidden,
           display: getComputedStyle(w).display, cells: cells,
           next: ((w.querySelector('.spm-next') || {}).textContent || '').trim() };
}"""


def _render(pw_browser, mock_server, data, query):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    asked: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _spike(route, request):
        u = urlparse(request.url)
        body = _route_answer(u.path + "?" + u.query)
        asked.append({"q": parse_qs(u.query), "body": body})
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))

    # String-glob matcher written at the call site (RM-1506).
    page.route("**/api/spike-markers*", _spike)
    try:
        page.goto(mock_server.url + "/" + query + "#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0"
            " && document.querySelectorAll('#am-spike-markers .spm-cell')"
            ".length === 6",
            timeout=15_000)
        # The item costs land async and re-ask once (S144-U-609): settle.
        page.wait_for_timeout(1500)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, errors[:3]
    assert asked, "the strip never asked its route"
    return got, asked


def _states_from(body: dict) -> list:
    out = []
    for m in body["markers"]:
        st = "crossed" if m["crossed"] else ("next" if m["next"] else "future")
        out.append((str(m["threshold"]), st))
    return out


def _check(got, asked, level: int):
    last = asked[-1]
    assert last["q"]["mode"] == ["ARENA"], last["q"]
    assert last["q"]["level"] == [str(level)], last["q"]
    assert got["visible"] and not got["hidden"], got
    assert got["display"] != "none", got
    painted = [(c["mark"], c["state"]) for c in got["cells"]]
    assert painted == _states_from(last["body"]), (painted, last["body"])
    return painted


def test_premise_route_answers_arena_with_every_threshold():
    routes_spike_markers._reset_caches()
    body = _route_answer(
        "/api/spike-markers?champion=Jinx&level=9&mode=ARENA"
        "&items=3006,3087,3095,3031&item_count=3")
    assert body["ok"] is True, body
    got = [(m["kind"], m["threshold"]) for m in body["markers"]]
    assert got == [("level", 6), ("level", 11), ("level", 16),
                   ("item", 1), ("item", 2), ("item", 3)], got


def test_ui_mock_arena_draws_the_route_answer(mock_server, pw_browser):
    got, asked = _render(pw_browser, mock_server, {},
                         "?ui_mock=1&mode=arena")
    painted = _check(got, asked, 9)
    # Level 9: R unlock online, R rank 2 the next spike.
    assert painted[0] == ("6", "crossed"), painted
    assert painted[1] == ("11", "next"), painted
    assert got["next"].startswith("NEXT SPIKE: level 11"), got


def test_served_arena_row_draws_the_route_answer(mock_server, pw_browser):
    routes_spike_markers._reset_caches()
    got, asked = _render(pw_browser, mock_server, _served_live(), "")
    painted = _check(got, asked, 15)
    # The champion and items the strip asks about are the recorded row's
    # (Vayne at 18:27), not a spliced-in audit roster's (S144-U-673).
    q = asked[-1]["q"]
    assert q["champion"] == ["Vayne"], q
    sent = q["items"][0].split(",")
    assert "447106" in sent, q
    assert sent == _live_lc()["owned_item_ids"], q
    # Level 15 on the recorded row: two level spikes online.
    assert painted[0] == ("6", "crossed"), painted
    assert painted[1] == ("11", "crossed"), painted
    assert painted[2][0] == "16" and painted[2][1] != "crossed", painted


@pytest.mark.parametrize("level", [1, 18])
def test_control_route_level_moves_the_states(level):
    body = _route_answer(
        f"/api/spike-markers?champion=Jinx&level={level}&mode=ARENA")
    lv = [m["crossed"] for m in body["markers"] if m["kind"] == "level"]
    assert lv == ([False, False, False] if level == 1 else [True, True, True])
