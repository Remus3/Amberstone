"""s144 true-audit of tools/recover_match_via_match_v5.py (S144-T-2318..2324).

The tool reads one match_history.db row, fetches the operator's Match-V5
detail from Riot (bytes RC did not author) and POSTs an LCU-shaped blob to
the :8888 ingest route. Pure-logic tests: no network, no live DB, no live
dashboard (urlopen and the Riot client are stubbed; every DB is a tmp_path
fixture with synthetic ids).
"""
from __future__ import annotations

import argparse
import io
import math
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import recover_match_via_match_v5 as mod  # noqa: E402


def _make_db(path: Path, rows=()) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE matches (id INTEGER PRIMARY KEY, timestamp TEXT, "
            "mode TEXT, champion TEXT)",
        )
        conn.executemany(
            "INSERT INTO matches (id, timestamp, mode, champion) VALUES (?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()
    return path


# --- S144-T-2318: the row read is read-only and fails as a message ---------


def test_row_info_reads_the_row(tmp_path):
    db = _make_db(tmp_path / "m.db", [(7, "2026-01-02 03:04:05", "SR", "Jinx")])
    assert mod._row_info(db, 7) == ("2026-01-02 03:04:05", "SR", "Jinx")


def test_row_info_missing_db_is_a_message_and_creates_nothing(tmp_path):
    db = tmp_path / "typo" / "match_history.db"
    db.parent.mkdir()
    with pytest.raises(SystemExit) as exc:
        mod._row_info(db, 1)
    assert isinstance(exc.value.code, str)
    assert not db.exists(), "a missing --db path must not be created"


def test_row_info_db_without_matches_table_is_a_message(tmp_path):
    db = tmp_path / "other.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE other (x)")
    conn.commit()
    conn.close()
    before = db.read_bytes()
    with pytest.raises(SystemExit) as exc:
        mod._row_info(db, 1)
    assert isinstance(exc.value.code, str)
    assert db.read_bytes() == before


def test_row_info_path_with_hash_and_percent_reads_the_right_file(tmp_path):
    db = _make_db(tmp_path / "a#b%20c" / "m.db", [(3, "2026-01-02 03:04:05", "ARAM", "Lux")])
    assert mod._row_info(db, 3) == ("2026-01-02 03:04:05", "ARAM", "Lux")


def test_row_info_absent_row_is_a_message(tmp_path):
    db = _make_db(tmp_path / "m.db", [(1, "2026-01-02 03:04:05", "SR", "Jinx")])
    with pytest.raises(SystemExit) as exc:
        mod._row_info(db, 99)
    assert "99" in str(exc.value.code)


# --- S144-T-2319: the row timestamp parse ------------------------------------


def test_row_unix_canonical_format_matches_the_old_parse():
    import datetime as dt

    want = int(dt.datetime.strptime("2026-01-02 03:04:05", "%Y-%m-%d %H:%M:%S").timestamp())  # noqa: DTZ007
    assert mod._row_unix_s("2026-01-02 03:04:05") == want


@pytest.mark.parametrize("text", ["2026-01-02 03:04", "2026-01-02T03:04:05", "2026-01-02 03:04:05.250"])
def test_row_unix_accepts_other_iso_shapes(text):
    got = mod._row_unix_s(text)
    base = mod._row_unix_s("2026-01-02 03:04:00")
    assert base <= got <= base + 6


@pytest.mark.parametrize("junk", [None, "", "yesterday", 1735790645, b"2026-01-02 03:04:05", "2026-13-45 99:99:99"])
def test_row_unix_junk_is_a_message_not_a_traceback(junk):
    with pytest.raises(SystemExit) as exc:
        mod._row_unix_s(junk)
    assert isinstance(exc.value.code, str)


# --- S144-T-2320: junk Match-V5 numbers never raise out of the synth --------


