"""
tests/snapshot_panels/test_lobby_member_lane_prefs_shape.py
S144-U-470 (s144 uiux cycle 469) - a Lobby party member's lane
preferences are read from the keys the LCU shaper really sends.

THE DEFECT. lcu/snapshot_shape.py `_slim_lobby_member` (the only producer
of lcu.lobby.members[]) sends each member's lanes as
`position_preferences = {"first_preference": ..., "second_preference":
...}` (pinned by tests/phase_b_champ_select/test_lcu_lobby_members.py).
web/js/main.js read a NON-SELF member's lanes as `prefs.first ||
prefs.primary` / `prefs.second || prefs.secondary` in three places: the
party row (`_renderPartyMembers`), the primary-lane conflict pre-pass
and the render signature (`_lvPartySig`). So on a real lobby every
teammate's Primary / Secondary cell painted "-" ("pref - none set") and
a teammate sharing the operator's primary never raised the CONFLICT
state on #lv-lane-primary. The self row was right (it reads
local_member.first_preference via _LV.prefPrimary), and so is
web/js/panels/lobby_duo_synergy.js.

The ui_mock fixture web/data/ui_mock/lobby.json hid it: its members
carried `{"first": ..., "second": ...}`, a shape no producer sends, so
the mock lobby showed icons the live lobby never could; two snapshot
tests drove the conflict through the same invented key.

THE FIX. main.js reads a member's lanes through one helper,
`_lvMemberLanes(m)`: `first_preference`, then `firstPreference`, then
the legacy `first` / `primary` (and the second-lane twins). The fixture
members carry the shaper's keys.

WHAT IS MEASURED:
  - every fixture member's position_preferences has exactly the keys
    `_slim_lobby_member` emits for a synthetic raw LCU member;
  - under /?ui_mock=1#lobby every teammate row paints the fixture's two
    lanes as icons (alt = "<Slot> lane: <LANE_NAMES word>", S144-U-827),
    the self row unchanged;
  - on the polled path (ui_mock off, /api/state served) with members
    built by `_slim_lobby_member` itself from raw LCU members, teammate
    lanes paint as icons, and a teammate whose primary equals the
    operator's raises .is-conflict on #lv-lane-primary and on both
    conflicting rows' primary icons.
"""
import json
from pathlib import Path

from lcu.snapshot_shape import _slim_lobby_member
from tests.snapshot_panels.test_lobby_render_stability import _open_lobby_stability

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "lobby.json"

# web/js/main.js LANE_NAMES (the word in a lane icon's alt, S144-U-827:
# "Primary lane: Jungle"; it was the uppercase LANE_LABELS before).
_LANE_LABELS = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Middle",
                "BOTTOM": "Bottom", "UTILITY": "Support", "FILL": "Fill"}

_SELF_SID = 1001


def _no_request(*_a, **_k):
    return None, None


def _raw(sid, name, tag, first, second, leader=False):
    """A synthetic raw /lol-lobby/v2/lobby member (no real ids)."""
    return {"summonerId": sid, "gameName": name, "tagLine": tag,
            "summonerLevel": 100 + sid % 100, "isLeader": leader,
            "firstPositionPreference": first,
            "secondPositionPreference": second, "puuid": ""}


def _shaped(raw):
    return _slim_lobby_member(_no_request, raw,
                              local_summoner_id=_SELF_SID, enrich=False)


# Cells of every rendered (non-placeholder) party row, in member order.
_ROWS_JS = r"""
() => Array.from(document.querySelectorAll(
    '#lv-members-list li.lobby-member-row:not(.is-placeholder)'))
  .map((li) => ({
    self: li.classList.contains('is-self'),
    name: (li.querySelector('.lobby-member-name') || {}).textContent || '',
    cells: Array.from(li.querySelectorAll('.lv-party-section-prefs > *'))
      .map((c) => ({tag: c.tagName.toLowerCase(),
                    alt: c.getAttribute('alt'),
                    text: c.textContent,
                    conflict: c.className.indexOf('is-conflict') !== -1})),
  }))
"""


def test_fixture_member_prefs_carry_the_shaper_keys():
    want = set(_shaped(_raw(7, "A", "B", "TOP", "MIDDLE"))
               ["position_preferences"])
    assert want == {"first_preference", "second_preference"}, want
    doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    members = doc["lobby"]["members"]
    assert len(members) >= 2, members
    for m in members:
        assert set(m["position_preferences"]) == want, m
    lm = doc["lobby"]["local_member"]["position_preferences"]
    assert set(lm) == want, lm


def test_mock_lobby_paints_teammate_lanes(mock_server, pw_browser):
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
    mates = [(m, r) for m, r in zip(members, rows) if not m.get("is_self")]
    assert mates, rows
    for m, r in mates:
        prefs = m["position_preferences"]
        want = ["Primary lane: " + _LANE_LABELS[prefs["first_preference"]],
                "Secondary lane: " + _LANE_LABELS[prefs["second_preference"]]]
        got = [c["alt"] if c["tag"] == "img" else c["text"]
               for c in r["cells"]]
        assert got == want, (m["riot_id"], r)


def test_polled_lobby_paints_teammate_lanes_and_conflict(mock_server,
                                                         pw_browser):
    raws = [
        _raw(_SELF_SID, "SelfMid", "T1", "MIDDLE", "BOTTOM", leader=True),
        _raw(2002, "MateJg", "T2", "JUNGLE", "TOP"),
        _raw(3003, "MateMid", "T3", "MIDDLE", "UTILITY"),
    ]
    members = [_shaped(r) for r in raws]
    local = next(m for m in members if m["is_self"])
    lcu = {"phase": "Lobby", "lobby": {
        "queue_id": 420, "queue_name": "Ranked Solo/Duo",
        "party_type": "open", "can_search": True, "is_leader": True,
        "search_state": "Idle", "members": members, "local_member": local,
        "party_size": len(members), "max_party_size": 5}}
    ctx, page, errors, _hits = _open_lobby_stability(
        pw_browser, mock_server, poll=True, ui_mock=False, lcu=lcu)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#lv-members-list "
            "img.lv-party-pref-icon').length >= 6", timeout=15_000)
        rows = page.evaluate(_ROWS_JS)
        conflict = page.evaluate(
            "document.getElementById('lv-lane-primary')"
            ".classList.contains('is-conflict')")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    by_name = {r["name"]: r for r in rows}
    jg = by_name["MateJg"]["cells"]
    assert [c["alt"] for c in jg] == ["Primary lane: Jungle",
                                      "Secondary lane: Top"], jg
    assert not any(c["conflict"] for c in jg), jg
    mid = by_name["MateMid"]["cells"]
    assert [c["alt"] for c in mid] == [
        "Primary lane: Middle, same as your primary lane",
        "Secondary lane: Support"], mid
    assert mid[0]["conflict"] and not mid[1]["conflict"], mid
    me = by_name["SelfMid"]["cells"]
    assert [c["alt"] for c in me] == [
        "Primary lane: Middle, conflicts with a party member",
        "Secondary lane: Bottom"], me
    assert me[0]["conflict"], me
    assert conflict is True
