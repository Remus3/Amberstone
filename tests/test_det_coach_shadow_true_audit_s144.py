"""s144 true-audit - core/det_coach_shadow.py hardening (S144-T-50 first member).

F1 (headline): the coarse-state dedup was check-then-write with no lock, so
two concurrent /api/state builds both passed the check and both appended the
same record. Measured read-only on the live shadow file at audit time: 9833 of
60723 rows repeat the previous row's sig, 9784 of them within 10 ms and 1072
with a NEGATIVE ts gap (written out of order). A serialized caller
self-suppresses, so a duplicate means a race.

F2: game_time_s / level / item_count were logged raw - a NaN / inf reached the
jsonl as a bare NaN / Infinity token (invalid strict JSON), an inf clock raised
OverflowError in the bucket and lost the whole record, a str clock "600"
bucketed as 0 and was logged as a str, a bool level logged true, a 5000-digit
int lost the record in json.dumps.

F3: enemy_champions was trusted - a str became a list of characters, a None
entry became the champion "None", a blank entry was kept, an all-junk list was
logged as a real game.

F4: the payload lists were trusted - a str native_choices became a list of
characters, a dict became its keys, one choice / callout holding a NaN wrote a
bare NaN token and one holding a non-JSON value (a set) lost the whole record,
a non-dict lead_projection and a non-list callouts were logged raw, and the
returned record aliased the caller's lists.

F5: a whitespace-only / over-long champion was logged; a non-str / blank mode
was logged raw.

F6: a str path silently never wrote (AttributeError swallowed); a non-str
now_iso was logged raw or lost the record.

Every test writes to tmp_path, never the live data/ file.
"""
from __future__ import annotations

import json
import math
import threading

import pytest

from core import det_coach_shadow as dcs

_NOW = "2026-11-13T00:00:00+00:00"
_DET = {
    "choices": [{"key": "A", "label": "Trade", "source_tag": "ds-matchup"}],
    "callouts": [{"tag": "dragon", "line": "Drake in 30s", "eta_s": 30.0}],
    "lead_projection": {"state": "even"},
}
_NATIVE = [{"key": "A", "label": "Native", "source_tag": "sr"}]


def _strict_rows(path):
    """Parse every line with NaN / Infinity REJECTED, as a strict reader does."""
    def _reject(tok):
        raise ValueError(f"non-standard JSON constant {tok}")
    text = path.read_text(encoding="utf-8")
    return [json.loads(ln, parse_constant=_reject)
            for ln in text.splitlines() if ln.strip()]


def _log(path, **kw):
    mode = kw.pop("mode", "sr")
    champ = kw.pop("my_champion", "Ahri")
    enemies = kw.pop("enemy_champions", ["Zed", "Syndra"])
    kw.setdefault("det", _DET)
    kw.setdefault("native_choices", _NATIVE)
    kw.setdefault("game_time_s", 600.0)
    kw.setdefault("level", 9)
    kw.setdefault("item_count", 3)
    kw.setdefault("now_iso", _NOW)
    return dcs.log_det_coaching(mode, champ, enemies, path=path, **kw)


@pytest.fixture(autouse=True)
def _clear_sig():
    dcs._LAST_SIG.clear()
    yield
    dcs._LAST_SIG.clear()


# --- F1: dedup race ---------------------------------------------------------

def test_f1_concurrent_same_state_writes_one_row(tmp_path, monkeypatch):
    """Two threads with the same coarse state: exactly one row.

    The patched clock holds the first entrant inside the write path until the
    second thread arrives (or 1 s passes). Unlocked, both pass the dedup check
    and both write; locked, the second sees the first's sig and skips."""
    p = tmp_path / "shadow.jsonl"
    real_dt = dcs.datetime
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

    monkeypatch.setattr(dcs, "datetime", _SlowDT)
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
    assert _log(p, game_time_s=603.0) is None  # same 5 s bucket
    assert _log(p, game_time_s=605.0) is not None  # next bucket
    assert len(_strict_rows(p)) == 2


def test_f1_failed_write_does_not_poison_dedup(tmp_path):
    """A record that fails to write must not record its sig: the SAME state
    to the SAME target is written once the target becomes writable."""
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
    row = _strict_rows(p)[0]
    assert row[field] is None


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


