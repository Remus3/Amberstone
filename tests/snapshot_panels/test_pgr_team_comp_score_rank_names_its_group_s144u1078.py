"""
tests/snapshot_panels/test_pgr_team_comp_score_rank_names_its_group_s144u1078.py
S144-U-1078 (s144 uiux): the Team Comp score tooltip says which group the rank
in the cell was counted in.

THE DEFECT. The "#2" in a Team Comp score cell is counted inside one list: your
team, or the list of everyone else. Its tooltip said "Lobby rank", so one game
held two players who were both "Lobby rank" #2. In Arena the badge also spoke of
"the winning side" for a team that came second or third.

THE FIX. The tooltip reads "Rank 2 of 5 on this team". In Arena the long list
reads "Rank 2 of 10 across the other teams", and the MVP / SVP badge gives its
team's finish. Both the review and its archive view say it
(web/js/lib/roster_score_tip.js).

Drive path and Arena shape: test_pgr_team_comp_arena_subteam.py's.
"""
import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_team_comp_arena_subteam import (
    _PLACE, ARENA, SR, _identity, _live_arena_shape, _names_by_duo, _open,
    _pre_subteam_shape,
)

_READ = """(p) => {
  const list = (id) => [...document.querySelectorAll('#' + id + ' > .lm-tc-row')]
    .map((li) => {
      const c = li.querySelector('.lm-tc-score');
      return {name: li.querySelector('.lm-tc-name').firstChild.textContent.trim(),
              badge: c.querySelector('.lm-tc-score-badge').textContent.trim(),
              score: c.querySelector('.lm-tc-score-value').textContent.trim(),
              tip: c.dataset.tt};
    });
  return {ally: list(p + '-tc-ally-list'), enemy: list(p + '-tc-enemy-list')};
}"""

_BLEND = "/100 - blend of KDA, damage, gold, CS, vision, tanked"


def _read(mock_server, pw_browser, view, mode, fixture, edit):
    body = json.dumps(edit(json.loads(fixture.read_text(encoding="utf-8"))))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        prefix = _open(page, mock_server.url, view, mode, fixture, body)
        out = page.evaluate(_READ, prefix)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    return out


def _check_ranks(rows, where):
    """Each "#n" cell's tooltip gives n, the size of its list and its group."""
    seen = [1]
    for row in rows:
        if row["badge"] in ("MVP", "SVP"):
            continue
        rank = int(row["badge"].lstrip("#"))
        score = re.search(r"score (\d+\.\d)/100", row["tip"]).group(1)
        assert row["tip"] == (f"Rank {rank} of {len(rows)} {where}, by overall "
                              f"score {score}{_BLEND}")
        assert abs(float(score) - int(row["score"])) <= 0.5, row
        seen.append(rank)
    assert sorted(seen) == list(range(1, len(rows) + 1)), rows


def _badge(rows):
    top, = [r for r in rows if r["badge"] in ("MVP", "SVP")]
    return top, top["tip"].split(" (overall score ")[0]


@pytest.mark.parametrize("view", ["live", "archive"])
def test_rift_rank_is_on_this_team(mock_server, pw_browser, view):
    out = _read(mock_server, pw_browser, view, "sr", SR, _identity)
    assert len(out["ally"]) == len(out["enemy"]) == 5
    _check_ranks(out["ally"], "on this team")
    _check_ranks(out["enemy"], "on this team")
    assert _badge(out["ally"])[1] == "MVP - best on the winning side"
    assert _badge(out["enemy"])[1] == "SVP - best on the losing side"


@pytest.mark.parametrize("view", ["live", "archive"])
def test_arena_rank_names_the_group_and_the_finish(mock_server, pw_browser, view):
    out = _read(mock_server, pw_browser, view, "arena", ARENA, _live_arena_shape)
    assert (len(out["ally"]), len(out["enemy"])) == (2, 10)
    _check_ranks(out["ally"], "on this team")
    _check_ranks(out["enemy"], "across the other teams")
    by_duo, me = _names_by_duo()
    for rows, best in (
            (out["ally"], "best on this team, which"),
            (out["enemy"], "best across the other teams, from the team that")):
        top, words = _badge(rows)
        duo, = [d for d, names in by_duo.items() if top["name"] in names]
        assert (duo == me) is (rows is out["ally"])
        kind = "MVP" if _PLACE[duo] <= 3 else "SVP"
        assert top["badge"] == kind
        assert words == f"{kind} - {best} came #{_PLACE[duo]} of 6"


@pytest.mark.parametrize("view", ["live", "archive"])
def test_arena_with_no_finish_sent_claims_none(mock_server, pw_browser, view):
    """The older payload sends the finish of the player's own team only."""
    out = _read(mock_server, pw_browser, view, "arena", ARENA, _pre_subteam_shape)
    _, me = _names_by_duo()
    assert _badge(out["ally"])[1] == (
        f"MVP - best on this team, which came #{_PLACE[me]} of 6")
    if view == "live":
        assert _badge(out["enemy"])[1] == "SVP - best across the other teams"
        return
    # S144-T-3117 (historical_pgr.js): the archive calls nobody MVP or SVP on
    # a team with no placement, so the other teams' best is plain "#1".
    enemy = out["enemy"]
    assert not [r for r in enemy if r["badge"] in ("MVP", "SVP")], enemy
    assert sorted(int(r["badge"].lstrip("#")) for r in enemy) == list(
        range(1, len(enemy) + 1)), enemy
    assert enemy and all(r["tip"].startswith(
        f"Rank {r['badge'].lstrip('#')} of {len(enemy)} across the other teams, ")
        for r in enemy), enemy
