"""s144 true-audit - core/hz_choice_shadow.py hardening (S144-T-1413 first member).

The HZ-C1 precomputed-choice shadow writer runs on every /api/state tick
(dashboard/_state_builder.py -> dashboard/_deterministic_coaching.py
shadow_log_precomputed_choices -> log_precomputed_choices).

F1 (headline): the freshness guard, the coarse-state dedup, the local run-id
mint and the append ran check-then-write with no lock, so two concurrent
/api/state builds both passed the checks and both appended. Measured read-only
on the live shadow file at audit time: 12140 of 58808 rows repeat the previous
row's sig, 12114 of them within 10 ms, and 896 rows carry a ts EARLIER than the
row before (written out of order). A serialized caller self-suppresses, so a
duplicate means a race.

F2: game_time_s / level / item_count were logged raw - a NaN / inf reached the
jsonl as a bare NaN / Infinity token (invalid strict JSON), a str clock "600"
bucketed as 0 and was logged as a str, a bool level was logged as true, and a
5000-digit int lost the whole record.

F3: the payload lists were trusted - a str choices / native_choices became a
list of characters, a dict became its keys, one entry holding a NaN wrote a
bare NaN token, one holding a set lost the whole record, and the returned
record aliased the caller's entries.

F4: cv_override / verdict_blocks were written by reference - a NaN inside wrote
a bare token, a set inside lost the whole record, and the record aliased the
caller's dict.

F5: the text fields were trusted - a whitespace-only or over-long champion was
logged as a real tick, a non-str enemy / band / mana_state / cd_state /
native_action / mode was logged raw (a NaN band wrote a bare token).

F6: game_id was str()-ed if truthy - True became "True", a blank "  " or the
LCU's "0" became the match key, a dict became its repr.

F7: a str path silently never wrote (AttributeError swallowed); a non-str
now_iso lost the record.

F8: the local run id treated ANY backward game_time_s step as a new game.
Measured on the live file: 213 of 443 backward steps are under 30 s (an
out-of-order tick, not a new game; 206 of the rest are over 300 s), so an
id-less game was split into several runs; a tick with no clock minted a fresh
run every time.

Every test writes to tmp_path, never the live data/ file.
"""
from __future__ import annotations

import json
import threading

import pytest

from core import hz_choice_shadow as hcs


def _reject_constant(token):
    raise ValueError(f"non-strict JSON token {token}")


def _strict_rows(path):
    """Every line strict JSON (no NaN / Infinity token), LF-only."""
    raw = path.read_bytes()
    assert b"\r" not in raw
    return [json.loads(ln, parse_constant=_reject_constant)
            for ln in raw.decode("utf-8").split("\n") if ln.strip()]


def _log(path, **kw):
    base = dict(mode="sr", my_champion="Annie", enemy="Caitlyn",
                choices=[{"key": "A", "label": "Trade"}], band="L6",
                mana_state="full", cd_state="all_up", covered=True,
                level=6, item_count=1, game_time_s=300.0, path=path,
                now_iso="2026-11-13T12:00:00+00:00")
    base.update(kw)
    return hcs.log_precomputed_choices(**base)


@pytest.fixture(autouse=True)
def _fresh_state():
    hcs._LAST_SIG.clear()
    hcs._LAST_GT.clear()
    hcs._RUN.clear()
    yield
    hcs._LAST_SIG.clear()
    hcs._LAST_GT.clear()
    hcs._RUN.clear()


# --- F1: dedup race ---------------------------------------------------------

