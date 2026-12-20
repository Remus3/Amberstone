"""core.patch_impact - s144 true-audit cycle 356 (S144-T-1092..1097).

core/patch_impact.py backs GET /api/patch-impact (dashboard/routes_patch_impact,
already audited in s144t222) and promises "Never raises" and "a stated reason"
for a missing or unreadable input. Each test below was red on the file as it
stood before this cycle:

* S144-T-1092 - the read-only db URI was "file:<raw path>?mode=ro", so a '#',
  '?' or '%' in the checkout path ended or rewrote the path: the real db was
  never read (a "no readable match history" panel) and SQLite opened, and
  could create, a different file. Path.as_uri() percent-encodes them, as the
  sibling core.duration_winrate already does.
* S144-T-1093 - results ignored the RM-610 resolved-WR rule: a NULL or junk
  tracked_win was SUMmed as a loss, and an early-surrender remake longer than
  MIN_DURATION_S was a full game. Now a remake is not a game; an unknown
  result is a game played (it counts toward games / play share) but never
  enters wins or the winrate denominator.
* S144-T-1094 - a wrong-shaped diff report raised AttributeError / TypeError
  out of compute_patch_impact, and a build side that was a str was iterated
  one character at a time, attributing changed items the build never holds.
* S144-T-1095 - champion_key_map raised on a list top level or a deeply nested
  champions.json, took a bool, a float or a non-ASCII-digit key as a Riot id,
  and joined the patch argument into a path unchecked ("../x" read outside the
  snapshot root).
* S144-T-1096 - a list mode raised TypeError, an infinite top_n / min_games
  raised OverflowError, and True / 3.9 were silently read as 1 / 3.
* S144-T-1097 - an old / new patch that is not a snapshot name ("../..", an
  int) reached the diff tool and the champions.json path; available_patches
  listed any directory whose name merely began with a digit.

Everything is injected or built under tmp_path - nothing reads data/.
"""
from __future__ import annotations

import json
import sqlite3
import sys

import pytest

from core import patch_impact as pi

KEY_MAP = {
    222: {"id": "Jinx", "name": "Jinx"},
    64: {"id": "LeeSin", "name": "Lee Sin"},
}
PATCHES = ["16.13.1", "16.14.1"]


def _report():
    return {"sections": {
        "items": {"changed": [
            {"id": "3153", "name": "Blade of the Ruined King",
             "fields": {"gold.total": [3200, 3100]}},
            {"id": "3", "name": "One-char id",
             "fields": {"gold.total": [1, 2]}},
        ]},
        "champions": {"changed": [
            {"id": "Jinx", "fields": {"stats.attackdamage": [59, 57]}},
        ]},
    }}


def _schema(conn, *, participants=True):
    conn.execute("CREATE TABLE matches (match_id TEXT, tracked_champion_id "
                 "INTEGER, map_id INTEGER, game_duration_s INTEGER, "
                 "tracked_win INTEGER)")
    if participants:
        conn.execute("CREATE TABLE participants (match_id TEXT, "
                     "game_ended_in_early_surrender INTEGER)")


def _insert(conn, rows):
    """rows: (match_id, champ, map_id, duration_s, win, early_surrender)."""
    for mid, champ, map_id, dur, win, ff in rows:
        conn.execute("INSERT INTO matches VALUES (?,?,?,?,?)",
                     (mid, champ, map_id, dur, win))
        conn.execute("INSERT INTO participants VALUES (?,?)", (mid, ff))


def _mem(rows, *, participants=True):
    conn = sqlite3.connect(":memory:")
    _schema(conn, participants=participants)
    if participants:
        _insert(conn, rows)
    else:
        conn.executemany("INSERT INTO matches VALUES (?,?,?,?,?)",
                         [r[:5] for r in rows])
    conn.commit()
    return conn


def _games(champ, n, win=1, *, start=0, dur=1800, ff=0, map_id=12):
    return [(f"M{champ}_{start + i}", champ, map_id, dur, win, ff)
            for i in range(n)]


def _compute(rows, report=None, **kw):
    conn = _mem(rows)
    try:
        return pi.compute_patch_impact(
            conn=conn, diff_fn=lambda *a, **k: report or _report(),
            patches=PATCHES, key_map=KEY_MAP, **kw)
    finally:
        conn.close()


