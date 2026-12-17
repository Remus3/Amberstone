"""s144 cycle 638: second true-audit pass of lcu/draft_log.py (RM-609).

First pass: s144 cycle 16 (tests/test_draft_log_true_audit_s144.py, F1-F7).
Synthetic, name-scrubbed sessions only (the RM-609 fixture shape). Each
finding was measured on HEAD by calling the real functions:

  S144-T-2613  _as_int coerced too much. A fractional float was TRUNCATED
               (localPlayerCellId 2.5 marked cell 2 as the local player, an
               actorCellId 1.9 put the action on ally cell 1, a championId
               11.7 was stored as champion 11), and a str read "1_1" as 11,
               "+5" / NBSP-padded / Arabic-Indic digits as ids, and bytes as
               an id. An id is now an int, a finite integral float, or a str
               of ASCII digits (one optional leading "-", JSON whitespace
               trimmed) - the lcu/champ_select_shape._as_int rule.
  S144-T-2614  action type and assigned position were stored raw: a type
               carrying ESC / CR / LF plus 100000 characters was persisted on
               every row, and attach_draft_log upper-cased a non-ASCII
               position, so "m" + U+0131 + "ddle" read as MIDDLE. A text
               field is now a short ASCII word or "", on write AND on read
               (rows an older build already stored read clean).
  S144-T-2615  the action count was unbounded: a 200000-action session was
               flattened, signed and written as 200000 rows every tick of
               the finalization window. More actions or groups than any
               draft has is not a draft: nothing is captured.
"""
from __future__ import annotations

import sqlite3

import pytest

from lcu import draft_log as dl
from tests.test_draft_log_rm609 import GAME_ID, MATCH_ID, _rewind_db, _session


def _row(rows, action_index):
    return next(r for r in rows if r["action_index"] == action_index)


# -- characterization (green at HEAD) -------------------------------------------

def test_char_real_session_parses_as_before():
    rows = dl.parse_draft(_session())
    assert len(rows) == 20
    assert [r["actor_cell_id"] for r in rows if r["is_local"]] == [2, 2]
    pick = _row(rows, 10)
    assert (pick["side"], pick["assigned_position"], pick["action_type"],
            pick["champion_id"], pick["final_champion_id"]) == (
        "ally", "jungle", "pick", 11, 11)
    assert dl.session_game_id(_session()) == GAME_ID
    assert dl.session_queue_id(_session()) == 420


def test_char_str_game_id_from_snapshot_shape_still_keys_a_draft():
    # lcu/snapshot_shape publishes the gameflow game id as str(int).
    calls = []
    rec = dl.DraftRecorder(sink=lambda g, r, q: calls.append(g))
    sess = _session(game_id=0)
    rec.observe_session(sess)
    rec.note_game_id(str(GAME_ID))
    assert calls == [GAME_ID]


def test_char_integral_float_and_digit_str_ids_still_read():
    sess = _session()
    sess["localPlayerCellId"] = 2.0
    sess["actions"][1][0]["championId"] = "11"
    sess["gameId"] = float(GAME_ID)
    rows = dl.parse_draft(sess)
    assert [r["actor_cell_id"] for r in rows if r["is_local"]] == [2, 2]
    assert _row(rows, 10)["champion_id"] == 11
    assert dl.session_game_id(sess) == GAME_ID


def test_char_real_text_values_and_attach_resolution(tmp_path):
    conn = _rewind_db(tmp_path)
    try:
        dl.store_draft(conn, GAME_ID, dl.parse_draft(_session()), queue_id=420)
        out = dl.attach_draft_log(conn, MATCH_ID)
    finally:
        conn.close()
    assert out["draft_source"] == "lcu"
    local = next(a for a in out["actions"] if a["is_local"]
                 and a["action_type"] == "pick")
    assert local["resolved_position"] == "MIDDLE"
    types = {a["action_type"] for a in out["actions"]}
    assert types == {"ban", "pick"}


def test_char_twenty_one_action_draft_with_reveal_is_kept():
    sess = _session()
    sess["actions"].append([{"actorCellId": -1, "type": "ten_bans_reveal",
                             "championId": 0, "completed": True}])
    rows = dl.parse_draft(sess)
    assert len(rows) == 21
    assert rows[-1]["action_type"] == "ten_bans_reveal"


