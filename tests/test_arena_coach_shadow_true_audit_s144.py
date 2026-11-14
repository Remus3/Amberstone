"""s144 true-audit of core/arena_coach_shadow.py (S144-T-1601..1606).

The Arena deterministic-vs-Haiku shadow writer runs on every /api/state build
of a live Arena game (dashboard/_deterministic_coaching.py
``shadow_log_arena_coach``). Its hardened siblings (core/hz_build_shadow.py,
core/macro_response_shadow.py, core/anvil_shadow.py) already carry the family
contract this file pins for the Arena writer:

* S144-T-1601 one writer at a time: the dedup check, the append and the dedup
  update are one step under ``_LOCK``, so two concurrent /api/state builders
  cannot both write the same tick.
* S144-T-1602 strict JSON: a NaN / Infinity anywhere is never written as the
  non-standard ``NaN`` token; a junk ``round_label`` is normalised.
* S144-T-1603 the shadow-only focus_board column never drops the row: an
  unserialisable or non-finite value in the adapter's answer becomes an
  ``error`` status in the column and the deterministic-vs-Haiku sample lands.
* S144-T-1604 a torn tail (a crash mid-append) is terminated before the next
  row, so it never swallows the new row.
* S144-T-1605 a failing write WARNs (once per interval), never only DEBUG, and
  does not advance the dedup.
* S144-T-1606 caps: text columns, champion, enemy_comp and choices are capped
  so one junk artifact field cannot write a multi-megabyte row.
"""
from __future__ import annotations

import json
import logging
import threading
import time

import pytest

from core import arena_coach_shadow as shadow
from core import focus_board_live as fbl

_NOW = "2026-11-14T00:00:00+00:00"

_DET = {
    "action": "FIGHT",
    "round_strategy": "Kite the pillar.",
    "fight_rule": "",
    "augment_advice": "",
    "anvil_advice": "",
    "target_priority": "Kill Zed first - squishy threat",
    "risk": "",
    "choices": [{"key": "A", "label": "Fight", "source_tag": "arena_rule"}],
}
_LIVE = {"action": "POKE", "choices": []}
_LC = {"champion": "Jinx", "enemy_team": ["Zed", "Lulu"]}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    shadow._LAST_SIG.clear()
    shadow._LAST_FB_STATUS.clear()
    getattr(shadow, "_WARN_AT", {}).clear()
    monkeypatch.setattr(fbl, "enabled", lambda: False)
    monkeypatch.setattr(fbl, "prefetch", lambda lc, mk: None)
    yield
    shadow._LAST_SIG.clear()
    shadow._LAST_FB_STATUS.clear()
    getattr(shadow, "_WARN_AT", {}).clear()


def _rows(path):
    return [json.loads(line) for line in
            path.read_bytes().decode("utf-8").split("\n") if line]


def _strict_rows(path):
    """Parse every row as STRICT JSON (NaN / Infinity refused)."""
    def _bad(token):
        raise ValueError(f"non-strict JSON token {token}")
    return [json.loads(line, parse_constant=_bad) for line in
            path.read_bytes().decode("utf-8").split("\n") if line]


def _log(target, **kw):
    kw.setdefault("round_label", 1)
    kw.setdefault("now_iso", _NOW)
    det = kw.pop("det", _DET)
    live = kw.pop("live", _LIVE)
    lc = kw.pop("lc", _LC)
    return shadow.log_arena_coach(det, live, lc, "arena", path=target, **kw)


# ---- S144-T-1601: one writer at a time ------------------------------------