@pytest.mark.parametrize("field,good,want", [
    ("game_time_s", 600, 600), ("game_time_s", 612.5, 612.5),
    ("game_time_s", 0, 0), ("level", 18, 18), ("level", 9.0, 9),
    ("item_count", 0, 0), ("item_count", 7, 7),
])
def test_f2_valid_field_passes_through(tmp_path, field, good, want):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, **{field: good}) is not None
    got = _strict_rows(p)[0][field]
    assert got == want
    assert type(got) is type(want)


@pytest.mark.parametrize("field", ["game_time_s", "level", "item_count"])
def test_f2_5000_digit_int_is_null_not_a_lost_record(tmp_path, field):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, **{field: 10 ** 5000}) is not None
    assert _strict_rows(p)[0][field] is None


def test_f2_inf_clock_record_is_not_lost(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, game_time_s=float("inf")) is not None
    assert len(_strict_rows(p)) == 1


def test_f2_str_clock_does_not_dedup_as_bucket_zero(tmp_path):
    """A str "600" used to bucket as 0, colliding with a real t=0..4 tick."""
    p = tmp_path / "shadow.jsonl"
    assert _log(p, game_time_s=2.0) is not None
    assert _log(p, game_time_s="600") is not None
    rows = _strict_rows(p)
    assert [r["game_time_s"] for r in rows] == [2.0, None]


# --- F3: enemy_champions ----------------------------------------------------

def test_f3_str_enemies_is_gate_miss_not_char_split(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, enemy_champions="Zed") is None
    assert not p.exists()


@pytest.mark.parametrize("junk", [
    [None], [""], ["   "], [1, 2], [{"name": "Zed"}], {"Zed": 1}, {"Zed"}, 7,
    ["x" * 65],
])
def test_f3_junk_enemies_is_gate_miss(tmp_path, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, enemy_champions=junk) is None
    assert not p.exists()


def test_f3_junk_entries_dropped_real_kept_and_stripped(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, enemy_champions=[None, " Zed ", "", 3, "Syndra"]) is not None
    assert _strict_rows(p)[0]["enemy_champions"] == ["Zed", "Syndra"]


def test_f3_tuple_enemies_accepted(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, enemy_champions=("Zed",)) is not None
    assert _strict_rows(p)[0]["enemy_champions"] == ["Zed"]


# --- F4: payload lists ------------------------------------------------------

@pytest.mark.parametrize("junk", ["AB", {"A": 1}, 5, object()])
def test_f4_non_sequence_native_is_empty_list(tmp_path, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, native_choices=junk) is not None
    assert _strict_rows(p)[0]["native_choices"] == []


def test_f4_nan_choice_dropped_not_bare_token(tmp_path):
    p = tmp_path / "shadow.jsonl"
    det = dict(_DET, choices=[{"label": "bad", "score": float("nan")},
                              {"label": "good"}])
    native = [{"label": "n", "eta": float("inf")}, {"label": "m"}]
    assert _log(p, det=det, native_choices=native) is not None
    row = _strict_rows(p)[0]
    assert row["det_choices"] == [{"label": "good"}]
    assert row["native_choices"] == [{"label": "m"}]


def test_f4_unserialisable_entry_dropped_not_whole_record(tmp_path):
    p = tmp_path / "shadow.jsonl"
    det = dict(_DET, callouts=[{"tag": "x", "who": {"Zed"}},
                              {"tag": "dragon"}])
    assert _log(p, det=det, native_choices=[object(), {"label": "m"}]) is not None
    row = _strict_rows(p)[0]
    assert row["callouts"] == [{"tag": "dragon"}]
    assert row["native_choices"] == [{"label": "m"}]


@pytest.mark.parametrize("junk", ["ahead", ["x"], 3, {"v": float("nan")},
                                  {"v": {1, 2}}])
def test_f4_junk_lead_projection_is_empty_dict(tmp_path, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, det=dict(_DET, lead_projection=junk)) is not None
    assert _strict_rows(p)[0]["lead_projection"] == {}


@pytest.mark.parametrize("junk", ["drake", {"tag": "x"}, 4])
def test_f4_non_sequence_callouts_is_empty_list(tmp_path, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, det=dict(_DET, callouts=junk)) is not None
    assert _strict_rows(p)[0]["callouts"] == []