def test_f1_concurrent_same_state_writes_one_row(tmp_path, monkeypatch):
    """Two threads with the same coarse state: exactly one row.

    The patched clock holds the first entrant inside the write path until the
    second thread arrives (or 1 s passes). Unlocked, both pass the checks and
    both write; locked, the second sees the first's sig and skips."""
    p = tmp_path / "shadow.jsonl"
    real_dt = hcs.datetime
    arrived = []
    both = threading.Event()
    guard = threading.Lock()

    class _SlowDT:
        @staticmethod
        def now(tz=None):
            with guard:
                arrived.append(1)
                if len(arrived) >= 2:
                    both.set()
            both.wait(1.0)
            return real_dt.now(tz)

    monkeypatch.setattr(hcs, "datetime", _SlowDT)
    results = []

    def _run():
        results.append(_log(p, now_iso=None))

    threads = [threading.Thread(target=_run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5.0)
    assert len(_strict_rows(p)) == 1
    assert sum(1 for r in results if r is not None) == 1


def test_f1_sequential_dedup_still_holds(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p) is not None
    assert _log(p, game_time_s=303.0) is None  # same 5 s bucket
    assert _log(p, game_time_s=305.0) is not None  # next bucket
    assert len(_strict_rows(p)) == 2


def test_f1_failed_write_does_not_poison_dedup(tmp_path):
    """A record that fails to write records neither its sig nor its clock:
    the SAME state to the SAME target is written once it becomes writable."""
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    target = blocker / "shadow.jsonl"  # parent is a file -> mkdir fails
    assert _log(target) is None
    blocker.unlink()
    assert _log(target) is not None
    assert len(_strict_rows(target)) == 1


# --- F2: numeric fields -----------------------------------------------------

@pytest.mark.parametrize("field", ["game_time_s", "level", "item_count"])
@pytest.mark.parametrize("junk", [float("nan"), float("inf"), float("-inf")])
def test_f2_non_finite_field_is_null_and_strict_json(tmp_path, field, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, **{field: junk}) is not None
    assert _strict_rows(p)[0][field] is None


@pytest.mark.parametrize("field,junk", [
    ("game_time_s", -1.0), ("game_time_s", 10 ** 7), ("game_time_s", True),
    ("game_time_s", "600"), ("level", 0), ("level", 31), ("level", True),
    ("level", "9"), ("level", 9.5), ("item_count", -1), ("item_count", 101),
    ("item_count", False), ("item_count", [1, 2]),
])
def test_f2_out_of_vocabulary_field_is_null(tmp_path, field, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, **{field: junk}) is not None
    assert _strict_rows(p)[0][field] is None


def test_f2_huge_int_does_not_lose_the_record(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, level=10 ** 5000) is not None
    assert _strict_rows(p)[0]["level"] is None


@pytest.mark.parametrize("field,value,expected", [
    ("game_time_s", 300, 300), ("game_time_s", 1406.19, 1406.19),
    ("game_time_s", 0, 0), ("level", 18, 18), ("level", 6.0, 6),
    ("item_count", 0, 0), ("item_count", 7, 7),
])
def test_f2_valid_numeric_values_pass_through(tmp_path, field, value, expected):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, **{field: value}) is not None
    got = _strict_rows(p)[0][field]
    assert got == expected and type(got) is type(expected)


def test_f2_clockless_tick_is_not_the_zero_bucket(tmp_path):
    """A tick with no valid clock does not dedup against a real 0..4 s tick
    of the same coarse state (the old sig bucketed both as 0)."""
    p = tmp_path / "shadow.jsonl"
    assert _log(p, game_time_s=2.0) is not None
    assert _log(p, game_time_s=None) is not None
    assert len(_strict_rows(p)) == 2


def test_f2_freshness_guard_reads_the_cleaned_clock(tmp_path):
    """The frozen-snapshot guard compares VALID clocks only: a junk clock
    (True == 1 in Python) is not the frozen 1 s tick."""
    p = tmp_path / "shadow.jsonl"
    assert _log(p, game_time_s=1) is not None
    assert _log(p, game_time_s=True, level=7) is not None
    assert len(_strict_rows(p)) == 2


def test_f2_non_strict_line_never_reaches_disk(tmp_path, monkeypatch):
    """The final dump is strict (allow_nan=False): a non-finite value that
    slips past the cleaners (here the engine stamp) fails the record soft
    instead of writing a bare NaN token."""
    import agents.daemon_slayer as ds
    monkeypatch.setattr(ds, "ENGINE_VERSION", float("nan"))
    p = tmp_path / "shadow.jsonl"
    assert _log(p) is None
    assert not p.exists() or p.read_bytes() == b""


