"""True-audit s144 cycle 426 - core/replay_narrative_shadow.py.

core.replay_narrative_shadow is the do-not-flip-blind corpus writer for the
deterministic replay narrative (core.precomputed_replay_narrative). It is the
last shadow writer the RM-1382 sibling sweep named as still open. One test
(or group) per finding, measured against the pre-fix file at 8ee9f0448:

  F1 (S144-T-1482) a torn last line (crash mid-write) glued the next row onto
     it, so ONE crash cost two rows.
  F2 (S144-T-1483) the writer re-read the whole file as strict UTF-8 before
     every append, so ONE undecodable byte anywhere in the corpus made every
     later write fail (returned None) until the file was hand-repaired.
  F3 (S144-T-1484) a NaN / inf in the narrative was written as a bare NaN /
     Infinity token that strict JSON readers reject.
  F4 (S144-T-1485) one unserialisable value (a set, an object) anywhere in
     the narrative or native dict lost the WHOLE row; the returned record also
     aliased the caller's containers.
  F5 (S144-T-1486) wrong-typed fields were written raw (a dict summary, a str
     key_moments, a list grade) and ok was bool(), so "false" read True.
  F6 (S144-T-1487) match_id was not normalised: a blank-but-whitespace id was
     written, and " NA1_9 " and "NA1_9" were two different matches.
  F7 (S144-T-1488) read-modify-write with no lock: concurrent writers of
     DISTINCT matches lost rows (measured: 5 threads, 1 row kept), and the
     whole corpus was re-read and re-written on every append.
  F8 (S144-T-1489) failures were logged at DEBUG only (a silent empty corpus).
  F9 the docstring said "at most one record per target" for a re-coached
     match; the dedup is consecutive (pinned here, docstring corrected).
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

import pytest

from core import replay_narrative_shadow as rns

_NOW = "2026-11-14T00:00:00+00:00"


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    monkeypatch.setattr(rns, "_LAST_SIG", {})
    monkeypatch.setattr(rns, "_WARNED", set(), raising=False)


def _narr(**over):
    d = {
        "ok": True,
        "summary": "Lux (MID) WIN in 30 min.",
        "key_moments": [{"clock": "25:00", "impact": 85.0, "text": "Baron"}],
        "lessons": ["Good vision score."],
        "grade": {"role": "MID", "total_score": 64.0, "components": {"kda": 12.0}},
    }
    d.update(over)
    return d


def _strict_rows(p: Path) -> list[dict]:
    """Every line parsed as STRICT JSON (a NaN / Infinity token raises)."""
    def _refuse(tok):
        raise ValueError(f"non-strict token {tok}")
    return [json.loads(ln, parse_constant=_refuse)
            for ln in p.read_bytes().decode("ascii").split("\n") if ln]


def _log(match_id, narrative=None, **kw):
    kw.setdefault("now_iso", _NOW)
    return rns.log_replay_narrative(match_id, narrative, **kw)


# --- F1 ---------------------------------------------------------------------

def test_f1_torn_last_line_does_not_swallow_the_next_record(tmp_path):
    target = tmp_path / "s.jsonl"
    target.write_bytes(b'{"ts": "x", "match_id": "OLD"')  # crash mid-write
    assert _log("NA1_1", _narr(), path=target) is not None
    lines = target.read_bytes().split(b"\n")
    assert lines[0] == b'{"ts": "x", "match_id": "OLD"'
    assert json.loads(lines[1])["match_id"] == "NA1_1"


def test_f1_rows_are_lf_terminated_ascii_bytes(tmp_path):
    target = tmp_path / "s.jsonl"
    accented = "Kai'Sa " + chr(0xE9) + " win"
    _log("NA1_1", _narr(summary=accented), path=target)
    raw = target.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    raw.decode("ascii")
    assert json.loads(raw)["summary"] == accented


# --- F2 ---------------------------------------------------------------------

def test_f2_one_undecodable_byte_does_not_wedge_every_later_write(tmp_path):
    target = tmp_path / "s.jsonl"
    prior = b'{"match_id": "A"}\n\xff\xfe junk\n'
    target.write_bytes(prior)
    assert _log("NA1_1", _narr(), path=target) is not None
    assert _log("NA1_2", _narr(), path=target) is not None
    raw = target.read_bytes()
    assert raw.startswith(prior)  # appended, prior bytes untouched
    tail = raw[len(prior):].decode("ascii").splitlines()
    assert [json.loads(t)["match_id"] for t in tail] == ["NA1_1", "NA1_2"]


# --- F3 ---------------------------------------------------------------------

def test_f3_non_finite_numbers_are_written_as_null(tmp_path):
    target = tmp_path / "s.jsonl"
    narr = _narr(
        grade={"role": "MID", "total_score": float("nan"),
               "components": {"kda": float("inf"), "cs": 3.5}},
        key_moments=[{"clock": "1:00", "impact": float("-inf")}],
    )
    assert _log("NA1_1", narr, path=target) is not None
    (row,) = _strict_rows(target)
    assert row["grade"] == {"role": "MID", "total_score": None,
                            "components": {"kda": None, "cs": 3.5}}
    assert row["key_moments"] == [{"clock": "1:00", "impact": None}]


def test_f3_non_finite_native_value_is_null(tmp_path):
    target = tmp_path / "s.jsonl"
    _log("NA1_1", _narr(), native={"score": float("nan"), "take": "x"},
         path=target)
    (row,) = _strict_rows(target)
    assert row["native"] == {"score": None, "take": "x"}


# --- F4 ---------------------------------------------------------------------

def test_f4_unserialisable_values_do_not_lose_the_row(tmp_path):
    target = tmp_path / "s.jsonl"
    narr = _narr(lessons=["keep me", {1, 2}, object()],
                 grade={"role": "MID", "when": object()})
    rec = _log("NA1_1", narr, native={"blob": {3}}, path=target)
    assert rec is not None
    (row,) = _strict_rows(target)
    assert row["lessons"] == ["keep me", None, None]
    assert row["grade"] == {"role": "MID", "when": None}
    assert row["native"] == {"blob": None}
    assert row == rec


def test_f4_returned_record_does_not_alias_the_callers_containers(tmp_path):
    narr = _narr()
    rec = _log("NA1_1", narr, path=tmp_path / "s.jsonl")
    narr["lessons"].append("later")
    narr["grade"]["role"] = "TOP"
    assert rec["lessons"] == ["Good vision score."]
    assert rec["grade"]["role"] == "MID"


def test_f4_a_self_referencing_value_does_not_lose_the_row(tmp_path):
    target = tmp_path / "s.jsonl"
    loop: list = []
    loop.append(loop)
    assert _log("NA1_1", _narr(lessons=["a", loop]), path=target) is not None
    (row,) = _strict_rows(target)
    assert row["lessons"] == ["a", [None]]  # the cycle is cut where it closes


def test_f4_a_pathologically_deep_nest_does_not_lose_the_row(tmp_path):
    target = tmp_path / "s.jsonl"
    deep: list = []
    cur = deep
    for _ in range(5000):
        nxt: list = []
        cur.append(nxt)
        cur = nxt
    assert _log("NA1_1", _narr(grade={"role": "MID", "deep": deep}),
                path=target) is not None
    (row,) = _strict_rows(target)
    assert row["grade"]["role"] == "MID"


def test_f4_container_subclasses_are_read_by_their_stored_content(tmp_path):
    """S144-T-1490: a dict / list / tuple subclass whose items() or __iter__
    raises (or lies) is read through the base type, like the scalar branches,
    so it costs nothing instead of the whole row."""
    class _BadDict(dict):
        def items(self):
            raise RuntimeError("override")

        def __iter__(self):
            raise RuntimeError("override")

    class _BadList(list):
        def __iter__(self):
            raise RuntimeError("override")

    class _LyingTuple(tuple):
        __slots__ = ()

        def __iter__(self):
            return iter(("lie",))

    target = tmp_path / "s.jsonl"
    narr = _narr(grade=_BadDict(role="MID", inner=_BadDict(k=1)),
                 lessons=_BadList(["a", _LyingTuple(("b", "c"))]))
    assert _log("NA1_1", narr, native=_BadDict(take="x"), path=target) is not None
    (row,) = _strict_rows(target)
    assert row["grade"] == {"role": "MID", "inner": {"k": 1}}
    assert row["lessons"] == ["a", ["b", "c"]]
    assert row["native"] == {"take": "x"}


def test_f4_out_of_range_int_is_null_not_a_lost_row(tmp_path):
    target = tmp_path / "s.jsonl"
    huge = 10 ** 5000  # json.dumps cannot render this many digits
    narr = _narr(grade={"role": "MID", "a": huge, "b": -(2 ** 63) - 1,
                        "lo": -(2 ** 63), "hi": 2 ** 63 - 1})
    assert _log("NA1_1", narr, path=target) is not None
    assert _strict_rows(target)[0]["grade"] == {
        "role": "MID", "a": None, "b": None, "lo": -(2 ** 63), "hi": 2 ** 63 - 1}


def test_f4_non_str_dict_keys_are_dropped_not_fatal(tmp_path):
    target = tmp_path / "s.jsonl"
    narr = _narr(grade={1: "a", (2, 3): "b", None: "c", "role": "MID"})
    assert _log("NA1_1", narr, path=target) is not None
    assert _strict_rows(target)[0]["grade"] == {"role": "MID"}


def test_f4_subclass_values_are_read_by_value_not_through_overrides(tmp_path):
    class _Loud(str):
        __slots__ = ()

        def __str__(self):
            return "OVERRIDDEN"

    class _Num(int):
        def __index__(self):
            return 999

        def __int__(self):
            return 999

    target = tmp_path / "s.jsonl"
    narr = _narr(summary=_Loud("real summary"),
                 lessons=[_Loud("real lesson")],
                 grade={_Loud("role"): "MID", "n": _Num(7)})
    rec = _log("NA1_1", narr, path=target)
    (row,) = _strict_rows(target)
    assert row["summary"] == "real summary"
    assert row["lessons"] == ["real lesson"]
    assert row["grade"] == {"role": "MID", "n": 7}
    assert type(rec["summary"]) is str and type(rec["grade"]["n"]) is int


# --- F5 ---------------------------------------------------------------------

def test_f5_wrong_typed_fields_take_their_empty_shape(tmp_path):
    target = tmp_path / "s.jsonl"
    narr = {"ok": True, "summary": {"x": 1}, "key_moments": "abc",
            "lessons": "abc", "grade": [1]}
    _log("NA1_1", narr, native=["not", "a", "dict"], path=target)
    (row,) = _strict_rows(target)
    assert row["summary"] == ""
    assert row["key_moments"] == []
    assert row["lessons"] == []
    assert row["grade"] == {}
    assert row["native"] == {}


@pytest.mark.parametrize("ok", ["false", "true", 1, [0], None])
def test_f5_ok_is_true_only_for_a_real_true(tmp_path, ok):
    target = tmp_path / "s.jsonl"
    _log("NA1_1", _narr(ok=ok), path=target)
    assert _strict_rows(target)[0]["ok"] is False


def test_f5_tuple_lists_are_kept(tmp_path):
    target = tmp_path / "s.jsonl"
    _log("NA1_1", _narr(lessons=("a", "b")), path=target)
    assert _strict_rows(target)[0]["lessons"] == ["a", "b"]


# --- F6 ---------------------------------------------------------------------

@pytest.mark.parametrize("mid", ["   ", "\t\n", 123, None, b"NA1_1", "N" * 129])
def test_f6_unusable_match_id_is_a_gate_miss(tmp_path, mid, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.replay_narrative_shadow")
    target = tmp_path / "s.jsonl"
    assert _log(mid, _narr(), path=target) is None
    assert not target.exists()
    assert not [r for r in caplog.records
                if r.name == "rc.replay_narrative_shadow"]  # a miss, not a failure


def test_f6_padded_match_id_is_stripped_and_dedups(tmp_path):
    target = tmp_path / "s.jsonl"
    assert _log(" NA1_9 ", _narr(), path=target)["match_id"] == "NA1_9"
    assert _log("NA1_9", _narr(), path=target) is None
    assert [r["match_id"] for r in _strict_rows(target)] == ["NA1_9"]


def test_f6_str_subclass_match_id_is_written_as_plain_str(tmp_path):
    class _Id(str):
        __slots__ = ()

    rec = _log(_Id("NA1_5"), _narr(), path=tmp_path / "s.jsonl")
    assert type(rec["match_id"]) is str


# --- F7 ---------------------------------------------------------------------

class _SlowJson:
    """json stand-in whose dumps yields the GIL, widening any race window
    between reading the corpus / checking the dedup slot and writing."""

    def __init__(self, real):
        self._real = real

    def dumps(self, *a, **kw):
        threading.Event().wait(0.05)
        return self._real.dumps(*a, **kw)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _run_threads(ids, target):
    ths = [threading.Thread(target=_log, args=(i, _narr()),
                            kwargs={"path": target}) for i in ids]
    for t in ths:
        t.start()
    for t in ths:
        t.join(10)


def test_f7_concurrent_distinct_matches_lose_no_row(tmp_path, monkeypatch):
    monkeypatch.setattr(rns, "json", _SlowJson(json))
    target = tmp_path / "s.jsonl"
    ids = [f"NA1_{i}" for i in range(5)]
    _run_threads(ids, target)
    assert sorted(r["match_id"] for r in _strict_rows(target)) == ids


def test_f7_concurrent_same_match_writes_one_row(tmp_path, monkeypatch):
    monkeypatch.setattr(rns, "json", _SlowJson(json))
    target = tmp_path / "s.jsonl"
    _run_threads(["NA1_S"] * 5, target)
    assert len(_strict_rows(target)) == 1


def test_f7_append_never_rereads_the_corpus(tmp_path, monkeypatch):
    target = tmp_path / "s.jsonl"
    _log("NA1_1", _narr(), path=target)

    def _boom(*a, **kw):
        raise AssertionError("corpus re-read on append")

    monkeypatch.setattr(Path, "read_text", _boom)
    monkeypatch.setattr(Path, "read_bytes", _boom)
    assert _log("NA1_2", _narr(), path=target) is not None


# --- F8 ---------------------------------------------------------------------

def _warns(caplog):
    return [r for r in caplog.records
            if r.name == "rc.replay_narrative_shadow" and r.levelno >= logging.WARNING]


def _blocked(tmp_path) -> Path:
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"a file where a directory must be")
    return blocker / "s.jsonl"


def test_f8_write_failure_warns_once_and_never_raises(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.replay_narrative_shadow")
    target = _blocked(tmp_path)
    assert _log("NA1_1", _narr(), path=target) is None
    assert _log("NA1_2", _narr(), path=target) is None
    assert len(_warns(caplog)) == 1


def test_f8_warning_rearms_after_a_successful_write(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.replay_narrative_shadow")
    target = _blocked(tmp_path)
    _log("NA1_1", _narr(), path=target)
    (tmp_path / "blocker").unlink()
    assert _log("NA1_2", _narr(), path=target) is not None
    target.unlink()
    target.parent.rmdir()
    (tmp_path / "blocker").write_bytes(b"x")
    _log("NA1_3", _narr(), path=target)
    assert len(_warns(caplog)) == 2


def test_f8_failed_write_does_not_take_the_dedup_slot(tmp_path):
    target = _blocked(tmp_path)
    assert _log("NA1_1", _narr(), path=target) is None
    (tmp_path / "blocker").unlink()
    assert _log("NA1_1", _narr(), path=target) is not None


def test_f8_warning_message_names_the_type_not_the_text(tmp_path, caplog, monkeypatch):
    """The formatted message (not the attached traceback) carries the type."""
    caplog.set_level(logging.DEBUG, logger="rc.replay_narrative_shadow")

    def _raise(*_a, **_kw):
        raise OSError("do-not-log")

    monkeypatch.setattr(rns, "append_lines", _raise)
    assert _log("NA1_1", _narr(), path=tmp_path / "s.jsonl") is None
    (w,) = _warns(caplog)
    assert "do-not-log" not in w.getMessage()
    assert "OSError" in w.getMessage()


def test_f3_strict_dump_is_a_backstop_behind_the_cleaner(tmp_path, monkeypatch, caplog):
    """If the cleaner ever lets a NaN through, the row is refused (and
    warned about), never written with a bare NaN token."""
    caplog.set_level(logging.DEBUG, logger="rc.replay_narrative_shadow")
    monkeypatch.setattr(rns, "_jsonable", lambda v, *a, **kw: v)
    target = tmp_path / "s.jsonl"
    assert _log("NA1_1", _narr(grade={"total_score": float("nan")}),
                path=target) is None
    assert not target.exists() or b"NaN" not in target.read_bytes()
    assert len(_warns(caplog)) == 1


# --- F9 ---------------------------------------------------------------------

def test_f9_dedup_is_consecutive_only(tmp_path):
    target = tmp_path / "s.jsonl"
    for mid in ("NA1_A", "NA1_B", "NA1_A"):
        _log(mid, _narr(), path=target)
    assert [r["match_id"] for r in _strict_rows(target)] == ["NA1_A", "NA1_B", "NA1_A"]


def test_f9_targets_dedup_independently(tmp_path):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    assert _log("NA1_1", _narr(), path=a) is not None
    assert _log("NA1_1", _narr(), path=b) is not None
