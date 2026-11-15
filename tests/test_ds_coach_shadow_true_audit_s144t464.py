"""s144 true-audit cycle 464: core/ds_coach_shadow.py input and output hardening.

log_coach_hints runs on every SR / ARAM / Arena coach tick
(coaches/_base_coach.py ``_shadow_log_hints``) and appends one record to
data/ds_coach_hints_shadow.jsonl. Each test below pins one audited weakness
(S144-T-473, S144-T-1715..1721); every builder is injected, so no DS registry
is read.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from core import ds_coach_shadow
from core.ds_coach_shadow import log_coach_hints

_TS = "2026-01-01T00:00:00+00:00"


def _no_constant(token):
    raise ValueError(f"non-strict JSON token {token}")


def _rows(path: Path) -> list[dict]:
    """Every line of ``path`` parsed as STRICT JSON (a bare NaN / Infinity
    token raises instead of turning into a float)."""
    text = path.read_bytes().decode("utf-8")
    return [json.loads(line, parse_constant=_no_constant)
            for line in text.split("\n") if line]


_DEFAULT = object()


class _Spy:
    """Records the arguments each builder was called with."""

    def __init__(self, result=_DEFAULT):
        self.calls: list[tuple] = []
        self.result = {"ok": True} if result is _DEFAULT else result

    def __call__(self, *args):
        self.calls.append(args)
        return self.result


def _call(tmp_path, champ="Jinx", enemies=_DEFAULT, **kw):
    at = kw.pop("antitank", None) or _Spy()
    sc = kw.pop("scaling", None) or _Spy()
    out = kw.pop("path", tmp_path / "shadow.jsonl")
    kw.setdefault("now_iso", _TS)
    mode = kw.pop("mode", "aram")
    if enemies is _DEFAULT:
        enemies = ["Malphite"]
    rec = log_coach_hints(mode, champ, enemies, antitank_builder=at,
                          scaling_builder=sc, path=out, **kw)
    return rec, at, sc, Path(out)


# -- S144-T-473: a bare str enemy comp is NOT split into letters -------------

def test_a_str_enemy_comp_is_not_split_into_letters(tmp_path):
    rec, at, sc, out = _call(tmp_path, enemies="Malphite")
    assert rec is not None
    assert rec["enemy_champions"] == []
    assert _rows(out)[0]["enemy_champions"] == []
    assert at.calls[0][1] == []
    assert sc.calls[0][1] == []


@pytest.mark.parametrize("value", [
    {"Malphite": 1, "Leona": 2},
    {"Malphite", "Leona"},
    (n for n in ("Malphite", "Leona")),
    b"Malphite",
    7,
])
def test_a_non_list_enemy_comp_is_empty(tmp_path, value):
    rec, at, sc, out = _call(tmp_path, enemies=value)
    assert rec is not None
    assert _rows(out)[0]["enemy_champions"] == []
    assert at.calls[0][1] == []


# -- S144-T-1715: enemy entries are real names, stripped ---------------------

def test_enemy_entries_are_stripped_real_names(tmp_path):
    raw = ["  Leona ", "", "   ", None, 5, "x" * 65, ["Zed"], "Lux"]
    rec, at, sc, out = _call(tmp_path, enemies=raw)
    assert rec["enemy_champions"] == ["Leona", "Lux"]
    assert _rows(out)[0]["enemy_champions"] == ["Leona", "Lux"]
    assert at.calls[0][1] == ["Leona", "Lux"]
    assert sc.calls[0][1] == ["Leona", "Lux"]


def test_a_tuple_enemy_comp_is_kept(tmp_path):
    rec, _at, _sc, _out = _call(tmp_path, enemies=("Leona", "Lux"))
    assert rec["enemy_champions"] == ["Leona", "Lux"]


# -- S144-T-1716: my_champion is a real name or nothing is logged ------------

@pytest.mark.parametrize("champ", [None, "", "   ", 5, b"Jinx", "x" * 65,
                                   ["Jinx"]])
def test_a_junk_champion_logs_nothing_and_calls_no_builder(tmp_path, champ):
    rec, at, sc, out = _call(tmp_path, champ=champ)
    assert rec is None
    assert not out.exists()
    assert at.calls == [] and sc.calls == []


def test_the_champion_is_stripped(tmp_path):
    rec, at, sc, out = _call(tmp_path, champ="  Jinx ")
    assert rec["my_champion"] == "Jinx"
    assert at.calls[0][0] == "Jinx" and sc.calls[0][0] == "Jinx"


# -- S144-T-1717: game_time_s is a real clock or null, line stays strict -----

@pytest.mark.parametrize("gt", [math.nan, math.inf, -math.inf, -1.0, -1,
                                10 ** 6 + 1, 1e300, "600", True, False,
                                [600], 10 ** 400])
def test_a_junk_game_time_is_logged_as_null_on_a_strict_line(tmp_path, gt):
    rec, _at, sc, out = _call(tmp_path, game_time_s=gt)
    assert rec is not None
    assert rec["game_time_s"] is None
    assert _rows(out)[0]["game_time_s"] is None
    assert sc.calls[0][3] is None


@pytest.mark.parametrize("gt", [0, 600, 0.0, 300.5, 10 ** 6])
def test_a_real_game_time_is_kept(tmp_path, gt):
    rec, _at, sc, out = _call(tmp_path, game_time_s=gt)
    assert rec["game_time_s"] == gt
    assert type(rec["game_time_s"]) is type(gt)
    assert _rows(out)[0]["game_time_s"] == gt
    assert sc.calls[0][3] == gt


# -- S144-T-1718: a hint strict JSON cannot carry never breaks the line ------

def test_a_nan_inside_a_hint_never_writes_a_bare_nan_token(tmp_path):
    rec, _at, _sc, out = _call(
        tmp_path, antitank=_Spy({"score": math.nan, "hint": "x"}),
        scaling=_Spy({"verdict": "even"}))
    assert rec is not None
    row = _rows(out)[0]
    assert row["antitank"] == {}
    assert row["scaling"] == {"verdict": "even"}
    assert rec == row


@pytest.mark.parametrize("hint", [object(), {"s": {1, 2}}, ["a"], "x", None])
def test_a_non_dict_or_uncarriable_hint_is_an_empty_dict(tmp_path, hint):
    rec, _at, _sc, out = _call(tmp_path, antitank=_Spy(hint))
    assert rec is not None
    row = _rows(out)[0]
    assert row["antitank"] == {}
    assert row["scaling"] == {"ok": True}


def test_the_returned_record_is_the_written_line(tmp_path):
    rec, _at, _sc, out = _call(tmp_path, enemies=["Leona"], game_time_s=61.5)
    assert rec == _rows(out)[0]


# -- S144-T-1719: mode and now_iso are labels or replaced ---------------------

@pytest.mark.parametrize("mode", [None, 5, "", "   ", "m" * 33, ["aram"]])
def test_a_junk_mode_is_logged_as_null(tmp_path, mode):
    rec, at, _sc, out = _call(tmp_path, mode=mode)
    assert rec is not None
    assert _rows(out)[0]["mode"] is None
    assert at.calls[0][2] is None


def test_the_mode_is_stripped(tmp_path):
    rec, at, _sc, _out = _call(tmp_path, mode="  aram ")
    assert rec["mode"] == "aram"
    assert at.calls[0][2] == "aram"


@pytest.mark.parametrize("now_iso", [object(), 123, b"2026", ["x"]])
def test_a_non_str_now_iso_uses_the_real_clock(tmp_path, now_iso):
    rec, _at, _sc, out = _call(tmp_path, now_iso=now_iso)
    assert rec is not None
    ts = _rows(out)[0]["ts"]
    assert isinstance(ts, str) and ts.startswith("20")


# -- S144-T-1720: a str path is a path ----------------------------------------

def test_a_str_path_is_accepted(tmp_path):
    target = tmp_path / "sub" / "shadow.jsonl"
    rec, _at, _sc, _out = _call(tmp_path, path=str(target))
    assert rec is not None
    assert len(_rows(target)) == 1


# -- S144-T-1721: the append runs under the module lock -----------------------

def test_the_append_runs_under_the_module_lock(tmp_path, monkeypatch):
    lock = ds_coach_shadow._LOCK
    seen: list[bool] = []
    real_open = Path.open

    def _open(self, *args, **kwargs):
        seen.append(lock.locked())
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _open)
    rec, _at, _sc, _out = _call(tmp_path)
    assert rec is not None
    assert seen == [True]
    assert not lock.locked()


def test_a_failed_append_releases_the_lock(tmp_path):
    target = tmp_path / "is_a_dir"
    target.mkdir()
    rec, _at, _sc, _out = _call(tmp_path, path=target)
    assert rec is None
    assert not ds_coach_shadow._LOCK.locked()


# -- contract kept: a raising builder still logs nothing ----------------------

def test_a_raising_builder_still_returns_none_and_writes_nothing(tmp_path):
    def _boom(*_a):
        raise RuntimeError("synthetic")

    rec, _at, _sc, out = _call(tmp_path, antitank=_boom)
    assert rec is None
    assert not out.exists()


def test_a_builder_mutating_its_enemy_list_never_reaches_the_record(tmp_path):
    def _greedy(_champ, enemies, *_rest):
        enemies.append("Injected")
        return {}

    rec, _at, sc, out = _call(tmp_path, enemies=["Leona"], antitank=_greedy)
    assert rec["enemy_champions"] == ["Leona"]
    assert _rows(out)[0]["enemy_champions"] == ["Leona"]
    assert sc.calls[0][1] == ["Leona"]