# -- S144-T-2613: non-canonical ids ---------------------------------------------

def test_t2613_fractional_local_cell_marks_no_player_local():
    sess = _session()
    sess["localPlayerCellId"] = 2.5
    rows = dl.parse_draft(sess)
    assert [r for r in rows if r["is_local"]] == []


def test_t2613_fractional_actor_cell_is_an_unknown_cell():
    sess = _session()
    sess["actions"][1][0]["actorCellId"] = 1.9
    row = _row(dl.parse_draft(sess), 10)
    assert row["actor_cell_id"] == -1
    assert row["side"] == ""


def test_t2613_fractional_team_cell_keys_no_entry():
    sess = _session()
    sess["myTeam"][1]["cellId"] = 1.5
    row = _row(dl.parse_draft(sess), 10)
    assert row["side"] == ""
    assert row["final_champion_id"] == 0


@pytest.mark.parametrize("raw", [
    11.7, "1_1", "+11", "\u00a011", "\u0661\u0661", b"11", "11.0",
], ids=["fraction", "underscore", "plus", "nbsp", "arabic-indic", "bytes",
        "float-str"])
def test_t2613_non_canonical_champion_id_is_no_champion(raw):
    sess = _session()
    sess["actions"][1][0]["championId"] = raw
    assert _row(dl.parse_draft(sess), 10)["champion_id"] == 0


@pytest.mark.parametrize("raw", [
    "\u0664\u0661", "\u00a041", "4_1", float(GAME_ID) + 0.5, b"41",
], ids=["arabic-indic", "nbsp", "underscore", "fraction", "bytes"])
def test_t2613_non_canonical_game_id_keys_nothing(raw):
    sess = _session()
    sess["gameId"] = raw
    assert dl.session_game_id(sess) == 0


def test_t2613_json_whitespace_padded_digit_str_is_still_an_id():
    sess = _session()
    sess["gameId"] = " 41\t"
    assert dl.session_game_id(sess) == 41


def test_t2613_fractional_queue_id_is_no_queue():
    sess = _session()
    sess["gameData"]["queue"]["id"] = 420.9
    assert dl.session_queue_id(sess) == 0


@pytest.mark.parametrize("raw", ["4_1", "\u0664\u0661", 41.5, b"41"],
                         ids=["underscore", "arabic-indic", "fraction", "bytes"])
def test_t2613_note_game_id_refuses_a_non_canonical_id(raw):
    calls = []
    rec = dl.DraftRecorder(sink=lambda g, r, q: calls.append(g))
    rec.observe_session(_session(game_id=0))
    rec.note_game_id(raw)
    assert calls == []


def test_t2613_store_draft_refuses_a_fractional_game_id():
    conn = sqlite3.connect(":memory:")
    try:
        assert dl.store_draft(conn, 41.5, dl.parse_draft(_session())) == 0
        assert dl.load_draft(conn, 41.5) == []
    finally:
        conn.close()


# -- S144-T-2614: raw text persisted, non-ASCII case-fold -----------------------

@pytest.mark.parametrize("raw", [
    "pick\x1b[31m\r\nFORGED", "x" * 100000, "pi\u0441k", "pick ", "",
], ids=["control-bytes", "huge", "cyrillic-es", "trailing-space", "empty"])
def test_t2614_junk_action_type_is_empty(raw):
    sess = _session()
    sess["actions"][1][0]["type"] = raw
    assert _row(dl.parse_draft(sess), 10)["action_type"] == ""


@pytest.mark.parametrize("raw", [
    "m\u0131ddle", "\u017fupport", "top\x00", "j" * 1000, "mid dle",
], ids=["dotless-i", "long-s", "nul", "huge", "space"])
def test_t2614_junk_assigned_position_is_empty(raw):
    sess = _session()
    sess["myTeam"][1]["assignedPosition"] = raw
    assert _row(dl.parse_draft(sess), 10)["assigned_position"] == ""


def test_t2614_store_draft_never_persists_a_raw_text_field():
    rows = dl.parse_draft(_session())
    rows[10] = dict(rows[10], action_type="pick\r\nFORGED" + "x" * 5000,
                    assigned_position="m\u0131ddle")
    conn = sqlite3.connect(":memory:")
    try:
        dl.store_draft(conn, GAME_ID, rows)
        stored = conn.execute(
            "SELECT action_type, assigned_position FROM draft_log "
            "WHERE game_id = ? AND action_index = 10", (GAME_ID,)).fetchone()
    finally:
        conn.close()
    assert stored == ("", "")


