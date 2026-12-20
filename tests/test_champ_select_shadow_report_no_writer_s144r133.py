"""S144-R-133 - the champ-select shadow report must not ask for play that
cannot write a row, and the fixture rows in its log must be splittable.

The only caller of the shadow writer's route is the champ-select panel POST,
which is off behind ``_CS_LIVE_COACH_ENABLED`` (RM-1212). While it is off the
report's hint names that, and it reads the flag so it cannot go stale when
RM-1212 turns the POST on.

Everything here is synthetic and works in tmp_path; the one read of the tree is
the tracked panel file.
"""
from __future__ import annotations

import hashlib
import json

import pytest

from tools import champ_select_shadow_report as rep
from tools import shadow_archive_split as sas

_FLAG_LINE = "const _CS_LIVE_COACH_ENABLED = false;"
_PREDICATE = "champ-select-fixture"


def _panel(tmp_path, flag):
    """A copy of the real panel file with its flag set to ``flag``."""
    text = rep.PANEL_PATH.read_text(encoding="utf-8")
    assert text.count(_FLAG_LINE) == 1, "the flag line moved: re-anchor this test"
    out = tmp_path / f"panel_{flag}.js"
    out.write_text(text.replace(_FLAG_LINE, _FLAG_LINE.replace("false", flag)),
                   encoding="utf-8")
    return out


def _row(i=0, **kw):
    """A row in the writer's shape; the defaults are the leaked fixture's."""
    rec = {
        "ts": f"2026-09-30T00:00:{i:02d}+00:00",
        "is_aram": False, "queue_id": None, "my_champion": "Ahri",
        "my_team": [], "their_team": [], "bench": [],
        "engine_version": "1.0.0",
        "native": {"advice": "stub", "swap": "", "summoners": "", "watchout": ""},
        "deterministic": {"advice": "Stay Ahri.", "swap": "",
                          "summoners": "Flash + Barrier", "watchout": ""},
    }
    rec.update(kw)
    return rec


def _line(rec):
    return json.dumps(rec).encode("ascii") + b"\n"


def _empty_log(tmp_path):
    log = tmp_path / "log.jsonl"
    log.write_bytes(b"")
    return log


# ---- (a) the hint follows the panel's flag ----


def test_flag_off_names_the_decision_not_play(tmp_path):
    r = rep.build_report(_empty_log(tmp_path), panel_path=_panel(tmp_path, "false"))
    assert r["live_writer"] == "off"
    assert r["state"] == "awaiting_accrual"
    assert "RM-1212" in r["flip_hint"]
    assert "play" not in r["flip_hint"]


def test_flag_on_keeps_the_play_hint(tmp_path):
    r = rep.build_report(_empty_log(tmp_path), panel_path=_panel(tmp_path, "true"))
    assert r["live_writer"] == "on"
    assert "play real champ-select rounds" in r["flip_hint"]
    assert "RM-1212" not in r["flip_hint"]


def test_absent_panel_reads_unknown(tmp_path):
    r = rep.build_report(_empty_log(tmp_path), panel_path=tmp_path / "absent.js")
    assert r["live_writer"] == "unknown"
    assert "UNKNOWN" in r["flip_hint"]
    assert "play" not in r["flip_hint"]


@pytest.mark.parametrize(("flag", "wanted", "unwanted"), [
    ("false", "RM-1212", "keep playing"),
    ("true", "keep playing", "RM-1212"),
])
def test_below_min_sample_follows_the_flag_too(tmp_path, flag, wanted, unwanted):
    log = tmp_path / "log.jsonl"
    log.write_bytes(_line(_row(native={"advice": "Stay Ahri."})) * 3)
    r = rep.build_report(log, panel_path=_panel(tmp_path, flag))
    assert r["state"] == "awaiting_accrual"
    assert "3/20" in r["flip_hint"]
    assert wanted in r["flip_hint"]
    assert unwanted not in r["flip_hint"]


def test_a_full_sample_is_judged_whatever_the_flag(tmp_path):
    log = tmp_path / "log.jsonl"
    log.write_bytes(_line(_row(native={"advice": "Stay Ahri."})) * 20)
    for flag in ("false", "true"):
        r = rep.build_report(log, panel_path=_panel(tmp_path, flag))
        assert r["state"] == "ready", flag


