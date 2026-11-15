"""s144 true-audit of core/aram_coach_shadow.py (S144-T-1656..1662).

The ARAM deterministic-vs-Haiku shadow writer runs on every /api/state build
of a live ARAM game (dashboard/_state_builder.py -> dashboard/
_deterministic_coaching.py ``shadow_log_aram_coach`` -> ``log_aram_coach``).
The live Haiku column is read from data/aram_coaching_data.json with
``json.loads``, which accepts the non-standard ``NaN`` / ``Infinity`` tokens,
so the column is untrusted. Its Arena sibling carries the family contract
(S144-T-1601..1606); this file pins it for the ARAM writer:

* S144-T-1656 one writer at a time: the dedup check, the append and the dedup
  update are one step under ``_LOCK``, so two concurrent /api/state builders
  (the dashboard is a ThreadingHTTPServer) cannot both write one tick.
* S144-T-1657 strict JSON, value by value: a NaN / Infinity, an
  unserialisable object or a non-str dict key inside a block column becomes
  null (or is dropped) IN PLACE and the row still lands - it used to write a
  bare ``NaN`` token, or lose the whole row at DEBUG. A subclass is read by its
  stored value, never through an overriding method.
* S144-T-1658 the three rule-input columns never drop the row: an int too big
  for a float (OverflowError) or a subclass whose ``__float__`` raises is null.
* S144-T-1659 rows are LF-terminated bytes and a torn tail (a crash
  mid-append) is terminated before the next row instead of swallowing it.
* S144-T-1660 a failing write WARNs (once per interval per target), never only
  DEBUG, and does not advance the dedup.
* S144-T-1661 caps: text columns, champion, mode, each enemy entry,
  enemy_comp, choices and every nested container are bounded, and an enemy
  entry whose truth test or str() raises is skipped, not row-dropping.
* S144-T-1662 the return value is the row as written (decoded back), never
  the caller's objects.
"""
from __future__ import annotations

import json
import logging
import threading
import time

import pytest

from core import aram_coach_shadow as shadow

_NOW = "2026-11-14T00:00:00+00:00"

_DET = {
    "action": "POKE",
    "fight_rule": "Hold the bush.",
    "risk": "",
    "reset_item": "",
    "item_build": "Kraken Slayer",
    "item_build_reasons": {"Kraken Slayer": "vs tanks"},
    "choices": [{"key": "A", "label": "Poke"}, {"key": "B", "label": "Hold"}],
    "item_extra": "",
    "objective": "",
}
_LIVE = {"action": "ALL-IN", "choices": []}
_LC = {"champion": "Jinx", "enemy_team": ["Zed", "Lulu"], "hp": 500.0,
       "hp_max": 1000.0}


@pytest.fixture(autouse=True)
def _clean():
    shadow._LAST_SIG.clear()
    getattr(shadow, "_WARN_AT", {}).clear()
    yield
    shadow._LAST_SIG.clear()
    getattr(shadow, "_WARN_AT", {}).clear()


def _strict_rows(path):
    """Parse every row as STRICT JSON (NaN / Infinity refused)."""
    def _bad(token):
        raise ValueError(f"non-strict JSON token {token}")
    return [json.loads(line, parse_constant=_bad) for line in
            path.read_bytes().decode("utf-8").split("\n") if line]


def _log(target, **kw):
    kw.setdefault("now_iso", _NOW)
    det = kw.pop("det", _DET)
    live = kw.pop("live", _LIVE)
    lc = kw.pop("lc", _LC)
    mode = kw.pop("mode", "aram")
    return shadow.log_aram_coach(det, live, lc, mode, path=target, **kw)


# ---- S144-T-1656: one writer at a time ------------------------------------

