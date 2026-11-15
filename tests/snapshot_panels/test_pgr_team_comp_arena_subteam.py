"""
tests/snapshot_panels/test_pgr_team_comp_arena_subteam.py

The Post Game Review Team Comp tab groups an Arena roster by its real team
(session 144, lane uiux, S144-U-518, closes S144-U-516).

web/js/panels/last_match.js _setTeamComp (the live view) and its archive
twin web/js/panels/historical_pgr.js _setTeamComp split the roster on
team_id. Measured read-only: in every one of the 161 map-30 games in
data/rewind_history.db, and in the one recorded Arena LCU detail in
data/match_history.db, team_id is only a 100 / 200 half of the lobby (the
recorded detail: half 100 holds every subteam placed 1..3, half 200 every
subteam placed 4..6, its team rows are teamId 100 "Win" / teamId 0 "Fail",
and its participants interleave the subteams). The real team is
stats.playerSubteamId, which the enricher now sends as subteam_id
(S144-U-515). So a live Arena game listed 8 or 9 "allies" (the operator's
whole half), ranked MVP / SVP over that half, and headed the side with a
VICTORY / DEFEAT that was the half's, or "-" when the operator's half was
the teamId the team rows do not carry.

Placement rule, measured over the 2414 map-30 participant rows: a team
placed in the top half of its lobby wins (placements 1-2 always; 3-4 in
8-duo lobbies, 3 in 6-trio lobbies), every other row loses.

Rule pinned here, for both views:
- in Arena the ally list is the rows sharing the operator's subteam_id
  (team_id when no subteam is sent, as on the ui_mock);
- the other teams are listed team by team, in placement order (first
  appearance when no placement is sent), so a duo or trio sits together
  even when the roster interleaves them;
- the ally head reads the placement, "#<p> OF <n>", marked win in the top
  half and loss below it; the enemy head reads how many teams it lists
  ("5 TEAMS"), neutral, since one VICTORY / DEFEAT cannot speak for five
  teams; the ally MVP / SVP badge follows the placement;
- Summoner's Rift keeps its team_id split, its roster order and its
  VICTORY / DEFEAT heads.

Drive path: the SR / Arena ui_mock fixtures, rewritten in flight where a
case needs the recorded live shape; the live view by
/?ui_mock=1&mode=<m>#last-match, the archive view by the
test_pgr_roster_reflow._open_archive recipe (History, first session, first
match) with /api/last-match answered by the edited fixture. Synthetic names
and ids only (RM-906).
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
SR = MOCK / "last_match_sr.json"
ARENA = MOCK / "last_match_arena.json"

# Synthetic placements for the mock's six duos (team_id 100..600); the
# operator's duo (300) keeps the fixture's own placement 2.
_PLACE = {100: 4, 200: 1, 300: 2, 400: 3, 500: 6, 600: 5}

_READ = """(p) => {
  const names = (id) => Array.from(
    document.querySelectorAll('#' + id + ' > .lm-tc-row')
  ).map((li) => li.querySelector('.lm-tc-name').firstChild.textContent.trim());
  const head = (id) => {
    const el = document.getElementById(id);
    return [el.textContent.trim(), el.dataset.result || ''];
  };
  const badges = (id) => Array.from(
    document.querySelectorAll('#' + id + ' > .lm-tc-row .lm-tc-score')
  ).filter((c) => c.dataset.kind !== 'rank').map((c) => c.dataset.kind);
  const rows = Array.from(document.querySelectorAll(
    '#' + p + '-tc-table .lm-tc-row'));
  const heads = Array.from(document.querySelectorAll(
    '#' + p + '-tc-table .lm-tc-group-result'));
  const over = rows.concat(heads).filter((e) => e.scrollWidth > e.clientWidth + 1)
    .map((e) => e.className);
  const fonts = heads.map((e) => parseFloat(getComputedStyle(e).fontSize));
  return {
    ally: names(p + '-tc-ally-list'), enemy: names(p + '-tc-enemy-list'),
    allyHead: head(p + '-tc-ally-result'),
    enemyHead: head(p + '-tc-enemy-result'),
    allyBadges: badges(p + '-tc-ally-list'),
    enemyBadges: badges(p + '-tc-enemy-list'),
    over: over, fonts: fonts,
  };
}"""

_VIEWPORTS = [(1920, 1080), (1920, 920)]


def _identity(payload):
    return payload


def _live_arena_shape(payload):
    """Rewrite the Arena mock into the recorded live shape: team_id becomes
    the win / loss half (placements 1..3 -> 100, 4..6 -> 200), the duo id
    moves to subteam_id with its placement, the roster interleaves the duos
    (first players, then second players) and the top-level placement the
    enricher never sends is dropped."""
    e = payload["match"]["enriched"]
    for r in e["roster"]:
        duo = r["team_id"]
        r["subteam_id"] = duo // 100
        r["subteam_placement"] = _PLACE[duo]
        r["team_id"] = 100 if _PLACE[duo] <= 3 else 200
    e["roster"] = e["roster"][0::2] + e["roster"][1::2]
    e["team_id"] = 100
    e.pop("subteam_placement", None)
    e["teams"] = [dict(e["teams"][0], team_id=100, win=True),
                  dict(e["teams"][1], team_id=0, win=False)]
    return payload


def _names_by_duo():
    e = json.loads(ARENA.read_text(encoding="utf-8"))["match"]["enriched"]
    out = {}
    for r in e["roster"]:
        out.setdefault(r["team_id"], []).append(r["game_name"])
    return out, e["team_id"]


def _open(page, url, view, mode, fixture, body):
    if view == "live":
        page.route("**/data/ui_mock/" + fixture.name + "*",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body=body))
        page.goto(url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        prefix = "lm"
    else:
        page.route("**/api/last-match*", lambda route: route.fulfill(
            status=200, content_type="application/json", body=body))
        page.goto(url + "/?ui_mock=1&mode=sr#history",
                  wait_until="domcontentloaded", timeout=15_000)
        page.locator(
            "#history-session-list .history-session-row").first.click()
        page.locator("#history-match-list .history-match-row").first.click()
        prefix = "hpgr"
    page.wait_for_function(
        f"document.querySelectorAll('#{prefix}-tc-table .lm-tc-row')"
        ".length >= 4", timeout=10_000)
    if view == "live":
        page.click(".lm-tab[data-tab='build']")
    return prefix


def _team_comp(mock_server, pw_browser, view, mode, fixture, edit,
               viewport=_VIEWPORTS[0]):
    body = json.dumps(edit(json.loads(fixture.read_text(encoding="utf-8"))))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": viewport[0], "height": viewport[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        prefix = _open(page, mock_server.url, view, mode, fixture, body)
        out = page.evaluate(_READ, prefix)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def test_fixture_premises():
    by_duo, me = _names_by_duo()
    assert me == 300 and sorted(by_duo) == sorted(_PLACE)
    assert all(len(v) == 2 for v in by_duo.values())
    e = json.loads(ARENA.read_text(encoding="utf-8"))["match"]["enriched"]
    assert e["queue_id"] == 1750 and e["subteam_placement"] == _PLACE[me]
    assert all(r.get("subteam_id") is None for r in e["roster"])
    # The live-shape rewrite really interleaves the duos and halves the lobby.
    live = _live_arena_shape(json.loads(ARENA.read_text(encoding="utf-8")))
    roster = live["match"]["enriched"]["roster"]
    subs = [r["subteam_id"] for r in roster]
    assert subs[0] != subs[1]
    assert sum(r["team_id"] == 100 for r in roster) == 6


@pytest.mark.parametrize("view", ["live", "archive"])
@pytest.mark.parametrize("viewport", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_live_arena_shape_lists_the_duo_and_the_teams_in_placement_order(
        mock_server, pw_browser, view, viewport):
    out = _team_comp(mock_server, pw_browser, view, "arena", ARENA,
                     _live_arena_shape, viewport)
    by_duo, me = _names_by_duo()
    assert sorted(out["ally"]) == sorted(by_duo[me]), out["ally"]
    order = sorted((d for d in by_duo if d != me), key=_PLACE.get)
    assert out["enemy"] == [n for d in order for n in by_duo[d]], out["enemy"]
    assert out["allyHead"] == ["#2 OF 6", "win"]
    assert out["enemyHead"] == ["5 TEAMS", ""]
    assert out["allyBadges"] == ["mvp"]
    # The best of the five other teams sits on a top-half (MVP) or a
    # bottom-half (SVP) team; one badge either way.
    assert len(out["enemyBadges"]) == 1
    # 5-phase audit STRUCTURE / TYPOGRAPHY: no row or head overflows and the
    # heads keep the 16 px floor.
    assert out["over"] == [], out["over"]
    assert out["fonts"] and min(out["fonts"]) >= 16, out["fonts"]


@pytest.mark.parametrize("view", ["live", "archive"])
def test_arena_mock_heads_read_the_placement(mock_server, pw_browser, view):
    out = _team_comp(mock_server, pw_browser, view, "arena", ARENA,
                     _identity)
    by_duo, me = _names_by_duo()
    assert sorted(out["ally"]) == sorted(by_duo[me])
    # No placement on the rows: the other duos keep their roster order.
    assert out["enemy"] == [n for d in sorted(by_duo) if d != me
                            for n in by_duo[d]]
    assert out["allyHead"] == ["#2 OF 6", "win"]
    assert out["enemyHead"] == ["5 TEAMS", ""]
    assert out["allyBadges"] == ["mvp"]


def test_bottom_half_placement_reads_loss(mock_server, pw_browser):
    def edit(payload):
        _live_arena_shape(payload)
        for r in payload["match"]["enriched"]["roster"]:
            if r["subteam_id"] == 3:
                r["subteam_placement"] = 5
            elif r["subteam_id"] == 6:
                r["subteam_placement"] = 2
        return payload
    out = _team_comp(mock_server, pw_browser, "live", "arena", ARENA, edit)
    assert out["allyHead"] == ["#5 OF 6", "loss"]
    assert out["allyBadges"] == ["svp"]


@pytest.mark.parametrize("view", ["live", "archive"])
def test_sr_keeps_the_team_id_split(mock_server, pw_browser, view):
    e = json.loads(SR.read_text(encoding="utf-8"))["match"]["enriched"]
    me = e["team_id"]
    won = {t["team_id"]: t["win"] for t in e["teams"]}
    other = next(t for t in won if t != me)
    word = {True: ["VICTORY", "win"], False: ["DEFEAT", "loss"]}
    out = _team_comp(mock_server, pw_browser, view, "sr", SR, _identity)
    assert out["ally"] == [r["game_name"] for r in e["roster"]
                           if r["team_id"] == me]
    assert out["enemy"] == [r["game_name"] for r in e["roster"]
                            if r["team_id"] != me]
    assert out["allyHead"] == word[won[me]]
    assert out["enemyHead"] == word[won[other]]
