"""
tests/snapshot_panels/test_lobby_party_conflict_by_slot_s144u831.py
S144-U-831 (s144 uiux cycle 777) - a Lobby party row's primary-lane
conflict belongs to THAT row, never to another member who shares its
name key.

THE DEFECT. web/js/main.js `_renderPartyMembers` keyed its primary-lane
conflict map by a member's name key, `riot_id || summoner_name ||
"idx-" + n`, then looked each row up by the same name key. Two party
members can share that key: lcu/snapshot_shape.py `_slim_lobby_member`
sets riot_id = summoner_name when the tag line is missing, and
summoner_name falls back to the game name, so two teammates both called
"Twin" with no tag line both key "Twin". When one Twin clashes with a
third teammate, the OTHER Twin (on a different lane) was painted and
named as conflicting too: "Primary lane: Top, conflicts with another
party member" on a Top player nobody else wanted.

(The cycle 773 filing suspected the fallback keys "idx-" + slot and
"idx-" + probe.length disagree. They do not: probe.length is the member
index when the key is built, and so is slot. case 1 pins that id-less
members still get their conflict.)

THE FIX. The conflict map is keyed by the member's position in
lobby.members (the pre-pass index), and each row looks itself up by its
slot, which is the same position. A name never decides whose conflict
it is.

WHAT IS MEASURED (headless Chromium, the polled lobby path, members
built by `_slim_lobby_member` from synthetic raw members, no real ids):
  1. two id-less teammates (no game name, tag or summoner name) on one
     primary are both named as conflicting;
  2. two "Twin" teammates with no tag line: the one on Jungle clashing
     with another Jungle teammate is named as conflicting, the one on Top
     is not, and its icon carries no conflict class;
  3. the same twins where the Top twin is on the operator's own primary:
     only that twin reads ", same as your primary lane".
"""
from lcu.snapshot_shape import _slim_lobby_member
from tests.snapshot_panels.test_lobby_render_stability import _open_lobby_stability

_SELF_SID = 1001

_ROWS_JS = r"""
() => Array.from(document.querySelectorAll(
    '#lv-members-list li.lobby-member-row:not(.is-placeholder)'))
  .map((li) => {
    const p = li.querySelector('.lv-party-section-prefs > *');
    return {
      self: li.classList.contains('is-self'),
      name: (li.querySelector('.lobby-member-name') || {}).textContent || '',
      primary: p ? (p.tagName === 'IMG' ? p.getAttribute('alt')
                                        : p.getAttribute('aria-label')) : null,
      title: p ? p.getAttribute('title') : null,
      cls: p ? p.className : '',
    };
  })
"""


def _no_request(*_a, **_k):
    return None, None


def _raw(sid, name, tag, first, second, leader=False):
    """A synthetic raw /lol-lobby/v2/lobby member (no real ids)."""
    return {"summonerId": sid, "gameName": name, "tagLine": tag,
            "summonerLevel": 100 + sid % 100, "isLeader": leader,
            "firstPositionPreference": first,
            "secondPositionPreference": second, "puuid": ""}


def _rows(pw_browser, mock_server, raws):
    members = [_slim_lobby_member(_no_request, r, local_summoner_id=_SELF_SID,
                                  enrich=False) for r in raws]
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
            "(n) => document.querySelectorAll('#lv-members-list "
            "li.lobby-member-row:not(.is-placeholder)').length === n",
            arg=len(raws), timeout=15_000)
        rows = page.evaluate(_ROWS_JS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(rows) == len(raws), rows
    for r in rows:
        assert r["primary"] == r["title"], r
    return rows


def _members_share_a_key(raws):
    """The precondition: the two twins really do share the old name key."""
    ms = [_slim_lobby_member(_no_request, r, local_summoner_id=_SELF_SID,
                             enrich=False) for r in raws]
    keys = [m["riot_id"] or m["summoner_name"] for m in ms]
    return keys


def test_id_less_teammates_still_get_their_conflict(mock_server, pw_browser):
    rows = _rows(pw_browser, mock_server, [
        _raw(_SELF_SID, "SelfTop", "T1", "TOP", "MIDDLE", leader=True),
        _raw(2002, "", "", "JUNGLE", "BOTTOM"),
        _raw(3003, "", "", "JUNGLE", "UTILITY"),
    ])
    assert rows[0]["self"] and rows[0]["primary"] == "Primary lane: Top", rows
    for r in rows[1:]:
        assert r["primary"] == (
            "Primary lane: Jungle, conflicts with another party member"), r
        assert "is-conflict-other" in r["cls"], r


def test_a_twin_on_another_lane_is_not_named_conflicting(
        mock_server, pw_browser):
    raws = [
        _raw(_SELF_SID, "SelfMid", "T1", "MIDDLE", "BOTTOM", leader=True),
        _raw(2002, "Twin", "", "JUNGLE", "TOP"),
        _raw(3003, "Twin", "", "TOP", "JUNGLE"),
        _raw(4004, "MateJg", "T4", "JUNGLE", "UTILITY"),
    ]
    keys = _members_share_a_key(raws)
    assert keys[1] == keys[2] == "Twin", keys
    rows = _rows(pw_browser, mock_server, raws)
    assert rows[0]["primary"] == "Primary lane: Middle", rows[0]
    assert rows[1]["primary"] == (
        "Primary lane: Jungle, conflicts with another party member"), rows[1]
    assert rows[2]["primary"] == "Primary lane: Top", rows[2]
    assert "is-conflict" not in rows[2]["cls"], rows[2]
    assert rows[3]["primary"] == (
        "Primary lane: Jungle, conflicts with another party member"), rows[3]


def test_only_the_twin_on_your_lane_reads_same_as_yours(
        mock_server, pw_browser):
    rows = _rows(pw_browser, mock_server, [
        _raw(_SELF_SID, "SelfTop", "T1", "TOP", "MIDDLE", leader=True),
        _raw(2002, "Twin", "", "JUNGLE", "BOTTOM"),
        _raw(3003, "Twin", "", "TOP", "UTILITY"),
    ])
    assert rows[0]["primary"] == (
        "Primary lane: Top, conflicts with a party member"), rows[0]
    assert rows[1]["primary"] == "Primary lane: Jungle", rows[1]
    assert "is-conflict" not in rows[1]["cls"], rows[1]
    assert rows[2]["primary"] == (
        "Primary lane: Top, same as your primary lane"), rows[2]
    assert "is-conflict-self" in rows[2]["cls"], rows[2]