def _file_db(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        _schema(conn)
        _insert(conn, rows)
        conn.commit()
    finally:
        conn.close()


# ----- S144-T-1092: the read-only URI -----------------------------------------

@pytest.mark.parametrize("folder", ["a#b", "x%41y", "q?mode=rwc"])
def test_db_in_a_path_with_uri_metacharacters_is_read(tmp_path, monkeypatch,
                                                       folder):
    if "?" in folder and sys.platform == "win32":
        pytest.skip("'?' is not a legal Windows file name character")
    db = tmp_path / folder / "rewind_history.db"
    _file_db(db, _games(222, 6))
    monkeypatch.setattr(pi, "_REWIND_DB", db)
    before = sorted(p.name for p in tmp_path.rglob("*"))
    out = pi.compute_patch_impact(diff_fn=lambda *a, **k: _report(),
                                  patches=PATCHES, key_map=KEY_MAP)
    assert out["reason"] is None
    assert [c["champion"] for c in out["champions"]] == ["Jinx"]
    assert out["champions"][0]["games"] == 6
    # A read-only open never creates a stray file beside the real one.
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


def test_open_ro_never_writes(tmp_path, monkeypatch):
    db = tmp_path / "r#w" / "rewind_history.db"
    _file_db(db, _games(222, 5))
    monkeypatch.setattr(pi, "_REWIND_DB", db)
    conn = pi._open_ro()
    assert conn is not None
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM matches")
    finally:
        conn.close()


# ----- S144-T-1093: RM-610 resolved results ----------------------------------

def test_null_result_is_a_game_but_not_a_loss():
    rows = _games(222, 5, win=1) + _games(222, 5, win=None, start=5)
    out = _compute(rows)
    row = out["champions"][0]
    assert row["games"] == 10 and row["wins"] == 5
    assert row["resolved"] == 5
    # laplace over RESOLVED games only: (5 + 1) / (5 + 2).
    assert row["winrate"] == round(100.0 * 6 / 7, 1)
    assert out["unresolved"] == 5 and out["n_matches"] == 10


def test_junk_text_result_is_unresolved():
    rows = _games(222, 5, win=0) + _games(222, 2, win="maybe", start=5)
    out = _compute(rows)
    row = out["champions"][0]
    assert (row["games"], row["wins"], row["resolved"]) == (7, 0, 5)
    assert row["winrate"] == round(100.0 * 1 / 7, 1)
    assert out["unresolved"] == 2


def test_early_surrender_remake_is_not_a_game():
    rows = _games(222, 5, win=1) + _games(222, 4, win=0, start=5, dur=400,
                                          ff=1)
    out = _compute(rows)
    row = out["champions"][0]
    assert (row["games"], row["wins"], row["resolved"]) == (5, 5, 5)
    assert out["n_matches"] == 5


def test_a_champion_with_no_resolved_game_has_no_winrate():
    out = _compute(_games(222, 6, win=None))
    row = out["champions"][0]
    assert row["games"] == 6 and row["resolved"] == 0
    assert row["winrate"] is None


def test_a_row_whose_champion_id_is_not_a_positive_int_is_skipped():
    rows = (_games(222, 5) + _games(0, 6, start=5) + _games(-3, 6, start=11)
            + _games("abc", 6, start=17) + _games(2.5, 6, start=23))
    out = _compute(rows)
    assert [c["champion_id"] for c in out["champions"]] == [222]
    assert out["n_matches"] == 5


def test_a_db_without_a_participants_table_still_reads():
    conn = _mem(_games(222, 5) + _games(64, 6, win=0, start=5),
                participants=False)
    try:
        out = pi.compute_patch_impact(conn=conn,
                                      diff_fn=lambda *a, **k: _report(),
                                      patches=PATCHES, key_map=KEY_MAP)
    finally:
        conn.close()
    assert [c["champion"] for c in out["champions"]] == ["LeeSin", "Jinx"]
    assert out["n_matches"] == 11 and out["unresolved"] == 0


def test_a_closed_injected_connection_is_unavailable():
    conn = _mem(_games(222, 5))
    conn.close()
    out = pi.compute_patch_impact(conn=conn, diff_fn=lambda *a, **k: _report(),
                                  patches=PATCHES, key_map=KEY_MAP)
    # S144-T-3067: a failed read is no longer worded as "no history yet".
    assert out == {"ok": False, "source": "unavailable", "error": "query"}


# ----- S144-T-1094: wrong-shaped diff reports --------------------------------

_BAD_REPORTS = [
    {"sections": {"champions": []}},
    {"sections": {"champions": {"changed": 7}}},
    {"sections": {"champions": {"changed": [{"id": "Jinx", "fields": []}]}}},
    {"sections": {"champions": {"changed": [{"id": "Jinx",
                                             "fields": "abc"}]}}},
    {"sections": {"abilities": []}},
    {"sections": {"abilities": {"changed": [{"champion": "Jinx",
                                             "fields": [1, 2]}]}}},
    {"sections": {"builds": []}},
    {"sections": {"builds": {"aram": []}}},
    {"sections": {"builds": {"aram": {"changed": "xy"}}}},
    {"sections": {"items": []}},
    {"sections": {"items": {"changed": 5}}},
    {"sections": {"items": {"changed": [{"id": "3153", "fields": [1]}]}}},
    {"sections": {"items": {"changed": [{"id": ["x"],
                                         "fields": {"g": [1, 2]}}]}}},
]


@pytest.mark.parametrize("report", _BAD_REPORTS)
def test_wrong_shaped_report_never_raises(report):
    out = _compute(_games(222, 5), report=report)
    assert out["ok"] is True
    assert out["champions"][0]["change_count"] == 0


def test_a_str_build_side_is_not_read_one_character_at_a_time():
    report = _report()
    report["sections"]["builds"] = {"aram": {"changed": [
        {"champion": "Jinx", "archetype": "balanced", "items": ["31", "35"]},
    ]}}
    out = _compute(_games(222, 5), report=report)
    row = out["champions"][0]
    # Item "3" changed, but no build holds it: "31" is not a list of ids.
    assert row["item_changes"] == []


def test_non_id_build_entries_are_ignored_but_real_ids_still_count():
    report = _report()
    report["sections"]["builds"] = {"aram": {"changed": [
        {"champion": "Jinx", "archetype": "balanced",
         "items": [[True, {"x": 1}, None, 3153], ["3153"]]},
    ]}}
    out = _compute(_games(222, 5), report=report)
    ids = [i["item_id"] for i in out["champions"][0]["item_changes"]]
    assert ids == ["3153"]


def test_a_bool_in_a_build_side_is_not_an_item_id():
    report = {"sections": {
        "items": {"changed": [{"id": "True", "fields": {"g": [1, 2]}}]},
        "builds": {"aram": {"changed": [
            {"champion": "Jinx", "archetype": "x", "items": [[True], []]},
        ]}},
    }}
    out = _compute(_games(222, 5), report=report)
    assert out["champions"][0]["item_changes"] == []


@pytest.mark.parametrize("bad_id", [["x"], None, True, {"a": 1}, ""])
def test_a_changed_item_row_without_a_real_id_is_not_counted(bad_id):
    report = {"sections": {"items": {"changed": [
        {"id": bad_id, "fields": {"gold.total": [1, 2]}},
        {"id": 3153, "fields": {"gold.total": [3200, 3100]}},
    ]}}}
    out = _compute(_games(222, 5), report=report)
    assert out["changed_items"] == 1


def test_a_non_str_champion_row_id_is_skipped():
    report = {"sections": {"champions": {"changed": [
        {"id": None, "fields": {"a": [1, 2]}},
        {"id": ["Jinx"], "fields": {"a": [1, 2]}},
    ]}}}
    out = _compute(_games(222, 5), report=report)
    assert out["champions"][0]["change_count"] == 0


# ----- S144-T-1095: champion_key_map ------------------------------------------

def _snapshot(root, patch, blob):
    d = root / patch
    d.mkdir(parents=True, exist_ok=True)
    text = blob if isinstance(blob, str) else json.dumps(blob)
    (d / "champions.json").write_text(text, encoding="utf-8")


def test_key_map_on_a_list_top_level_is_empty(tmp_path):
    _snapshot(tmp_path, "16.14.1", [1, 2, 3])
    assert pi.champion_key_map("16.14.1", root=tmp_path) == {}


def test_key_map_on_a_deeply_nested_file_is_empty(tmp_path):
    _snapshot(tmp_path, "16.14.1", "[" * 200000 + "]" * 200000)
    assert pi.champion_key_map("16.14.1", root=tmp_path) == {}


def test_key_map_accepts_only_plain_positive_ids(tmp_path):
    _snapshot(tmp_path, "16.14.1", {"data": {
        "Jinx": {"key": "222", "name": "Jinx"},
        "LeeSin": {"key": 64, "name": "Lee Sin"},
        "Annie": {"key": True, "name": "Annie"},
        "Olaf": {"key": 2.0, "name": "Olaf"},
        "Galio": {"key": "\u0663", "name": "Galio"},
        "Zero": {"key": "0", "name": "Zero"},
        "Neg": {"key": -5, "name": "Neg"},
        "Pad": {"key": " 7 ", "name": "Pad"},
    }})
    assert pi.champion_key_map("16.14.1", root=tmp_path) == {
        222: {"id": "Jinx", "name": "Jinx"},
        64: {"id": "LeeSin", "name": "Lee Sin"},
    }


def test_key_map_name_must_be_a_str(tmp_path):
    _snapshot(tmp_path, "16.14.1", {"data": {
        "Jinx": {"key": "222", "name": 5},
    }})
    assert pi.champion_key_map("16.14.1", root=tmp_path) == {
        222: {"id": "Jinx", "name": "Jinx"},
    }


@pytest.mark.parametrize("patch", ["../outside", "16.14.1/../../outside",
                                   16, None, "", "16.14.1\x00"])
def test_key_map_refuses_a_patch_that_is_not_a_snapshot_name(tmp_path, patch):
    root = tmp_path / "root"
    root.mkdir()
    _snapshot(tmp_path, "outside", {"data": {"Jinx": {"key": "222"}}})
    _snapshot(root, "16", {"data": {"Jinx": {"key": "222"}}})
    assert pi.champion_key_map(patch, root=root) == {}


# ----- S144-T-1096: arguments -------------------------------------------------

@pytest.mark.parametrize("mode", [["sr"], {"sr": 1}, None, 11, b"sr"])
def test_a_non_str_mode_falls_back_to_the_default(mode):
    out = _compute(_games(222, 5), mode=mode)
    assert out["mode"] == pi.DEFAULT_MODE


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan"),
                                   True, False, 3.9, "12", None])