def _store_raw(conn, action_type, assigned_position):
    """Write rows the way an older build did: text copied raw."""
    rows = dl.parse_draft(_session())
    dl.ensure_table(conn)
    cols = ", ".join(dl._ROW_COLS)
    marks = ", ".join("?" * len(dl._ROW_COLS))
    for r in rows:
        vals = dict(r)
        if r["is_local"] and r["action_type"] == "pick":
            vals["action_type"] = action_type
            vals["assigned_position"] = assigned_position
        conn.execute(
            f"INSERT INTO draft_log (game_id, {cols}) VALUES (?, {marks})",
            (GAME_ID, *(vals[c] for c in dl._ROW_COLS)))
    conn.commit()


def test_t2614_already_stored_junk_reads_clean(tmp_path):
    conn = _rewind_db(tmp_path)
    try:
        _store_raw(conn, "pick\x1b]0;x\x07", "m\u0131ddle")
        loaded = dl.load_draft(conn, GAME_ID)
        out = dl.attach_draft_log(conn, MATCH_ID)
    finally:
        conn.close()
    local = next(r for r in loaded if r["is_local"] and r["action_index"] == 14)
    assert local["action_type"] == ""
    assert local["assigned_position"] == ""
    resolved = [a["resolved_position"] for a in out["actions"]
                if a["action_index"] == 14]
    assert resolved == [""]


def test_t2614_already_stored_dotless_position_never_resolves_as_ascii(tmp_path):
    conn = _rewind_db(tmp_path)
    try:
        _store_raw(conn, "pick", "m\u0131ddle")
        out = dl.attach_draft_log(conn, MATCH_ID)
    finally:
        conn.close()
    # Only the local PICK row (action 14) was stored with the look-alike; the
    # local ban row keeps its real "middle".
    resolved = {a["action_index"]: a["resolved_position"]
                for a in out["actions"] if a["is_local"]}
    assert resolved == {2: "MIDDLE", 14: ""}


# -- S144-T-2615: unbounded action count ----------------------------------------

def test_t2615_huge_action_list_is_not_a_draft():
    sess = _session()
    one = {"actorCellId": 0, "type": "pick", "championId": 1, "completed": True}
    sess["actions"] = [[one]] * 200000
    assert dl.parse_draft(sess) == []


def test_t2615_one_huge_group_is_not_a_draft():
    sess = _session()
    one = {"actorCellId": 0, "type": "pick", "championId": 1, "completed": True}
    sess["actions"] = [[one] * 5000]
    assert dl.parse_draft(sess) == []


def test_t2615_huge_list_of_empty_groups_is_not_a_draft():
    sess = _session()
    sess["actions"] = sess["actions"] + [[]] * 200000
    assert dl.parse_draft(sess) == []


def test_t2615_cap_boundary():
    one = {"actorCellId": 0, "type": "pick", "championId": 1, "completed": True}
    sess = _session()
    sess["actions"] = [[one]] * dl._MAX_ACTIONS
    assert len(dl.parse_draft(sess)) == dl._MAX_ACTIONS
    sess["actions"] = [[one]] * (dl._MAX_ACTIONS + 1)
    assert dl.parse_draft(sess) == []


def test_t2615_cap_boundary_inside_one_group():
    one = {"actorCellId": 0, "type": "pick", "championId": 1, "completed": True}
    sess = _session()
    sess["actions"] = [[one] * dl._MAX_ACTIONS]
    assert len(dl.parse_draft(sess)) == dl._MAX_ACTIONS
    sess["actions"] = [[one] * (dl._MAX_ACTIONS + 1)]
    assert dl.parse_draft(sess) == []


def test_t2615_recorder_never_offers_a_huge_session_to_the_sink():
    calls = []
    rec = dl.DraftRecorder(sink=lambda g, r, q: calls.append(len(r)))
    sess = _session()
    one = {"actorCellId": 0, "type": "pick", "championId": 1, "completed": True}
    sess["actions"] = [[one]] * 200000
    rec.observe_session(sess)
    assert calls == []