def _m5(**info):
    base = {"gameId": 5, "participants": []}
    base.update(info)
    return {"info": base}


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (3071, 3071), ("3071", 3071), (3071.0, 3071), (None, 0), (0, 0),
        ("abc", 0), (math.nan, 0), (math.inf, 0), (-math.inf, 0), (True, 0),
        (False, 0), (-5, 0), (2.5, 0), ("9" * 5000, 0), ([1], 0), ({"a": 1}, 0),
    ],
)
def test_synth_item_slots_coerce_junk_to_empty(raw, want):
    p = {"participantId": 1, "puuid": "P1", "item0": raw}
    out = mod._synth_lcu_detail(_m5(participants=[p]), "P1")
    assert out["participants"][0]["stats"]["item0"] == want


@pytest.mark.parametrize("raw", ["x", math.nan, math.inf, True, [1], -1])
def test_synth_game_creation_junk_is_zero(raw):
    out = mod._synth_lcu_detail(_m5(gameCreation=raw), "P1")
    assert out["gameCreation"] == 0


@pytest.mark.parametrize("raw", ["x", math.nan, math.inf, True, [1], -1])
def test_synth_game_duration_junk_is_zero(raw):
    out = mod._synth_lcu_detail(_m5(gameDuration=raw, gameEndTimestamp=1), "P1")
    assert out["gameDuration"] == 0


@pytest.mark.parametrize("m5", [None, [], "x", {"info": []}, {"info": "x"}, {"info": {"participants": {"a": 1}}}])
def test_synth_junk_envelope_never_raises(m5):
    out = mod._synth_lcu_detail(m5, "P1")
    assert out["participants"] == []
    assert out["participantIdentities"] == []


def test_synth_skips_non_dict_participants_and_keeps_the_rest():
    good = {"participantId": 2, "puuid": "P1", "championId": 222, "item1": 1001}
    out = mod._synth_lcu_detail(_m5(participants=["x", 7, None, good]), "P1")
    assert [p["participantId"] for p in out["participants"]] == [2]
    assert out["participants"][0]["stats"]["item1"] == 1001
    assert out["participantIdentities"] == [{"participantId": 2, "player": {"puuid": "P1"}}]


def test_synth_good_payload_unchanged_shape():
    p = {"participantId": 1, "puuid": "P1", "championId": 222, "teamId": 100, "kills": 3, "win": True}
    out = mod._synth_lcu_detail(
        _m5(participants=[p], gameCreation=1_700_000_000_000, gameDuration=1800,
            gameEndTimestamp=1_700_000_001_800, gameMode="CLASSIC", queueId=420, mapId=11),
        "P1",
    )
    assert out["gameId"] == 5
    assert out["gameCreation"] == 1_700_000_000_000
    assert out["gameDuration"] == 1800
    assert (out["gameMode"], out["queueId"], out["mapId"]) == ("CLASSIC", 420, 11)
    assert out["participants"][0]["stats"]["kills"] == 3
    assert out["participants"][0]["stats"]["win"] is True
    assert out["_source"] == "match_v5_recovery_item211"


# --- S144-T-2321: gameDuration unit follows gameEndTimestamp (Riot's rule) --


def test_duration_seconds_when_game_end_timestamp_present():
    out = mod._synth_lcu_detail(_m5(gameDuration=1800, gameEndTimestamp=1), "P1")
    assert out["gameDuration"] == 1800


def test_duration_short_legacy_milliseconds_without_game_end_timestamp():
    # A pre-11.20 payload carries milliseconds and no gameEndTimestamp; a
    # 95 s game is 95_000 ms, which the > 100_000 heuristic read as 26 hours.
    out = mod._synth_lcu_detail(_m5(gameDuration=95_000), "P1")
    assert out["gameDuration"] == 95


def test_duration_long_legacy_milliseconds_without_game_end_timestamp():
    out = mod._synth_lcu_detail(_m5(gameDuration=1_800_000), "P1")
    assert out["gameDuration"] == 1800


def test_duration_modern_seconds_never_divided():
    # With gameEndTimestamp the value is seconds whatever its size.
    out = mod._synth_lcu_detail(_m5(gameDuration=100_001, gameEndTimestamp=1), "P1")
    assert out["gameDuration"] == 100_001