def test_f2_str_clock_does_not_share_the_zero_bucket(tmp_path):
    """A junk clock is not a real 0 s tick: the freshness guard ignores it and
    the record logs game_time_s null."""
    p = tmp_path / "shadow.jsonl"
    assert _log(p, game_time_s="600") is not None
    assert _strict_rows(p)[0]["game_time_s"] is None
    assert hcs._LAST_GT.get(str(p)) is None


# --- F3: payload lists ------------------------------------------------------

@pytest.mark.parametrize("field", ["choices", "native_choices"])
@pytest.mark.parametrize("junk", ["All-in", {"key": "A"}, 42])
def test_f3_non_list_payload_is_empty_list(tmp_path, field, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, **{field: junk}) is not None
    assert _strict_rows(p)[0][field] == []


@pytest.mark.parametrize("field", ["choices", "native_choices"])
def test_f3_uncarriable_entry_is_dropped_not_the_record(tmp_path, field):
    p = tmp_path / "shadow.jsonl"
    good = {"key": "A", "label": "Trade"}
    payload = [good, {"key": "B", "ev": float("nan")}, {"key": "C", "s": {1}}]
    assert _log(p, **{field: payload}) is not None
    assert _strict_rows(p)[0][field] == [good]


def test_f3_tuple_payload_is_kept(tmp_path):
    p = tmp_path / "shadow.jsonl"
    entry = {"key": "A", "label": "Trade"}
    assert _log(p, choices=(entry,), native_choices=(entry,)) is not None
    row = _strict_rows(p)[0]
    assert row["choices"] == [entry]
    assert row["native_choices"] == [entry]


def test_f3_record_does_not_alias_caller_entries(tmp_path):
    p = tmp_path / "shadow.jsonl"
    choice = {"key": "A", "label": "Trade"}
    native = {"key": "B", "label": "Poke"}
    rec = _log(p, choices=[choice], native_choices=[native])
    choice["label"] = "MUTATED"
    native["label"] = "MUTATED"
    assert rec["choices"][0]["label"] == "Trade"
    assert rec["native_choices"][0]["label"] == "Poke"


def test_f3_precompute_tag_follows_the_cleaned_list(tmp_path, monkeypatch):
    """A choices payload that cleans to [] is a coverage-miss record and is
    never stamped with the RM-158 precompute tag."""
    monkeypatch.setattr(hcs, "precompute_source_tag", lambda mode: hcs.SR_COPY_TAG)
    p = tmp_path / "shadow.jsonl"
    rec = _log(p, mode="arena", choices=[float("nan")])
    assert rec is not None
    assert hcs.PRECOMPUTE_SOURCE_KEY not in _strict_rows(p)[0]


# --- F4: cv_override / verdict_blocks ---------------------------------------

@pytest.mark.parametrize("field", ["cv_override", "verdict_blocks"])
@pytest.mark.parametrize("bad", [
    {"kind": "enemy_dead", "confidence": float("nan")},
    {"kind": "enemy_dead", "tags": {"a"}},
])
def test_f4_uncarriable_dict_is_null_not_a_lost_record(tmp_path, field, bad):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, **{field: bad}) is not None
    assert _strict_rows(p)[0][field] is None


@pytest.mark.parametrize("field", ["cv_override", "verdict_blocks"])
def test_f4_record_does_not_alias_caller_dict(tmp_path, field):
    p = tmp_path / "shadow.jsonl"
    src = {"kind": "enemy_dead", "inner": {"x": 1}}
    rec = _log(p, **{field: src})
    src["inner"]["x"] = 99
    assert rec[field] == {"kind": "enemy_dead", "inner": {"x": 1}}


