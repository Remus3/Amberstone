"""True-audit (lane 8, s144 cycle 538) of core/augment_recommender.py.

Each test pins one finding (S144-T-2109..2113, provisional ids):

* S144-T-2109 - the read-only sqlite URI was a raw f-string
  ``file:{path}?mode=ro``: a '#' in the path cut it short, so SQLite opened
  (and CREATED, read-write) a different file and the scan read an empty
  history that was then cached as valid.
* S144-T-2110 - one malformed row (non-dict participant / identity / stats /
  player, an unhashable puuid or queueId, a non-numeric augment slot, a
  non-UTF-8 blob) raised out of load_own_history and recommend, whose
  docstrings say they never raise; the coaches swallowed it at debug level,
  so one bad row blanked the augment panel for every pick.
* S144-T-2111 - augment slot values were coerced with int(): True counted as
  augment 1, a float was truncated, a negative id counted.
* S144-T-2112 - stats.win was read by truthiness, so a string "Fail" (the
  Match-V4 team spelling) counted as a WIN.
* S144-T-2113 - recommend() dropped the WHOLE offer when one element was not
  numeric, coerced True / 1.9 / -3 into ids, and ranked a duplicated offered
  id twice.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import augment_external_source as X
from core import augment_recommender as R

_TP = "tracked-puuid-ta"


@pytest.fixture(autouse=True)
def _reset():
    R.reset_cache()
    yield
    R.reset_cache()


def _detail(augs, won=True, *, puuid=_TP, stats_extra=None):
    stats = {"win": won}
    for i, a in enumerate(augs, 1):
        stats[f"playerAugment{i}"] = a
    if stats_extra:
        stats.update(stats_extra)
    return {
        "tracked_puuid": puuid,
        "lcu_match_detail": {
            "gameMode": "KIWI",
            "queueId": 2400,
            "participantIdentities": [
                {"participantId": 1, "player": {"puuid": puuid}},
            ],
            "participants": [{"participantId": 1, "stats": stats}],
        },
    }


def _db(path: Path, raws) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE matches (id INTEGER PRIMARY KEY, raw_data)")
    for raw in raws:
        conn.execute("INSERT INTO matches (raw_data) VALUES (?)", (raw,))
    conn.commit()
    conn.close()
    return path


def _good(augs=(101,), won=True):
    return json.dumps(_detail(list(augs), won))


def _no_ext(monkeypatch):
    monkeypatch.setattr(R._ext, "get_priors", lambda m: X.AugmentPriorTable(
        mode=m, augments={}))
    monkeypatch.setattr(R._ext, "get_augment_meta", lambda: X.AugmentMetaTable(
        augments={}, _name_index={}))


# -- S144-T-2109: the read-only URI is percent-encoded ---------------------------

@pytest.mark.parametrize("dirname", ["a#b", "a%41b", "a b#c"])
def test_db_path_with_uri_metacharacters_is_read(tmp_path, dirname):
    db = _db(tmp_path / dirname / "match_history.db", [_good()])
    h = R.load_own_history("mayhem", db_path=db)
    assert h.n_matches == 1
    assert h.games == {101: 1}


def test_db_path_with_hash_creates_no_stray_file(tmp_path):
    db = _db(tmp_path / "a#b" / "match_history.db", [_good()])
    before = sorted(p.name for p in tmp_path.iterdir())
    R.load_own_history("mayhem", db_path=db)
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_ro_uri_keeps_mode_ro_and_encodes(tmp_path):
    uri = R._ro_uri(tmp_path / "x#y%z" / "m.db")
    assert uri.startswith("file:")
    assert uri.endswith("?mode=ro")
    assert "#" not in uri
    assert uri.count("?") == 1


def test_history_key_reads_a_hash_path(tmp_path):
    db = _db(tmp_path / "a#b" / "match_history.db", [_good()])
    key = R._history_key(db)
    assert key[1] == 1, key


# -- S144-T-2110: one malformed row never sinks the scan -------------------------

_MALFORMED = [
    pytest.param({"tracked_puuid": _TP, "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": ["junk"],
        "participants": []}}, id="identity-not-dict"),
    pytest.param({"tracked_puuid": _TP, "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": [
            {"participantId": 1, "player": ["junk"]}],
        "participants": []}}, id="player-not-dict"),
    pytest.param({"tracked_puuid": _TP, "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": [
            {"participantId": 1, "player": {"puuid": ["x"]}}],
        "participants": []}}, id="puuid-unhashable"),
    pytest.param({"tracked_puuid": {"x": 1}, "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": [], "participants": []}},
        id="tracked-puuid-unhashable"),
    pytest.param({"tracked_puuid": _TP, "lcu_match_detail": {
        "gameMode": "X", "queueId": [2400], "participantIdentities": [],
        "participants": []}}, id="queueid-unhashable"),
    pytest.param({"tracked_puuid": _TP, "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": [
            {"participantId": 1, "player": {"puuid": _TP}}],
        "participants": ["junk"]}}, id="participant-not-dict"),
    pytest.param({"tracked_puuid": _TP, "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": [
            {"participantId": 1, "player": {"puuid": _TP}}],
        "participants": [{"participantId": 1, "stats": ["junk"]}]}},
        id="stats-not-dict"),
    pytest.param({"tracked_puuid": _TP, "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": "junk",
        "participants": 7}}, id="lists-not-lists"),
    pytest.param({"tracked_puuid": _TP, "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": [
            {"participantId": 1, "player": {"puuid": _TP}}],
        "participants": 7}}, id="participants-not-list"),
    pytest.param({"tracked_puuid": ["x"], "lcu_match_detail": {
        "gameMode": "KIWI", "participantIdentities": [
            {"participantId": 1, "player": {"puuid": ["x"]}}],
        "participants": [{"participantId": 1, "stats": {
            "win": True, "playerAugment1": 909}}]}},
        id="tracked-puuid-not-str-matching"),
    pytest.param(_detail(["abc"]), id="augment-not-numeric"),
    pytest.param(_detail([{"id": 1}]), id="augment-dict"),
]


@pytest.mark.parametrize("bad", _MALFORMED)
def test_malformed_row_is_skipped_not_raised(tmp_path, bad):
    db = _db(tmp_path / "match_history.db", [json.dumps(bad), _good((202,))])
    h = R.load_own_history("mayhem", db_path=db)
    assert h.n_matches == 1
    assert h.games == {202: 1}


def test_non_utf8_blob_is_skipped(tmp_path):
    raw = b'{"lcu_match_detail": "\xff\xfe"}'
    db = _db(tmp_path / "match_history.db", [raw, _good((303,))])
    h = R.load_own_history("mayhem", db_path=db)
    assert h.games == {303: 1}


def test_recommend_survives_a_malformed_row(tmp_path, monkeypatch):
    _no_ext(monkeypatch)
    db = _db(tmp_path / "match_history.db",
             [json.dumps(_detail(["abc"])), _good((5,))])
    res = R.recommend([5, 6], [], db_path=db)
    assert [s.augment_id for s in res.ranked][:1] == [5]
    assert res.n_matches == 1


# -- S144-T-2111: augment slot values ---------------------------------------------

def test_augment_slot_bool_float_negative_are_not_ids(tmp_path):
    db = _db(tmp_path / "match_history.db",
             [json.dumps(_detail([True, 12.7, -4, 0, 55]))])
    h = R.load_own_history("mayhem", db_path=db)
    assert h.games == {55: 1}


def test_augment_slot_digit_string_still_counts(tmp_path):
    db = _db(tmp_path / "match_history.db", [json.dumps(_detail(["77"]))])
    h = R.load_own_history("mayhem", db_path=db)
    assert h.games == {77: 1}


def test_augment_slot_non_ascii_digits_are_not_ids(tmp_path):
    db = _db(tmp_path / "match_history.db",
             [json.dumps(_detail([chr(0x661) + chr(0x662), 9]))])
    h = R.load_own_history("mayhem", db_path=db)
    assert h.games == {9: 1}


# -- S144-T-2112: win must be a real bool -----------------------------------------

@pytest.mark.parametrize("win", ["Fail", "false", "Win", 1, None])
def test_non_bool_win_row_is_skipped(tmp_path, win):
    db = _db(tmp_path / "match_history.db",
             [json.dumps(_detail([11], won=win)), _good((22,), won=False)])
    h = R.load_own_history("mayhem", db_path=db)
    assert h.games == {22: 1}
    assert h.total_wins == 0


def test_missing_win_row_is_skipped(tmp_path):
    d = _detail([11])
    del d["lcu_match_detail"]["participants"][0]["stats"]["win"]
    db = _db(tmp_path / "match_history.db", [json.dumps(d)])
    assert R.load_own_history("mayhem", db_path=db).n_matches == 0


def test_bool_win_characterization(tmp_path):
    db = _db(tmp_path / "match_history.db",
             [_good((1,), won=True), _good((1,), won=False)])
    h = R.load_own_history("mayhem", db_path=db)
    assert (h.games[1], h.wins[1], h.total_wins) == (2, 1, 1)


# -- S144-T-2113: recommend input coercion ----------------------------------------

def test_one_bad_offered_element_keeps_the_rest(monkeypatch):
    _no_ext(monkeypatch)
    res = R.recommend([5, "x", 9], [], db_path=Path("/no/db"))
    assert [s.augment_id for s in res.ranked] == [5, 9]


def test_offered_bool_float_negative_are_dropped(monkeypatch):
    _no_ext(monkeypatch)
    res = R.recommend([True, 1.9, -3, 8, "12"], [], db_path=Path("/no/db"))
    assert [s.augment_id for s in res.ranked] == [8, 12]


def test_duplicate_offered_ranked_once(monkeypatch):
    _no_ext(monkeypatch)
    res = R.recommend([5, 9, 5], [], db_path=Path("/no/db"))
    assert [s.augment_id for s in res.ranked] == [5, 9]


def test_one_bad_picked_element_keeps_the_rest(tmp_path, monkeypatch):
    _no_ext(monkeypatch)
    db = _db(tmp_path / "match_history.db",
             [_good((1, 2), won=True), _good((1, 2), won=True),
              _good((1,), won=False), _good((1,), won=False)])
    good = R.recommend([1], [2], db_path=db).ranked[0].synergy
    R.reset_cache()
    mixed = R.recommend([1], [2, "junk", None], db_path=db).ranked[0].synergy
    assert good != 0.0
    assert mixed == good


def test_duplicate_picked_counts_once(tmp_path, monkeypatch):
    _no_ext(monkeypatch)
    db = _db(tmp_path / "match_history.db",
             [_good((1, 2), won=True), _good((1, 3), won=False)])
    one = R.recommend([1], [2, 3], db_path=db).ranked[0].synergy
    R.reset_cache()
    dup = R.recommend([1], [2, 2, 3], db_path=db).ranked[0].synergy
    assert dup == one


def test_non_iterable_inputs_do_not_raise(monkeypatch):
    _no_ext(monkeypatch)
    assert R.recommend(None, None, db_path=Path("/no/db")).ranked == []
    assert R.recommend(5, [], db_path=Path("/no/db")).ranked == []
    res = R.recommend([4], 7, db_path=Path("/no/db"))
    assert [s.augment_id for s in res.ranked] == [4]
