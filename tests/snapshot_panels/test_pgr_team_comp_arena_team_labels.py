"""
tests/snapshot_panels/test_pgr_team_comp_arena_team_labels.py.

The Post Game Review Team Comp tab heads every other Arena team in the
enemy list with its own label (session 144, lane uiux, S144-U-532, closes
S144-U-520).

Since S144-U-518 the enemy list of an Arena game (web/js/panels/last_match.js
_setTeamComp, archive twin web/js/panels/historical_pgr.js) holds the five
(or seven) other teams team by team in placement order, under one neutral
"5 TEAMS" head. Nothing in the list said where one duo ended and the next
began, or where each finished: ten rows of equal weight, so "who beat us"
needed the placement read off a row that does not show it.

Rule pinned here, for both views:
- in Arena each other team's rows are preceded by one label row
  (li.lm-tc-team-label) reading "#<p> OF <n>", marked win in the top half
  of the lobby and loss below it (the ally head's own vocabulary and rule);
- a team with no placement sent (the pre-S144-U-515 payload) reads
  "TEAM <k>", k its position in the list, neutral;
- the ally list carries no label (its head already states the finish);
- the labels are not rows: the per-side rank, the MVP / SVP badge and the
  row count are unchanged;
- Summoner's Rift (and every non-Arena mode) draws no label.
5-phase audit pins: no label overflows, each computes >= 16 px.

Drive path and in-flight rewrites: test_pgr_team_comp_arena_subteam.py's
(the live view by /?ui_mock=1&mode=<m>#last-match, Build tab; the archive
view by History, first session, first match). Synthetic names only (RM-906).
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_team_comp_arena_subteam import (
    _PLACE, ARENA, SR, _identity, _live_arena_shape, _names_by_duo, _open,
    _pre_subteam_shape,
)

_VIEWPORTS = [(1920, 1080), (1920, 920)]

_READ = """(p) => {
  const list = (id) => Array.from(document.getElementById(id).children)
    .map((li) => li.classList.contains('lm-tc-team-label')
      ? {kind: 'label', text: li.textContent.trim(),
         result: li.dataset.result || '',
         font: parseFloat(getComputedStyle(li).fontSize),
         over: li.scrollWidth > li.clientWidth + 1,
         visible: li.checkVisibility()}
      : {kind: li.classList.contains('lm-tc-row') ? 'row' : li.className,
         name: li.querySelector('.lm-tc-name')
           ? li.querySelector('.lm-tc-name').firstChild.textContent.trim()
           : ''});
  const badges = (id) => Array.from(
    document.querySelectorAll('#' + id + ' > .lm-tc-row .lm-tc-score')
  ).map((c) => c.dataset.kind === 'rank'
    ? c.querySelector('.lm-tc-score-badge').textContent.trim()
    : c.dataset.kind);
  return {
    ally: list(p + '-tc-ally-list'), enemy: list(p + '-tc-enemy-list'),
    enemyHead: document.getElementById(p + '-tc-enemy-result')
      .textContent.trim(),
    enemyBadges: badges(p + '-tc-enemy-list'),
  };
}"""


def _read(mock_server, pw_browser, view, mode, fixture, edit,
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


def _groups(items):
    """Split the enemy list into [(label, [names])], asserting it opens on
    a label and holds nothing but labels and rows."""
    assert items and items[0]["kind"] == "label", items[:2]
    out = []
    for it in items:
        if it["kind"] == "label":
            out.append((it, []))
        else:
            assert it["kind"] == "row", it
            out[-1][1].append(it["name"])
    return out


def _expected_teams():
    by_duo, me = _names_by_duo()
    order = sorted((d for d in by_duo if d != me), key=_PLACE.get)
    return by_duo, me, order


def test_premise_six_duos_placed_once_each():
    by_duo, me, order = _expected_teams()
    assert me == 3 and len(by_duo) == 6
    assert sorted(_PLACE.values()) == [1, 2, 3, 4, 5, 6]
    assert [_PLACE[d] for d in order] == [1, 3, 4, 5, 6]


@pytest.mark.parametrize("view", ["live", "archive"])
@pytest.mark.parametrize("viewport", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_live_arena_shape_heads_each_team_with_its_placement(
        mock_server, pw_browser, view, viewport):
    out = _read(mock_server, pw_browser, view, "arena", ARENA,
                _live_arena_shape, viewport)
    by_duo, me, order = _expected_teams()
    groups = _groups(out["enemy"])
    assert [g[0]["text"] for g in groups] == [
        f"#{_PLACE[d]} OF 6" for d in order]
    assert [g[0]["result"] for g in groups] == [
        "win" if _PLACE[d] <= 3 else "loss" for d in order]
    # Each label heads exactly its own team's rows.
    assert [sorted(g[1]) for g in groups] == [
        sorted(by_duo[d]) for d in order]
    # One label per team the enemy head counts.
    assert out["enemyHead"] == f"{len(groups)} TEAMS"
    # The ally list is the duo's rows only, no label.
    assert [a["kind"] for a in out["ally"]] == ["row", "row"]
    # The labels are not rows: one MVP / SVP, then #2..#10 contiguous.
    assert len(out["enemyBadges"]) == 10
    assert sum(b in ("mvp", "svp") for b in out["enemyBadges"]) == 1
    ranks = sorted(int(b[1:]) for b in out["enemyBadges"]
                   if b.startswith("#"))
    assert ranks == list(range(2, 11)), out["enemyBadges"]
    # 5-phase audit STRUCTURE / TYPOGRAPHY.
    for g in groups:
        assert g[0]["visible"] and not g[0]["over"], g[0]
        assert g[0]["font"] >= 16, g[0]


@pytest.mark.parametrize("view", ["live", "archive"])
def test_plain_arena_mock_heads_each_team(mock_server, pw_browser, view):
    out = _read(mock_server, pw_browser, view, "arena", ARENA, _identity)
    by_duo, me, order = _expected_teams()
    groups = _groups(out["enemy"])
    assert [(g[0]["text"], g[0]["result"]) for g in groups] == [
        ("#1 OF 6", "win"), ("#3 OF 6", "win"), ("#4 OF 6", "loss"),
        ("#5 OF 6", "loss"), ("#6 OF 6", "loss")]
    assert [sorted(g[1]) for g in groups] == [
        sorted(by_duo[d]) for d in order]


@pytest.mark.parametrize("view", ["live", "archive"])
def test_unplaced_teams_read_a_neutral_team_number(mock_server, pw_browser,
                                                    view):
    out = _read(mock_server, pw_browser, view, "arena", ARENA,
                _pre_subteam_shape)
    by_duo, me, _ = _expected_teams()
    groups = _groups(out["enemy"])
    assert [(g[0]["text"], g[0]["result"]) for g in groups] == [
        (f"TEAM {k}", "") for k in range(1, 6)]
    # No placement on the rows: roster order, each label over its duo.
    assert [sorted(g[1]) for g in groups] == [
        sorted(by_duo[d]) for d in sorted(by_duo) if d != me]


@pytest.mark.parametrize("view", ["live", "archive"])
def test_sr_draws_no_team_label(mock_server, pw_browser, view):
    out = _read(mock_server, pw_browser, view, "sr", SR, _identity)
    assert {i["kind"] for i in out["ally"]} == {"row"}
    assert {i["kind"] for i in out["enemy"]} == {"row"}
    assert len(out["ally"]) == 5 and len(out["enemy"]) == 5
