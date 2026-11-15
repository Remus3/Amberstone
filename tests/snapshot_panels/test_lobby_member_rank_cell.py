"""
tests/snapshot_panels/test_lobby_member_rank_cell.py
S144-U-471 (s144 uiux cycle 470) - the Lobby party row's rank cell says
only what the payload says, and the Lobby ui_mock members carry exactly
the keys the LCU shaper sends.

THE DEFECT. lcu/snapshot_shape.py `_slim_lobby_member` is the only
producer of lcu.lobby.members[]. It sends no `rank` (and no
`top_role_champs` / `preferred_role`), and `summoner_level` 0 when the
level is unknown. web/js/main.js `_renderPartyMembers` section 2 fell
back to "LVL <n> : Unranked" whenever a member had no rank tier, so on a
real lobby EVERY teammate (a Diamond player included) read "Unranked",
and a member with no level read "LVL 0 : Unranked". The tier text was
also written into the row unescaped.

The ui_mock fixture web/data/ui_mock/lobby.json hid it: its members
carried DIAMOND / PLATINUM / GOLD rank objects no producer sends, a
`top_champs` key nothing reads, and a partial local_member.

THE FIX. One helper, `_lvMemberRankCell(m)`:
  - a non-empty tier (not NONE / UNRANKED) paints the rank pip
    ("<TIER> <div> <lp> LP"), escaped;
  - a rank object with no tier reads "LVL <n> : Unranked";
  - no rank object reads "LVL <n>" and makes no rank claim;
  - <n> is a positive whole level, else the cell reads "-".
The fixture's lobby block is what the shaper emits for three synthetic
raw members (synthetic ids, empty puuid).

WHAT IS MEASURED:
  - every fixture member has exactly the keys `_slim_lobby_member`
    emits, and local_member is the is_self member;
  - under /?ui_mock=1#lobby every party row's rank cell reads
    "LVL <summoner_level>", with no "Unranked" and no rank pip;
  - on the polled path the four branches above, plus an escaped tier.
"""
import json
from pathlib import Path

from lcu.snapshot_shape import _slim_lobby_member
from tests.snapshot_panels.test_lobby_render_stability import _open_lobby_stability

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "lobby.json"

_SELF_SID = 1001


def _no_request(*_a, **_k):
    return None, None


def _raw(sid, name, tag, level, leader=False):
    """A synthetic raw /lol-lobby/v2/lobby member (no real ids)."""
    return {"summonerId": sid, "gameName": name, "tagLine": tag,
            "summonerLevel": level, "isLeader": leader,
            "firstPositionPreference": "TOP",
            "secondPositionPreference": "JUNGLE", "puuid": ""}


def _shaped(raw):
    return _slim_lobby_member(_no_request, raw,
                              local_summoner_id=_SELF_SID, enrich=False)


# Rank cell of every rendered (non-placeholder) party row, in member order.
_ROWS_JS = r"""
() => Array.from(document.querySelectorAll(
    '#lv-members-list li.lobby-member-row:not(.is-placeholder)'))
  .map((li) => {
    const cell = li.querySelector('.lv-party-section-rank');
    return {
      name: (li.querySelector('.lobby-member-name') || {}).textContent || '',
      text: cell ? cell.textContent : null,
      pip: !!(cell && cell.querySelector('.lobby-member-pip-rank')),
      empty: !!(cell && cell.querySelector('.lv-party-empty')),
      kids: cell ? cell.querySelectorAll('*').length : -1,
    };
  })
"""


def test_fixture_members_carry_exactly_the_shaper_keys():
    want = set(_shaped(_raw(7, "A", "B", 30)))
    doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    lobby = doc["lobby"]
    members = lobby["members"]
    assert len(members) >= 2, members
    for m in members:
        assert set(m) == want, sorted(set(m) ^ want)
        assert "rank" not in m and "top_champs" not in m, m
    selves = [m for m in members if m["is_self"]]
    assert len(selves) == 1, members
    assert lobby["local_member"] == selves[0]
    assert lobby["party_size"] == len(members)


def test_mock_lobby_rank_cells_claim_no_rank(mock_server, pw_browser):
    doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    members = doc["lobby"]["members"]
    ctx, page, errors, _hits = _open_lobby_stability(pw_browser, mock_server)
    try:
        page.wait_for_function(
            "(n) => document.querySelectorAll('#lv-members-list "
            "li.lobby-member-row:not(.is-placeholder)').length === n",
            arg=len(members), timeout=10_000)
        rows = page.evaluate(_ROWS_JS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(rows) == len(members), rows
    for m, r in zip(members, rows):
        assert r["text"] == f"LVL {m['summoner_level']}", (m["riot_id"], r)
        assert r["empty"] and not r["pip"], r


def test_polled_rank_cell_branches(mock_server, pw_browser):
    me = _shaped(_raw(_SELF_SID, "SelfMid", "T1", 372, leader=True))
    plain = _shaped(_raw(2002, "NoRank", "T2", 218))
    ranked = dict(_shaped(_raw(3003, "Ranked", "T3", 412)),
                  rank={"tier": "diamond", "division": "II", "lp": 67})
    untiered = dict(_shaped(_raw(4004, "NoTier", "T4", 90)),
                    rank={"tier": ""})
    nolevel = _shaped(_raw(5005, "NoLevel", "T5", 0))
    members = [me, plain, ranked, untiered, nolevel]
    assert "rank" not in plain and nolevel["summoner_level"] == 0
    lcu = {"phase": "Lobby", "lobby": {
        "queue_id": 420, "queue_name": "Ranked Solo/Duo",
        "party_type": "open", "can_search": True, "is_leader": True,
        "search_state": "Idle", "members": members, "local_member": me,
        "party_size": len(members), "max_party_size": 5}}
    ctx, page, errors, _hits = _open_lobby_stability(
        pw_browser, mock_server, poll=True, ui_mock=False, lcu=lcu)
    try:
        page.wait_for_function(
            "document.querySelector('#lv-members-list') && document"
            ".querySelector('#lv-members-list').textContent"
            ".indexOf('NoLevel') >= 0", timeout=15_000)
        rows = {r["name"]: r for r in page.evaluate(_ROWS_JS)}
        # An escaped tier: a tag-shaped tier paints as text, never markup.
        ranked["rank"] = {"tier": "<i>x", "division": "I"}
        page.wait_for_function(
            "document.querySelector('#lv-members-list').textContent"
            ".indexOf('<I>X I') >= 0", timeout=15_000)
        junk = {r["name"]: r for r in page.evaluate(_ROWS_JS)}["Ranked"]
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert rows["SelfMid"]["text"] == "LVL 372", rows["SelfMid"]
    assert rows["NoRank"]["text"] == "LVL 218", rows["NoRank"]
    assert not rows["NoRank"]["pip"], rows["NoRank"]
    assert rows["Ranked"]["text"] == "DIAMOND II 67 LP", rows["Ranked"]
    assert rows["Ranked"]["pip"], rows["Ranked"]
    assert rows["NoTier"]["text"] == "LVL 90 : Unranked", rows["NoTier"]
    assert rows["NoLevel"]["text"] == "-", rows["NoLevel"]
    assert junk["text"] == "<I>X I" and junk["pip"], junk
    # cell > pip only: the tier added no element of its own.
    assert junk["kids"] == 1, junk