# --- S144-T-2322: candidate filters never raise on a junk detail ------------


@pytest.mark.parametrize(
    "detail",
    [
        [], "x", 7, {"info": []}, {"info": "x"}, {"info": {"participants": {"puuid": "P1"}}},
        {"info": {"participants": ["x", None, 3]}},
        {"info": {"participants": [{"puuid": "P1", "championName": 42}]}},
        {"info": {"participants": [{"puuid": "P1", "championName": ["Jinx"]}]}},
    ],
)
def test_find_by_champion_skips_junk_detail(detail):
    good = {"info": {"participants": [{"puuid": "P1", "championName": "Jinx"}]}}
    table = {"BAD": detail, "GOOD": good}
    assert mod.find_by_champion(["BAD", "GOOD"], "P1", "Jinx", table.get) == ("GOOD", good)


@pytest.mark.parametrize(
    "detail",
    [
        [], "x", 7, {"info": []}, {"info": {"participants": "P1"}},
        {"info": {"participants": [None, "x"]}},
        {"info": {"participants": [{"puuid": "P1", "championName": 42}]}},
    ],
)
def test_verify_participant_junk_is_none(detail):
    assert mod.verify_participant(detail, "P1") is None


@pytest.mark.parametrize("champion", ["", "  ", None])
def test_find_by_champion_empty_champion_never_matches_a_nameless_participant(champion):
    # An empty db.champion used to equal a participant's missing championName
    # ("" == ""), so the first candidate the puuid played was posted blind.
    nameless = {"info": {"participants": [{"puuid": "P1"}]}}
    assert mod.find_by_champion(["G"], "P1", champion, {"G": nameless}.get) is None


def test_verify_participant_nameless_participant_is_none():
    assert mod.verify_participant({"info": {"participants": [{"puuid": "P1"}]}}, "P1") is None


def test_find_by_champion_junk_champion_argument_matches_nothing():
    good = {"info": {"participants": [{"puuid": "P1", "championName": "Jinx"}]}}
    assert mod.find_by_champion(["G"], "P1", 42, {"G": good}.get) is None


# --- S144-T-2323: the ingest POST never raises and its body is bounded -----


class _Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def test_post_ingest_ok(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Resp(b'{"ok": true}'))
    assert mod._post_ingest("P1", {"gameId": 1}, "https://127.0.0.1:8888") == (200, '{"ok": true}')


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError(ConnectionRefusedError(10061, "refused")),
        ConnectionResetError(10054, "reset"),
        TimeoutError("timed out"),
        OSError("boom"),
    ],
)
def test_post_ingest_unreachable_dashboard_is_status_zero(monkeypatch, exc):
    def _raise(*a, **k):
        raise exc

    monkeypatch.setattr(urllib.request, "urlopen", _raise)
    status, body = mod._post_ingest("P1", {"gameId": 1}, "https://127.0.0.1:8888")
    assert status == 0
    assert "unreachable" in body
    assert type(exc).__name__ in body


def test_post_ingest_http_error_non_utf8_body_is_replaced(monkeypatch):
    def _raise(*a, **k):
        raise urllib.error.HTTPError("u", 400, "Bad", {}, io.BytesIO(b"\xff\xfe bad"))

    monkeypatch.setattr(urllib.request, "urlopen", _raise)
    status, body = mod._post_ingest("P1", {"gameId": 1}, "https://127.0.0.1:8888")
    assert status == 400
    assert "bad" in body


def test_post_ingest_body_is_capped(monkeypatch):
    big = b"a" * (mod._BODY_CAP * 4)
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Resp(big))
    status, body = mod._post_ingest("P1", {"gameId": 1}, "https://127.0.0.1:8888")
    assert status == 200
    assert body == "a" * mod._BODY_CAP + " ...[truncated]"


def test_bounded_text_cuts_at_the_cap():
    assert mod._bounded_text(b"b" * (mod._BODY_CAP + 50)) == "b" * mod._BODY_CAP + " ...[truncated]"
    assert mod._bounded_text(b"ok") == "ok"