@pytest.mark.parametrize(("source", "expected"), [
    ("const _CS_LIVE_COACH_ENABLED = true;\n", "on"),
    ("  let _CS_LIVE_COACH_ENABLED=false;\n", "off"),
    ("// const _CS_LIVE_COACH_ENABLED = true;\nconst _CS_LIVE_COACH_ENABLED = false;\n",
     "off"),
    ("// const _CS_LIVE_COACH_ENABLED = true;\n", "unknown"),
    ("const _CS_LIVE_COACH_ENABLED = false || probe();\n", "unknown"),
    ("const _CS_LIVE_COACH_ENABLED = falsey;\n", "unknown"),
    ("const _CS_LIVE_COACH_ENABLED = true;\nconst _CS_LIVE_COACH_ENABLED = false;\n",
     "unknown"),
    ("", "unknown"),
])
def test_only_one_plain_declaration_is_believed(tmp_path, source, expected):
    panel = tmp_path / "panel.js"
    panel.write_text(source, encoding="utf-8")
    assert rep.live_writer_state(panel) == expected


def test_an_undecodable_panel_reads_unknown(tmp_path):
    panel = tmp_path / "panel.js"
    panel.write_bytes(b"\xff\xfe\x00const")
    assert rep.live_writer_state(panel) == "unknown"
    assert rep.live_writer_state(tmp_path) == "unknown"


def test_the_shipped_panel_is_readable():
    """If RM-1212 moves or deletes the flag, this goes red instead of the
    report quietly reading UNKNOWN for good."""
    assert rep.live_writer_state() in {"on", "off"}


# ---- (b) the fixture rows can be split out ----


def test_predicate_matches_the_fixture_rows():
    match = sas.PREDICATES[_PREDICATE]
    assert match(_line(_row()))
    assert match(_line(_row(native={"advice": ""})))


@pytest.mark.parametrize("game", [
    {"my_team": ["Ahri"]},
    {"their_team": ["Zed"]},
    {"bench": ["Lux"]},
    {"queue_id": 420},
    {"queue_id": 0},
])
def test_predicate_keeps_a_row_with_any_game_evidence(game):
    assert not sas.PREDICATES[_PREDICATE](_line(_row(**game)))


@pytest.mark.parametrize("key", ["my_team", "their_team", "bench", "queue_id"])
def test_predicate_keeps_a_row_missing_a_key(key):
    rec = _row()
    del rec[key]
    assert not sas.PREDICATES[_PREDICATE](_line(rec))


@pytest.mark.parametrize("line", [b"\n", b"NOT JSON\n", b"[1, 2]\n", b"null\n"])
def test_predicate_keeps_what_it_cannot_read(line):
    assert not sas.PREDICATES[_PREDICATE](line)


def test_split_moves_the_fixture_rows_and_keeps_the_game_row(tmp_path):
    live = tmp_path / "live.jsonl"
    archive = tmp_path / "archive.jsonl"
    game = _line(_row(1, my_team=["Ahri"], their_team=["Zed"], queue_id=420))
    live.write_bytes(_line(_row(0)) + game + _line(_row(2)))
    before = hashlib.sha256(live.read_bytes()).hexdigest()
    out = sas.archive_split(live, archive, sas.PREDICATES[_PREDICATE],
                            game_live=lambda: False)
    assert (out["rows_archived"], out["rows_kept"]) == (2, 1)
    assert out["reinterleave_sha256"] == before
    assert out["verified"] is True
    assert live.read_bytes() == game


def test_two_fixture_rows_leave_an_empty_log(tmp_path, monkeypatch, capsys):
    """The live act's shape, through the CLI: 2 archived, 0 kept, 0 rows read."""
    live = tmp_path / "live.jsonl"
    archive = tmp_path / "archive.jsonl"
    live.write_bytes(_line(_row(0)) + _line(_row(1)))
    before = hashlib.sha256(live.read_bytes()).hexdigest()
    monkeypatch.setattr(sas, "probe_game_live", lambda: False)
    assert sas.main(["--live", str(live), "--archive", str(archive),
                     "--predicate", _PREDICATE, "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["rows_archived"], out["rows_kept"]) == (2, 0)
    assert out["reinterleave_sha256"] == before
    assert rep.build_report(live)["coverage"]["total"] == 0