def test_a_non_int_count_falls_back_to_the_default(value):
    out = _compute(_games(222, 5), top_n=value, min_games=value)
    assert out["top_n"] == pi.DEFAULT_TOP_N
    assert out["min_games"] == pi.DEFAULT_MIN_GAMES


def test_an_int_count_is_still_clamped_to_one():
    out = _compute(_games(222, 5), top_n=-4, min_games=0)
    assert (out["top_n"], out["min_games"]) == (1, 1)


def test_a_huge_int_count_is_accepted():
    out = _compute(_games(222, 5), top_n=10 ** 30, min_games=5)
    assert out["top_n"] == 10 ** 30 and len(out["champions"]) == 1


# ----- S144-T-1097: patch names ----------------------------------------------

@pytest.mark.parametrize("old, new", [
    ("../../etc", "16.14.1"), ("16.13.1", "..\\x"), (16, "16.14.1"),
    ("16.13.1", ["16.14.1"]), ("16.13.1/..", "16.14.1"),
    ("1\u0666.1", "16.14.1"),
])
def test_a_non_snapshot_patch_never_reaches_the_diff_or_the_disk(old, new):
    calls = []

    def spy(*a, **k):
        calls.append(a)
        return _report()

    conn = _mem(_games(222, 5))
    try:
        out = pi.compute_patch_impact(conn=conn, diff_fn=spy, patches=PATCHES,
                                      old_patch=old, new_patch=new)
    finally:
        conn.close()
    assert calls == []
    assert out["ok"] is True and out["champions"] == []
    assert out["reason"] == "patch is not a snapshot name"
    assert out["old_patch"] is None and out["new_patch"] is None


def test_a_junk_newest_dir_on_disk_is_not_a_patch(tmp_path):
    for name in ("16.13.1", "16.14.1", "16.99_tmp", "99abc", "2\u00b2",
                 "16.15.1.0.9"):
        (tmp_path / name).mkdir()
    (tmp_path / "17.1.1").write_text("not a dir", encoding="utf-8")
    assert pi.available_patches(root=tmp_path) == ["16.13.1", "16.14.1"]


def test_a_snapshot_patch_name_still_reaches_the_diff():
    calls = []

    def spy(*a, **k):
        calls.append(a)
        return _report()

    conn = _mem(_games(222, 5))
    try:
        out = pi.compute_patch_impact(conn=conn, diff_fn=spy, patches=PATCHES,
                                      old_patch="16.9", new_patch="16.10.1",
                                      key_map=KEY_MAP)
    finally:
        conn.close()
    assert calls == [("16.9", "16.10.1")]
    assert out["reason"] is None and out["champions"][0]["change_count"] == 1