def test_two_concurrent_builders_write_one_row_for_one_tick(tmp_path,
                                                            monkeypatch):
    target = tmp_path / "s.jsonl"
    real = shadow._lc_hp_pct

    def _slow(lc):
        time.sleep(0.3)  # widen the dedup-check-to-write window
        return real(lc)

    monkeypatch.setattr(shadow, "_lc_hp_pct", _slow)
    results = []
    threads = [threading.Thread(target=lambda: results.append(_log(target)))
               for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(_strict_rows(target)) == 1
    assert sum(r is not None for r in results) == 1


def test_lock_is_a_module_lock():
    assert isinstance(shadow._LOCK, type(threading.Lock()))


# ---- S144-T-1657: strict JSON, value by value -----------------------------

@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_in_a_text_column_is_null_and_the_row_lands(tmp_path, bad):
    target = tmp_path / "s.jsonl"
    rec = _log(target, live={"action": bad, "objective": "Push mid."})
    assert rec is not None
    (row,) = _strict_rows(target)
    assert row["live_haiku"]["action"] is None
    assert row["live_haiku"]["objective"] == "Push mid."


def test_non_finite_nested_in_reasons_and_choices_is_null(tmp_path):
    target = tmp_path / "s.jsonl"
    live = {"item_build_reasons": {"Kraken": float("nan"), "Shiv": "ok"},
            "choices": [{"key": "A", "score": float("inf")}]}
    assert _log(target, live=live) is not None
    (row,) = _strict_rows(target)
    assert row["live_haiku"]["item_build_reasons"] == {"Kraken": None,
                                                       "Shiv": "ok"}
    assert row["live_haiku"]["choices"] == [{"key": "A", "score": None}]


@pytest.mark.parametrize("bad", [{1, 2}, object(), b"bytes", 1 + 2j])
def test_unserialisable_value_is_null_not_a_lost_row(tmp_path, bad):
    target = tmp_path / "s.jsonl"
    rec = _log(target, live={"objective": bad, "action": "HOLD"})
    assert rec is not None
    (row,) = _strict_rows(target)
    assert row["live_haiku"]["objective"] is None
    assert row["live_haiku"]["action"] == "HOLD"


def test_non_str_dict_key_is_dropped_not_a_lost_row(tmp_path):
    target = tmp_path / "s.jsonl"
    live = {"item_build_reasons": {("a", "b"): "x", 3: "y", "Shiv": "ok"}}
    assert _log(target, live=live) is not None
    (row,) = _strict_rows(target)
    assert row["live_haiku"]["item_build_reasons"] == {"Shiv": "ok"}


def test_huge_int_in_a_block_column_is_null(tmp_path):
    target = tmp_path / "s.jsonl"
    assert _log(target, live={"objective": 10 ** 400}) is not None
    (row,) = _strict_rows(target)
    assert row["live_haiku"]["objective"] is None


def test_subclasses_are_read_by_their_stored_value(tmp_path):
    class Dodgy(dict):
        def items(self):
            raise RuntimeError("boom")

        def __iter__(self):
            raise RuntimeError("boom")

    class DodgyList(list):
        def __iter__(self):
            raise RuntimeError("boom")

    class DodgyStr(str):
        __slots__ = ()

        def __str__(self):
            raise RuntimeError("boom")

    target = tmp_path / "s.jsonl"
    live = {"item_build_reasons": Dodgy({"Kraken": "why"}),
            "choices": DodgyList([{"key": "A"}]),
            "objective": DodgyStr("Push.")}
    assert _log(target, live=live) is not None
    (row,) = _strict_rows(target)
    assert row["live_haiku"]["item_build_reasons"] == {"Kraken": "why"}
    assert row["live_haiku"]["choices"] == [{"key": "A"}]
    assert row["live_haiku"]["objective"] == "Push."


def test_block_and_lc_dict_subclasses_are_read_by_stored_value(tmp_path):
    class NoGet(dict):
        def get(self, *_a, **_k):
            raise RuntimeError("boom")

    target = tmp_path / "s.jsonl"
    rec = _log(target, live=NoGet({"action": "HOLD"}), lc=NoGet(_LC))
    assert rec is not None
    (row,) = _strict_rows(target)
    assert row["live_haiku"]["action"] == "HOLD"
    assert row["champ"] == "Jinx"
    assert row["enemy_comp"] == ["Zed", "Lulu"]
    assert row["lc_hp_pct"] == 50.0


def test_valid_non_str_text_column_value_is_kept(tmp_path):
    # Characterization: a non-str, non-None value in a text column was always
    # recorded verbatim (the operator eyeballs what Haiku really wrote).
    target = tmp_path / "s.jsonl"
    live = {"item_build": ["Kraken", "Shiv"], "risk": 3, "objective": None}
    assert _log(target, live=live) is not None
    (row,) = _strict_rows(target)
    assert row["live_haiku"]["item_build"] == ["Kraken", "Shiv"]
    assert row["live_haiku"]["risk"] == 3
    assert row["live_haiku"]["objective"] == ""


# ---- S144-T-1658: rule-input columns never drop the row -------------------

def test_huge_int_rule_input_is_null_not_a_lost_row(tmp_path):
    target = tmp_path / "s.jsonl"
    rec = _log(target, hp_pct=10 ** 400, wave_pct=50, low_enemy_count=10 ** 400)
    assert rec is not None
    (row,) = _strict_rows(target)
    assert row["hp_pct"] is None
    assert row["wave_pct"] == 50.0
    assert row["low_enemy_count"] is None


def test_huge_int_liveclient_hp_is_null_not_a_lost_row(tmp_path):
    target = tmp_path / "s.jsonl"
    lc = {**_LC, "hp": 10 ** 400}
    assert _log(target, lc=lc) is not None
    (row,) = _strict_rows(target)
    assert row["lc_hp_pct"] is None


def test_number_subclass_is_read_by_value(tmp_path):
    class F(float):
        def __float__(self):
            raise RuntimeError("boom")

    class IntSub(int):
        def __float__(self):
            raise RuntimeError("boom")

        def __index__(self):
            raise RuntimeError("boom")

    target = tmp_path / "s.jsonl"
    assert _log(target, hp_pct=F(42.5), low_enemy_count=IntSub(2)) is not None
    (row,) = _strict_rows(target)
    assert row["hp_pct"] == 42.5
    assert row["low_enemy_count"] == 2


# ---- S144-T-1659: LF bytes, torn tail -------------------------------------

def test_torn_tail_is_terminated_before_the_new_row(tmp_path):
    target = tmp_path / "s.jsonl"
    target.write_bytes(b'{"ts": "old", "champ": "Ze')
    assert _log(target) is not None
    lines = target.read_bytes().split(b"\n")
    assert lines[0] == b'{"ts": "old", "champ": "Ze'
    assert json.loads(lines[1])["champ"] == "Jinx"
    assert lines[2] == b""


def test_rows_are_lf_only_bytes(tmp_path):
    target = tmp_path / "s.jsonl"
    _log(target)
    _log(target, det={**_DET, "action": "HOLD"})
    data = target.read_bytes()
    assert b"\r" not in data
    assert data.count(b"\n") == 2 and data.endswith(b"\n")


# ---- S144-T-1660: a failing write is visible and keeps the dedup open -----

def test_failing_write_warns_once_and_keeps_dedup_open(tmp_path, caplog):
    target = tmp_path / "s.jsonl"
    target.mkdir()  # a directory at the target: every append fails
    with caplog.at_level(logging.DEBUG, logger="rc.aram_coach_shadow"):
        assert _log(target) is None
        assert _log(target) is None
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    assert str(target) not in shadow._LAST_SIG


def test_warn_interval_elapsed_warns_again(tmp_path, caplog, monkeypatch):
    target = tmp_path / "s.jsonl"
    target.mkdir()
    clock = [1000.0]
    monkeypatch.setattr(shadow, "_now", lambda: clock[0])
    with caplog.at_level(logging.WARNING, logger="rc.aram_coach_shadow"):
        _log(target)
        clock[0] += shadow._WARN_INTERVAL_S + 1
        _log(target)
    assert len([r for r in caplog.records
                if r.levelno == logging.WARNING]) == 2


def test_write_recovers_after_failure(tmp_path):
    target = tmp_path / "s.jsonl"
    target.mkdir()
    assert _log(target) is None
    target.rmdir()
    assert _log(target) is not None
    assert len(_strict_rows(target)) == 1


# ---- S144-T-1661: caps ----------------------------------------------------

def test_text_columns_champion_and_mode_are_capped(tmp_path):
    target = tmp_path / "s.jsonl"
    big = "x" * 100_000
    lc = {**_LC, "champion": "J" + big}
    assert _log(target, lc=lc, live={"objective": big}, mode="aram" + big)
    (row,) = _strict_rows(target)
    cap = shadow._MAX_TEXT
    assert len(row["champ"]) == cap
    assert len(row["mode"]) == cap
    assert len(row["live_haiku"]["objective"]) == cap
    assert len(target.read_bytes()) < 10 * cap


def test_enemy_comp_and_choices_are_capped(tmp_path):
    target = tmp_path / "s.jsonl"
    lc = {**_LC, "enemy_team": ["E" * 50_000] * 500}
    live = {"choices": [{"key": "A"}] * 500}
    assert _log(target, lc=lc, live=live)
    (row,) = _strict_rows(target)
    assert len(row["enemy_comp"]) == shadow._MAX_ENEMIES
    assert all(len(e) == shadow._MAX_TEXT for e in row["enemy_comp"])
    assert len(row["live_haiku"]["choices"]) == shadow._MAX_CHOICES


def test_nested_containers_are_bounded(tmp_path):
    target = tmp_path / "s.jsonl"
    deep: object = "leaf"
    for _ in range(200):
        deep = [deep]
    wide = {f"k{i}": "v" * 10 for i in range(5000)}
    live = {"item_build": deep, "item_build_reasons": wide}
    assert _log(target, live=live)
    (row,) = _strict_rows(target)
    assert len(row["live_haiku"]["item_build_reasons"]) == shadow._MAX_ITEMS
    depth, node = 0, row["live_haiku"]["item_build"]
    while isinstance(node, list) and node:
        depth += 1
        node = node[0]
    assert depth <= shadow._MAX_DEPTH


def test_enemy_entry_whose_truth_or_str_raises_is_skipped(tmp_path):
    class BadBool:
        def __bool__(self):
            raise RuntimeError("boom")

    class BadStr:
        def __str__(self):
            raise RuntimeError("boom")

    target = tmp_path / "s.jsonl"
    lc = {**_LC, "enemy_team": ["Zed", BadBool(), BadStr(), "Lulu"]}
    assert _log(target, lc=lc) is not None
    (row,) = _strict_rows(target)
    assert row["enemy_comp"] == ["Zed", "Lulu"]


# ---- S144-T-1662: return value is the written row -------------------------

def test_return_value_is_the_written_row_not_the_caller_objects(tmp_path):
    target = tmp_path / "s.jsonl"
    det = json.loads(json.dumps(_DET))
    rec = _log(target, det=det)
    (row,) = _strict_rows(target)
    assert rec == row
    assert rec["deterministic"]["choices"] is not det["choices"]
    assert rec["deterministic"]["item_build_reasons"] is not det[
        "item_build_reasons"]
    rec["deterministic"]["choices"].append("mutated")
    assert det["choices"] == _DET["choices"]
