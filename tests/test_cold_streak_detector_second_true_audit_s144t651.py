"""Second true-audit pass (s144 lane true-audit cycle 651, S144-T-2649) of
agents/agent4_coach_mentor/cold_streak_detector.py (first pass: cycle 149,
tests/test_cold_streak_detector_true_audit_s144.py).

Each defect below had a test RED against the module before this pass:

- the cooldown file was read whole, however large;
- every save kept every stamp ever filed, expired ones included;
- a NaN ``cooldown_hours`` raised ValueError and a huge one OverflowError
  out of the pass (the module promises the pass never raises);
- a negative ``cooldown_hours`` disabled the cooldown, so the same
  advisory was re-filed on every pass;
- a NaN ``delta_floor`` filed every cold entry, below the floor or not;
- a non-numeric ``sample_floor`` raised TypeError out of the pass.

The sibling insight_detector.py took the same fixes in cycle 650.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

import agents.agent4_coach_mentor.cold_streak_detector as det

if TYPE_CHECKING:
    from pathlib import Path


class FakeScheduler:
    def __init__(self) -> None:
        self.filed: list = []

    def file_task(self, *, op, owner_agent, priority, categories, payload,
                  user_override):
        t = type("T", (), {})()
        t.id = f"fake-{len(self.filed) + 1}"
        self.filed.append({"op": op, "payload": payload, "id": t.id})
        return t


def _entry(champion="Jinx", delta=-1.5, sample=10, baseline=4.0,
           recent=2.5) -> dict:
    return {"champion": champion, "baseline_ratio": baseline,
            "recent_ratio": recent, "delta": delta, "sample": sample}


@pytest.fixture
def cd_file(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "cold_advisories.json"
    monkeypatch.setattr(det, "COOLDOWN_FILE", path)
    return path


def _trends(monkeypatch, cold: list) -> list:
    seen: list = []

    def fake(mode, n=20, min_sample=10):
        seen.append(min_sample)
        if mode != "aram":
            return {"mode": mode, "hot": [], "cold": []}
        return {"mode": mode, "hot": [], "cold": list(cold)}
    monkeypatch.setattr(det, "kda_trends", fake)
    return seen


def _iso(dt: datetime) -> str:
    return dt.isoformat()


# -- cooldown store bounds ----------------------------------------------------

def test_oversized_cooldown_file_reads_as_empty_without_reading_it_whole(
        cd_file, monkeypatch):
    now = datetime.now(timezone.utc)
    big = {"aram:Jinx": _iso(now)}
    big.update({f"aram:pad{i}": _iso(now) for i in range(40000)})
    cd_file.write_text(json.dumps(big), encoding="utf-8")
    assert cd_file.stat().st_size > det._MAX_FILE_BYTES
    assert det._load_cooldowns() == {}


def test_oversized_file_is_refused_even_when_its_head_parses(cd_file,
                                                           monkeypatch):
    # Trailing whitespace past the cap: a read truncated at the cap would
    # still parse, so only a real size check refuses it.
    monkeypatch.setattr(det, "_MAX_FILE_BYTES", 256)
    body = json.dumps({"aram:Jinx": _iso(datetime.now(timezone.utc))})
    cd_file.write_bytes((body + " " * 400).encode("ascii"))
    assert det._load_cooldowns() == {}


def test_cooldown_file_at_the_cap_is_still_read(cd_file):
    stamp = _iso(datetime.now(timezone.utc))
    body = json.dumps({"aram:Jinx": stamp})
    body = body + " " * (det._MAX_FILE_BYTES - len(body))
    cd_file.write_bytes(body.encode("ascii"))
    assert cd_file.stat().st_size == det._MAX_FILE_BYTES
    assert det._load_cooldowns() == {"aram:Jinx": stamp}


def test_save_drops_expired_stamps_and_keeps_live_ones(cd_file, monkeypatch):
    now = datetime.now(timezone.utc)
    cd_file.write_text(json.dumps({
        "aram:Old": _iso(now - timedelta(days=30)),
        "aram:Recent": _iso(now - timedelta(days=2)),
    }), encoding="utf-8")
    _trends(monkeypatch, [_entry()])
    out = det.detect_and_file(FakeScheduler(), modes=["aram"])
    assert len(out["filed"]) == 1
    saved = json.loads(cd_file.read_text(encoding="utf-8"))
    assert set(saved) == {"aram:Recent", "aram:Jinx"}


def test_retention_follows_a_cooldown_longer_than_a_week(cd_file,
                                                         monkeypatch):
    now = datetime.now(timezone.utc)
    cd_file.write_text(json.dumps({
        "aram:Mid": _iso(now - timedelta(days=10)),
    }), encoding="utf-8")
    _trends(monkeypatch, [_entry()])
    det.detect_and_file(FakeScheduler(), modes=["aram"],
                        cooldown_hours=24 * 20)
    saved = json.loads(cd_file.read_text(encoding="utf-8"))
    assert set(saved) == {"aram:Mid", "aram:Jinx"}


def test_save_keeps_at_most_max_entries_newest_first(cd_file, monkeypatch):
    monkeypatch.setattr(det, "_MAX_ENTRIES", 3)
    now = datetime.now(timezone.utc)
    cd_file.write_text(json.dumps({
        f"aram:C{i}": _iso(now - timedelta(hours=i + 1)) for i in range(6)
    }), encoding="utf-8")
    _trends(monkeypatch, [_entry()])
    det.detect_and_file(FakeScheduler(), modes=["aram"])
    saved = json.loads(cd_file.read_text(encoding="utf-8"))
    assert set(saved) == {"aram:Jinx", "aram:C0", "aram:C1"}


# -- knob validation ----------------------------------------------------------

@pytest.mark.parametrize("hours", [float("nan"), float("inf"), 1e300,
                                   1e11])
def test_junk_cooldown_hours_never_raises_and_still_honours_a_cooldown(
        cd_file, monkeypatch, hours):
    cd_file.write_text(json.dumps({
        "aram:Jinx": _iso(datetime.now(timezone.utc) - timedelta(hours=1)),
    }), encoding="utf-8")
    _trends(monkeypatch, [_entry()])
    sched = FakeScheduler()
    out = det.detect_and_file(sched, modes=["aram"], cooldown_hours=hours)
    assert sched.filed == []
    assert len(out["skipped_cooldown"]) == 1


def test_negative_cooldown_hours_uses_the_default_not_no_cooldown(
        cd_file, monkeypatch):
    _trends(monkeypatch, [_entry()])
    sched = FakeScheduler()
    det.detect_and_file(sched, modes=["aram"], cooldown_hours=-5)
    det.detect_and_file(sched, modes=["aram"], cooldown_hours=-5)
    assert len(sched.filed) == 1


@pytest.mark.parametrize("floor", [float("nan"), "1.0", None, -2.0])
def test_junk_delta_floor_uses_the_default(cd_file, monkeypatch, floor):
    _trends(monkeypatch, [_entry(delta=-0.4, baseline=3.0, recent=2.6)])
    sched = FakeScheduler()
    out = det.detect_and_file(sched, modes=["aram"], delta_floor=floor)
    assert sched.filed == []
    assert out["below_threshold"] == 1


@pytest.mark.parametrize("floor", ["10", None, float("nan"), 2.5, -1, True])
def test_junk_sample_floor_uses_the_default(cd_file, monkeypatch, floor):
    seen = _trends(monkeypatch, [_entry(sample=10), _entry("Ahri",
                                                           sample=9)])
    sched = FakeScheduler()
    out = det.detect_and_file(sched, modes=["aram"], sample_floor=floor)
    assert [f["payload"]["champion"] for f in sched.filed] == ["Jinx"]
    assert out["below_threshold"] == 1
    assert set(seen) == {det.COLD_SAMPLE_FLOOR}


def test_valid_custom_knobs_are_honoured(cd_file, monkeypatch):
    seen = _trends(monkeypatch, [_entry(delta=-0.6, sample=6,
                                        baseline=3.0, recent=2.4)])
    sched = FakeScheduler()
    det.detect_and_file(sched, modes=["aram"], delta_floor=0.5,
                        sample_floor=6, cooldown_hours=0)
    det.detect_and_file(sched, modes=["aram"], delta_floor=0.5,
                        sample_floor=6, cooldown_hours=0)
    assert len(sched.filed) == 2
    assert set(seen) == {6}