def test_f4_replaced_mirrors_the_live_flip(tmp_path):
    """resolve_choices replaces whenever det['choices'] is truthy, even when
    no entry survives strict JSON - so ``replaced`` stays true."""
    p = tmp_path / "shadow.jsonl"
    det = dict(_DET, choices=[{"v": float("nan")}])
    assert _log(p, det=det) is not None
    row = _strict_rows(p)[0]
    assert row["replaced"] is True
    assert row["det_choices"] == []


def test_f4_record_is_copied_not_aliased(tmp_path):
    p = tmp_path / "shadow.jsonl"
    det = {"choices": [{"label": "A"}], "callouts": [{"tag": "t"}],
           "lead_projection": {"state": "even"}}
    native = [{"label": "N"}]
    rec = _log(p, det=det, native_choices=native)
    assert rec["det_choices"] is not det["choices"]
    assert rec["det_choices"][0] is not det["choices"][0]
    assert rec["native_choices"][0] is not native[0]
    assert rec["lead_projection"] is not det["lead_projection"]
    rec["det_choices"][0]["label"] = "mutated"
    assert det["choices"][0]["label"] == "A"


# --- F5: champion / mode ----------------------------------------------------

@pytest.mark.parametrize("champ", ["", "   ", "x" * 65, None, 3, ["Ahri"]])
def test_f5_junk_champion_is_gate_miss(tmp_path, champ):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, my_champion=champ) is None
    assert not p.exists()


def test_f5_champion_is_stripped(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, my_champion="  Ahri ") is not None
    assert _strict_rows(p)[0]["my_champion"] == "Ahri"


def test_f5_champion_64_chars_accepted(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, my_champion="x" * 64) is not None


@pytest.mark.parametrize("mode", [None, "", "  ", 3, "m" * 33, ["sr"]])
def test_f5_junk_mode_is_null_record_kept(tmp_path, mode):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, mode=mode) is not None
    assert _strict_rows(p)[0]["mode"] is None


def test_f5_mode_is_stripped(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, mode=" aram ") is not None
    assert _strict_rows(p)[0]["mode"] == "aram"


# --- F6: path / now_iso -----------------------------------------------------

def test_f6_str_path_writes(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(str(p)) is not None
    assert len(_strict_rows(p)) == 1


@pytest.mark.parametrize("junk", [123, 1.5, b"2026", object()])
def test_f6_non_str_now_iso_uses_real_clock(tmp_path, junk):
    p = tmp_path / "shadow.jsonl"
    assert _log(p, now_iso=junk) is not None
    ts = _strict_rows(p)[0]["ts"]
    assert isinstance(ts, str) and ts.startswith("20")


def test_f6_str_now_iso_kept(tmp_path):
    p = tmp_path / "shadow.jsonl"
    assert _log(p) is not None
    assert _strict_rows(p)[0]["ts"] == _NOW


# --- contract: LF only, strict JSON, never raises ---------------------------

def test_line_is_lf_only(tmp_path):
    p = tmp_path / "shadow.jsonl"
    _log(p)
    _log(p, game_time_s=900.0)
    raw = p.read_bytes()
    assert b"\r" not in raw
    assert raw.count(b"\n") == 2


def test_never_raises_over_a_junk_grid(tmp_path):
    p = tmp_path / "shadow.jsonl"
    junk = [None, True, -1, float("nan"), float("inf"), 10 ** 5000, "x", [],
            {}, object(), {1, 2}]
    for j in junk:
        for field in ("game_time_s", "level", "item_count", "native_choices",
                      "det", "mode", "my_champion", "enemy_champions",
                      "now_iso"):
            _log(p, **{field: j})
    for row in _strict_rows(p):
        for k in ("game_time_s", "level", "item_count"):
            v = row[k]
            assert v is None or (isinstance(v, (int, float)) and math.isfinite(v))
        assert isinstance(row["det_choices"], list)
        assert isinstance(row["native_choices"], list)
        assert isinstance(row["callouts"], list)
        assert isinstance(row["lead_projection"], dict)
        assert isinstance(row["enemy_champions"], list) and row["enemy_champions"]
