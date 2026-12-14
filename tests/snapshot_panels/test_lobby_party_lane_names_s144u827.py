"""
tests/snapshot_panels/test_lobby_party_lane_names_s144u827.py
S144-U-827 (s144 uiux cycle 773) - a Lobby party row names each lane
preference the way the QUEUE lane trigger does: "Primary lane: Jungle",
never "Primary: JUNGLE".

THE DEFECT. web/js/main.js `_renderPartyMembers` -> `prefIcon` built a
party row's lane icon from the uppercase display map LANE_LABELS:
alt "JUNGLE", title / data-tt "Primary: JUNGLE"; an unset lane read
"Primary pref - none set" on a bare "-" span that carried no name at
all. The QUEUE trigger for the same slot (RM-1556 `_laneTriggerName`)
is named "Primary lane: Jungle" from LANE_NAMES, so one party showed
two vocabularies for one fact. A primary-lane conflict was drawn on the
row's icon (the red / orange outline, s162 v15) but never named there,
while the trigger names it (RM-1759).

THE FIX. `_lvPrefName(slot, lane, conflictKind, isSelf)` names every
party lane cell from LANE_NAMES with the trigger's head, and names a
conflict in words. The empty cell is role="img" with that name.

WHAT IS MEASURED (headless Chromium, the ui_mock lobby and the polled
path with members built by lcu/snapshot_shape.py `_slim_lobby_member`):
  - every cell's name (alt, or aria-label on the empty cell), title and
    data-tt are the same string, "<Slot> lane: <Word>";
  - no cell name carries an uppercase lane enum;
  - the self row's primary reads like #lv-lane-primary's own name;
  - a conflict is named: the self row ", conflicts with a party member"
    (the trigger's words), a teammate on the operator's primary ", same
    as your primary lane", two teammates on one primary ", conflicts
    with another party member";
  - an unset teammate lane is an img-role cell named "<Slot> lane: not
    set".
"""
import json
import re
from pathlib import Path

from lcu.snapshot_shape import _slim_lobby_member
from tests.snapshot_panels.test_lobby_render_stability import _open_lobby_stability

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "lobby.json"

# The words of web/js/main.js LANE_NAMES (and index.html #lv-lane-popup alts).
_WORDS = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Middle",
          "BOTTOM": "Bottom", "UTILITY": "Support", "FILL": "Fill"}
_ENUM_RE = re.compile(r"\b(TOP|JUNGLE|MIDDLE|BOTTOM|UTILITY|SUPPORT|FILL)\b")

_SELF_SID = 1001

_CELLS_JS = r"""
() => Array.from(document.querySelectorAll(
    '#lv-members-list li.lobby-member-row:not(.is-placeholder)'))
  .map((li) => ({
    self: li.classList.contains('is-self'),
    name: (li.querySelector('.lobby-member-name') || {}).textContent || '',
    cells: Array.from(li.querySelectorAll('.lv-party-section-prefs > *'))
      .map((c) => ({tag: c.tagName.toLowerCase(),
                    role: c.getAttribute('role'),
                    label: c.tagName === 'IMG' ? c.getAttribute('alt')
                                               : c.getAttribute('aria-label'),
                    title: c.getAttribute('title'),
                    tt: c.getAttribute('data-tt')})),
  }))
"""


def _no_request(*_a, **_k):
    return None, None


def _raw(sid, name, tag, first, second, leader=False):
    """A synthetic raw /lol-lobby/v2/lobby member (no real ids)."""
    return {"summonerId": sid, "gameName": name, "tagLine": tag,
            "summonerLevel": 100 + sid % 100, "isLeader": leader,
            "firstPositionPreference": first,
            "secondPositionPreference": second, "puuid": ""}


def _polled(pw_browser, mock_server, raws):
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
        rows = page.evaluate(_CELLS_JS)
        trigger = page.evaluate(
            "document.getElementById('lv-lane-primary')"
            ".getAttribute('aria-label')")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return {r["name"]: r for r in rows}, trigger


def _one_name(cell):
    """The cell's name; title and data-tt must say the same thing."""
    assert cell["label"], cell
    assert cell["title"] == cell["label"] == cell["tt"], cell
    assert not _ENUM_RE.search(cell["label"]), cell
    return cell["label"]


def test_mock_lobby_names_every_lane_in_words(mock_server, pw_browser):
    doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    members = doc["lobby"]["members"]
    ctx, page, errors, _hits = _open_lobby_stability(pw_browser, mock_server)
    try:
        page.wait_for_function(
            "(n) => document.querySelectorAll('#lv-members-list "
            "li.lobby-member-row:not(.is-placeholder)').length === n",
            arg=len(members), timeout=10_000)
        rows = page.evaluate(_CELLS_JS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(rows) == len(members), rows
    for m, r in zip(members, rows):
        prefs = m["position_preferences"]
        got = [_one_name(c) for c in r["cells"]]
        want = ["Primary lane: " + _WORDS[prefs["first_preference"]],
                "Secondary lane: " + _WORDS[prefs["second_preference"]]]
        assert got == want, (m["riot_id"], r)


def test_polled_conflicts_are_named_on_the_rows(mock_server, pw_browser):
    by_name, trigger = _polled(pw_browser, mock_server, [
        _raw(_SELF_SID, "SelfMid", "T1", "MIDDLE", "BOTTOM", leader=True),
        _raw(2002, "MateJg", "T2", "JUNGLE", "TOP"),
        _raw(3003, "MateMid", "T3", "MIDDLE", "UTILITY"),
    ])
    me = [_one_name(c) for c in by_name["SelfMid"]["cells"]]
    assert me == ["Primary lane: Middle, conflicts with a party member",
                  "Secondary lane: Bottom"], me
    # The self row's primary reads exactly like the QUEUE trigger's name.
    assert me[0] == trigger, (me[0], trigger)
    jg = [_one_name(c) for c in by_name["MateJg"]["cells"]]
    assert jg == ["Primary lane: Jungle", "Secondary lane: Top"], jg
    mid = [_one_name(c) for c in by_name["MateMid"]["cells"]]
    assert mid == ["Primary lane: Middle, same as your primary lane",
                   "Secondary lane: Support"], mid


def test_polled_teammate_clash_and_unset_lane(mock_server, pw_browser):
    by_name, trigger = _polled(pw_browser, mock_server, [
        _raw(_SELF_SID, "SelfTop", "T1", "TOP", "MIDDLE", leader=True),
        _raw(2002, "MateJgA", "T2", "JUNGLE", "UNSELECTED"),
        _raw(3003, "MateJgB", "T3", "JUNGLE", "BOTTOM"),
    ])
    assert trigger == "Primary lane: Top", trigger
    me = [_one_name(c) for c in by_name["SelfTop"]["cells"]]
    assert me == ["Primary lane: Top", "Secondary lane: Middle"], me
    a = by_name["MateJgA"]["cells"]
    assert [_one_name(c) for c in a] == [
        "Primary lane: Jungle, conflicts with another party member",
        "Secondary lane: not set"], a
    # The unset cell is a "-" span: it needs an img role to carry a name.
    assert a[1]["tag"] == "span" and a[1]["role"] == "img", a[1]
    b = [_one_name(c) for c in by_name["MateJgB"]["cells"]]
    assert b == ["Primary lane: Jungle, conflicts with another party member",
                 "Secondary lane: Bottom"], b