def test_two_concurrent_builders_write_one_row_for_one_tick(tmp_path,
                                                            monkeypatch):
    target = tmp_path / "s.jsonl"
    real = shadow._safe_focus_board_column

    def _slow(det, lc, mk):
        time.sleep(0.3)  # widen the dedup-check-to-write window
        return real(det, lc, mk)

    monkeypatch.setattr(shadow, "_safe_focus_board_column", _slow)
    results = []
    threads = [threading.Thread(target=lambda: results.append(_log(target)))
               for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(_rows(target)) == 1
    assert sum(r is not None for r in results) == 1


def test_lock_is_a_module_lock():
    assert isinstance(shadow._LOCK, type(threading.Lock()))


# ---- S144-T-1602: strict JSON ---------------------------------------------

def test_nan_inside_choices_is_never_written_as_nan_token(tmp_path, caplog):
    target = tmp_path / "s.jsonl"
    det = dict(_DET, choices=[{"key": "A", "score": float("nan")}])
    with caplog.at_level(logging.WARNING, logger="rc.arena_coach_shadow"):
        rec = _log(target, det=det)
    assert rec is None
    assert not target.exists() or _strict_rows(target) == []
    assert any("refused" in r.getMessage() for r in caplog.records)
    # The dedup did not advance: a clean tick for the same state still lands.
    assert _log(target) is not None
    assert len(_strict_rows(target)) == 1


@pytest.mark.parametrize("junk", [float("nan"), float("inf"), True,
                                  {"r": 1}, [1, 2], b"3", object()])
def test_junk_round_label_is_normalised_and_the_row_lands(tmp_path, junk):
    target = tmp_path / "s.jsonl"
    rec = _log(target, round_label=junk)
    assert rec is not None
    row = _strict_rows(target)[-1]
    assert row["round"] is None


@pytest.mark.parametrize("good", [0, 3, "Round 4", 2.5, None])
def test_valid_round_label_is_recorded_verbatim(tmp_path, good):
    target = tmp_path / "s.jsonl"
    assert _log(target, round_label=good) is not None
    assert _strict_rows(target)[-1]["round"] == good


def test_long_round_label_is_capped(tmp_path):
    target = tmp_path / "s.jsonl"
    assert _log(target, round_label="r" * 50000) is not None
    assert len(_strict_rows(target)[-1]["round"]) == shadow._MAX_TEXT


def test_return_value_is_the_written_row_not_the_caller_objects(tmp_path):
    target = tmp_path / "s.jsonl"
    det = dict(_DET, choices=[{"key": "A", "pair": (1, 2)}])
    rec = _log(target, det=det)
    assert rec == _strict_rows(target)[-1]
    assert rec["deterministic"]["choices"] is not det["choices"]
    # The row as written: a tuple reads back as a list, and the entry is a
    # copy, so a caller mutating its block never edits the returned row.
    assert rec["deterministic"]["choices"][0]["pair"] == [1, 2]
    assert rec["deterministic"]["choices"][0] is not det["choices"][0]


# ---- S144-T-1603: the focus_board column never drops the row --------------

@pytest.mark.parametrize("bad", [{1, 2}, object(), float("nan"),
                                 float("-inf")])
def test_unserialisable_board_value_keeps_the_row(tmp_path, monkeypatch, bad):
    target = tmp_path / "s.jsonl"
    monkeypatch.setattr(fbl, "enabled", lambda: True)
    monkeypatch.setattr(
        fbl, "board_for_lc",
        lambda lc, mk, background=True: {"status": "ok", "junk": bad,
                                         "kill_order": ["Zed"],
                                         "top_kill": {"champion_name": "Zed"}})
    rec = _log(target)
    assert rec is not None
    row = _strict_rows(target)[-1]
    assert row["deterministic"]["action"] == "FIGHT"
    assert row["focus_board"]["status"] == "error"
    assert "junk" not in row["focus_board"]
    assert row["focus_board"]["notes"]


def test_serialisable_board_column_is_kept_whole(tmp_path, monkeypatch):
    target = tmp_path / "s.jsonl"
    monkeypatch.setattr(fbl, "enabled", lambda: True)
    monkeypatch.setattr(
        fbl, "board_for_lc",
        lambda lc, mk, background=True: {"status": "ok", "score": 1.5,
                                         "kill_order": ["Zed"],
                                         "top_kill": {"champion_name": "Zed"}})
    assert _log(target) is not None
    fb = _strict_rows(target)[-1]["focus_board"]
    assert fb["status"] == "ok" and fb["score"] == 1.5 and fb["agree"] is True


# ---- S144-T-1604: torn tail -----------------------------------------------

def test_torn_tail_is_terminated_before_the_new_row(tmp_path):
    target = tmp_path / "s.jsonl"
    target.write_bytes(b'{"ts": "torn')
    assert _log(target) is not None
    lines = target.read_bytes().split(b"\n")
    assert lines[0] == b'{"ts": "torn'
    assert json.loads(lines[1])["champ"] == "Jinx"
    assert target.read_bytes().endswith(b"\n")


def test_rows_are_lf_only_bytes(tmp_path):
    target = tmp_path / "s.jsonl"
    assert _log(target) is not None
    assert _log(target, round_label=2) is not None
    data = target.read_bytes()
    assert b"\r" not in data and data.count(b"\n") == 2


# ---- S144-T-1605: a failing write is visible ------------------------------

def test_failing_write_warns_once_and_keeps_dedup_open(tmp_path, caplog):
    target = tmp_path / "is_a_dir"
    target.mkdir()
    with caplog.at_level(logging.DEBUG, logger="rc.arena_coach_shadow"):
        assert _log(target) is None
        assert _log(target) is None
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    assert "write failed" in warns[0].getMessage()
    assert str(target) not in shadow._LAST_SIG


def test_warn_interval_elapsed_warns_again(tmp_path, caplog, monkeypatch):
    target = tmp_path / "is_a_dir"
    target.mkdir()
    clock = [100.0]
    monkeypatch.setattr(shadow, "_now", lambda: clock[0])
    with caplog.at_level(logging.WARNING, logger="rc.arena_coach_shadow"):
        _log(target)
        clock[0] += shadow._WARN_INTERVAL_S + 1
        _log(target)
    assert len([r for r in caplog.records
                if r.levelno == logging.WARNING]) == 2


# ---- S144-T-1606: caps ----------------------------------------------------

def test_text_columns_and_champion_are_capped(tmp_path):
    target = tmp_path / "s.jsonl"
    det = dict(_DET, round_strategy="x" * 50000)
    lc = {"champion": "J" * 50000, "enemy_team": ["Zed"]}
    assert _log(target, det=det, lc=lc) is not None
    row = _strict_rows(target)[-1]
    assert len(row["deterministic"]["round_strategy"]) == shadow._MAX_TEXT
    assert len(row["champ"]) == shadow._MAX_TEXT


def test_enemy_comp_and_choices_are_capped(tmp_path):
    target = tmp_path / "s.jsonl"
    det = dict(_DET, choices=[{"key": str(i)} for i in range(500)])
    lc = {"champion": "Jinx", "enemy_team": ["E" * 9000] * 500}
    assert _log(target, det=det, lc=lc) is not None
    row = _strict_rows(target)[-1]
    assert len(row["enemy_comp"]) == shadow._MAX_ENEMIES
    assert all(len(e) <= shadow._MAX_TEXT for e in row["enemy_comp"])
    assert len(row["deterministic"]["choices"]) == shadow._MAX_CHOICES


def test_enemy_entry_whose_str_raises_is_skipped_not_row_dropping(tmp_path):
    class _Bad:
        def __str__(self):
            raise RuntimeError("boom")

    target = tmp_path / "s.jsonl"
    lc = {"champion": "Jinx", "enemy_team": ["Zed", _Bad()]}
    assert _log(target, lc=lc) is not None
    assert _strict_rows(target)[-1]["enemy_comp"] == ["Zed"]