def test_post_ingest_success_body_non_utf8_never_raises(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Resp(b"\xff\xfe"))
    status, _body = mod._post_ingest("P1", {"gameId": 1}, "https://127.0.0.1:8888")
    assert status == 200


# --- S144-T-2324: argument validation at the CLI boundary -------------------


def _parse(*extra):
    return mod.build_parser().parse_args(["--row-id", "1", "--riot-name", "x", "--riot-tag", "y", *extra])


@pytest.mark.parametrize(
    "bad",
    [
        "file:///etc/passwd", "http://127.0.0.1:8888", "https://", "127.0.0.1:8888",
        "https://user:pw@127.0.0.1:8888", "https://127.0.0.1:8888/x?y=1", "https://127.0.0.1:8888#f",  # rc-credential-scan: allow-fixture
        "ftp://127.0.0.1",
    ],
)
def test_parser_refuses_a_junk_dashboard(bad):
    with pytest.raises(SystemExit):
        _parse("--dashboard", bad)


def test_parser_dashboard_trailing_slash_is_stripped():
    assert _parse("--dashboard", "https://127.0.0.1:8888/").dashboard == "https://127.0.0.1:8888"
    assert _parse().dashboard == "https://127.0.0.1:8888"


@pytest.mark.parametrize("bad", ["0", "-5", "100000", "x", "1.5"])
def test_parser_refuses_a_junk_window(bad):
    with pytest.raises(SystemExit):
        _parse("--window-min", bad)


def test_parser_window_default_and_bounds():
    assert _parse().window_min == 30
    assert _parse("--window-min", "1").window_min == 1
    assert _parse("--window-min", str(mod._WINDOW_MAX_MIN)).window_min == mod._WINDOW_MAX_MIN


def test_window_type_is_an_argparse_error():
    with pytest.raises(argparse.ArgumentTypeError):
        mod._window_minutes("0")


def _install_fake_riot(monkeypatch, acct):
    import types

    fake = types.ModuleType("core.riot_api")
    fake.get_account_by_riot_id = lambda name, tag: acct
    fake.get_recent_matches = lambda *a, **k: None
    fake.get_match = lambda mid: None
    monkeypatch.setitem(sys.modules, "core.riot_api", fake)


@pytest.mark.parametrize("acct", [None, {}, {"puuid": 123}, {"puuid": ""}, {"puuid": ["P1"]}, ["P1"]])
def test_main_junk_account_lookup_is_a_message(monkeypatch, tmp_path, acct):
    db = _make_db(tmp_path / "m.db", [(1, "2026-01-02 03:04:05", "SR", "Jinx")])
    _install_fake_riot(monkeypatch, acct)
    monkeypatch.setattr(sys, "argv", ["x", "--row-id", "1", "--riot-name", "n", "--riot-tag", "t", "--db", str(db)])
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert "account lookup failed" in str(exc.value.code)


def test_main_unreachable_dashboard_exits_one(monkeypatch, tmp_path, capsys):
    import types

    db = _make_db(tmp_path / "m.db", [(1, "2026-01-02 03:04:05", "SR", "Jinx")])
    detail = {"info": {"gameId": 9, "participants": [{"participantId": 1, "puuid": "P1", "championName": "Jinx"}]}}
    fake = types.ModuleType("core.riot_api")
    fake.get_account_by_riot_id = lambda name, tag: {"puuid": "P1"}
    fake.get_recent_matches = lambda *a, **k: None
    fake.get_match = lambda mid: detail
    monkeypatch.setitem(sys.modules, "core.riot_api", fake)

    def _raise(*a, **k):
        raise urllib.error.URLError(ConnectionRefusedError(10061, "refused"))

    monkeypatch.setattr(urllib.request, "urlopen", _raise)
    monkeypatch.setattr(sys, "argv", [
        "x", "--row-id", "1", "--riot-name", "n", "--riot-tag", "t", "--db", str(db), "--match-id", "NA1_1",
    ])
    assert mod.main() == 1
    assert "unreachable" in capsys.readouterr().out