def test_f4_cv_kind_from_a_dropped_dict_does_not_split_dedup(tmp_path):
    """A cv_override that cannot be carried is logged as null, so it must not
    put its kind into the sig either (the row would read as a no-CV row)."""
    p = tmp_path / "shadow.jsonl"
    assert _log(p) is not None
    bad = {"kind": "enemy_dead", "confidence": float("nan")}
    assert _log(p, game_time_s=301.0, cv_override=bad) is None


# --- F5: text fields --------------------------------------------------------

@pytest.mark.parametrize("champ", ["   ", "x" * 65, 123, ["Annie"]])
def test_f5_bad_champion_is_a_gate_miss(tmp_path, champ):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, my_champion=champ) is None
    assert not p.exists()


def test_f5_text_fields_are_stripped(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, my_champion=" Annie ", enemy=" Caitlyn ", mode=" sr ") is not None
    row = _strict_rows(p)[0]
    assert (row["my_champion"], row["enemy"], row["mode"]) == ("Annie", "Caitlyn", "sr")


@pytest.mark.parametrize("field", ["enemy", "band", "mana_state", "cd_state",
                                   "native_action", "mode"])
@pytest.mark.parametrize("junk", [float("nan"), 7, {"a": 1}, "   "])
def test_f5_bad_text_field_is_null(tmp_path, field, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, **{field: junk}) is not None
    assert _strict_rows(p)[0][field] is None


def test_f5_native_action_prose_is_kept_whole(tmp_path):
    p = tmp_path / "shadow.jsonl"
    prose = "Poke with Q, then back off before their level 2. " * 20
    assert _log(p, native_action=prose) is not None
    assert _strict_rows(p)[0]["native_action"] == prose


def test_f5_bad_mode_run_id_is_still_a_string(tmp_path):
    p = tmp_path / "shadow.jsonl"
    rec = _log(p, mode=None)
    assert rec is not None
    assert rec["game_run_id"] == "local-unknown-2026-11-13T12:00:00+00:00"


# --- F6: game_id ------------------------------------------------------------

@pytest.mark.parametrize("junk", [True, False, "  ", "0", 0, {"id": 1},
                                  "9" * 65, float("nan"), -5])
def test_f6_bad_game_id_is_null_and_local_run(tmp_path, junk):
    p = tmp_path / "shadow.jsonl"
    rec = _log(p, game_id=junk)
    assert rec is not None
    row = _strict_rows(p)[0]
    assert row["game_id"] is None
    assert row["game_run_id"].startswith("local-sr-")


@pytest.mark.parametrize("junk", [10 ** 5000, 10 ** 32],
                         ids=["5001-digits", "33-digits"])
def test_f6_over_long_int_game_id_is_null_not_a_lost_record(tmp_path, junk):
    """An int id is bounded like the str form (at most 32 digits); a huge int
    used to raise in str() and lose the record."""
    p = tmp_path / "shadow.jsonl"
    assert _log(p, game_id=junk) is not None
    assert _strict_rows(p)[0]["game_id"] is None


@pytest.mark.parametrize("value,expected", [
    ("7412995551", "7412995551"), (" 7412995551 ", "7412995551"),
    (7412995551, "7412995551"), (10 ** 32 - 1, "9" * 32), ("9" * 32, "9" * 32),
], ids=["str", "padded-str", "int", "int-32-digits", "str-32-digits"])
def test_f6_valid_game_id_is_the_run(tmp_path, value, expected):
    p = tmp_path / "shadow.jsonl"
    rec = _log(p, game_id=value)
    assert rec["game_id"] == expected
    assert rec["game_run_id"] == expected


# --- F7: path / now_iso -----------------------------------------------------

def test_f7_str_path_writes(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(str(p)) is not None
    assert len(_strict_rows(p)) == 1


def test_f7_str_and_path_share_dedup_state(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p) is not None
    assert _log(str(p), game_time_s=301.0) is None


@pytest.mark.parametrize("junk", [12345, object(), b"2026"])
def test_f7_non_str_now_iso_uses_the_real_clock(tmp_path, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, now_iso=junk) is not None
    ts = _strict_rows(p)[0]["ts"]
    assert isinstance(ts, str) and ts.startswith("20")


# --- F8: local run id -------------------------------------------------------

def test_f8_small_backward_step_holds_the_run(tmp_path):
    """An out-of-order tick a second behind is the same game."""
    p = tmp_path / "shadow.jsonl"
    a = _log(p, game_time_s=300.0, level=6, now_iso="2026-11-13T12:00:00+00:00")
    b = _log(p, game_time_s=299.0, level=7, now_iso="2026-11-13T12:00:01+00:00")
    assert a["game_run_id"] == b["game_run_id"] == "local-sr-2026-11-13T12:00:00+00:00"


def test_f8_late_tick_then_forward_tick_keep_one_run(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _log(p, game_time_s=300.0, level=6, now_iso="2026-11-13T12:00:00+00:00")
    _log(p, game_time_s=299.0, level=7, now_iso="2026-11-13T12:00:01+00:00")
    c = _log(p, game_time_s=300.5, level=8, now_iso="2026-11-13T12:00:02+00:00")
    assert c["game_run_id"] == "local-sr-2026-11-13T12:00:00+00:00"


def test_f8_a_real_new_game_still_mints(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _log(p, game_time_s=900.0, level=14, now_iso="2026-11-13T12:00:00+00:00")
    b = _log(p, game_time_s=45.0, level=2, now_iso="2026-11-13T12:30:00+00:00")
    assert b["game_run_id"] == "local-sr-2026-11-13T12:30:00+00:00"


def test_f8_drop_just_past_the_tolerance_mints(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _log(p, game_time_s=300.0, level=6, now_iso="2026-11-13T12:00:00+00:00")
    b = _log(p, game_time_s=269.0, level=2, now_iso="2026-11-13T12:30:00+00:00")
    assert b["game_run_id"] == "local-sr-2026-11-13T12:30:00+00:00"


def test_f8_clockless_tick_holds_the_run(tmp_path):
    p = tmp_path / "shadow.jsonl"
    a = _log(p, game_time_s=300.0, level=6, now_iso="2026-11-13T12:00:00+00:00")
    b = _log(p, game_time_s=None, level=7, now_iso="2026-11-13T12:00:01+00:00")
    c = _log(p, game_time_s=None, level=8, now_iso="2026-11-13T12:00:02+00:00")
    assert a["game_run_id"] == b["game_run_id"] == c["game_run_id"]


def test_f8_first_clockless_tick_mints_once(tmp_path):
    p = tmp_path / "shadow.jsonl"
    a = _log(p, game_time_s=None, level=6, now_iso="2026-11-13T12:00:00+00:00")
    b = _log(p, game_time_s=None, level=7, now_iso="2026-11-13T12:00:01+00:00")
    assert a["game_run_id"] == b["game_run_id"] == "local-sr-2026-11-13T12:00:00+00:00"


def test_f8_known_game_id_rows_do_not_touch_the_local_run(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _log(p, game_time_s=300.0, level=6, game_id="7412995551")
    assert str(p) not in hcs._RUN


# --- never raises / always strict -------------------------------------------

_JUNK = [None, float("nan"), float("inf"), -1, True, "", "  ", "x" * 500,
         {"k": {1}}, [float("nan")], b"bytes", object()]


@pytest.mark.parametrize("field", [
    "mode", "enemy", "choices", "band", "mana_state", "cd_state", "covered",
    "native_action", "native_choices", "game_time_s", "level", "item_count",
    "cv_override", "verdict_blocks", "now_iso", "game_id",
])
def test_every_field_junk_never_raises_and_stays_strict(tmp_path, field):
    p = tmp_path / "shadow.jsonl"
    for i, junk in enumerate(_JUNK):
        kw = {"level": (i % 18) + 1, "game_time_s": 300.0 + 10 * i,
              "item_count": i % 7}
        kw[field] = junk
        _log(p, **kw)
    for row in _strict_rows(p):
        assert isinstance(row["ts"], str)
        assert isinstance(row["game_run_id"], str) and row["game_run_id"]
