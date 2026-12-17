"""Second true-audit pass (s144 lane true-audit cycle 650, S144-T-2648) of
agents/agent4_coach_mentor/insight_detector.py. First pass: cycle 151
(tests/test_insight_detector_true_audit_s144t151.py, RM-1886..RM-1892).

Each defect below had a test RED against the pre-pass module:

- a scope value too large for str() (an int past the 4300-digit
  conversion limit in ``data["hour"]``) raised ValueError out of the
  pass from ``_cooldown_key``, though the module promises a malformed
  insight is counted and never raises;
- the cooldown key took ``data[field]`` verbatim: an integral float hour
  (5.0) keyed apart from the int hour (5), so the same insight was
  re-filed inside its cooldown when the producer's number type flipped,
  and a long string or nested value made the key (and the stored file
  entry) unbounded;
- the cooldown file was never pruned: every key ever filed was rewritten
  on every save forever (the live file held only expired stamps), with
  no cap on its entry count;
- the cooldown file was read whole on every pass, whatever its size;
- the payload scrub was shallow: a non-finite float nested in ``data``
  reached the scheduler, so its persisted payload was not strict JSON.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

import agents.agent4_coach_mentor.insight_detector as det

if TYPE_CHECKING:
    from pathlib import Path


class FakeScheduler:
    def __init__(self) -> None:
        self.filed: list = []

    def file_task(self, *, op, owner_agent, priority, categories, payload,
                  user_override):
        t = type("T", (), {})()
        t.id = f"fake-{len(self.filed) + 1}"
        self.filed.append(payload)
        return t


def _ins(data, type_="worst_hour", severity=0.8, mode="aram",
         message="Slump") -> dict:
    return {"type": type_, "severity": severity, "mode": mode,
            "message": message, "data": data}


@pytest.fixture
def cd_file(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "insight_cooldowns.json"
    monkeypatch.setattr(det, "COOLDOWN_FILE", path)
    return path


def _digest(monkeypatch, by_mode: dict) -> None:
    def fake(mode=None, since_iso=None, top_n=5):
        return {"mode": mode, "insights": by_mode.get(mode, [])}

    monkeypatch.setattr(det, "coaching_digest", fake)


def _strict(obj) -> str:
    return json.dumps(obj, allow_nan=False)


# -- scope value in the cooldown key ----------------------------------

def test_huge_int_scope_value_never_raises(cd_file, monkeypatch):
    _digest(monkeypatch, {"aram": [_ins({"hour": 10 ** 5000})]})
    sched = FakeScheduler()
    out = det.detect_insights_and_file(sched, modes=("aram",))
    assert [f["key"] for f in out["filed"]] == ["worst_hour:aram:hour=?"]
    # the filed payload is serialisable (the huge int is not passed on)
    _strict(sched.filed[0])


def test_integral_float_scope_keys_like_the_int(cd_file, monkeypatch):
    _digest(monkeypatch, {"aram": [_ins({"hour": 5})]})
    sched = FakeScheduler()
    det.detect_insights_and_file(sched, modes=("aram",))
    _digest(monkeypatch, {"aram": [_ins({"hour": 5.0})]})
    out = det.detect_insights_and_file(sched, modes=("aram",))
    assert len(sched.filed) == 1
    assert [s["key"] for s in out["skipped_cooldown"]] == [
        "worst_hour:aram:hour=5"]


@pytest.mark.parametrize(("value", "shown"), [
    (True, "?"), (None, "?"), ({"a": 1}, "?"), ([1, 2], "?"),
    (float("nan"), "?"), (2.5, "2.5"), ("long", "long"),
    ("x" * 5000, "x" * 64), ("a\nb", "a b"), (10 ** 30, "?"),
])
def test_scope_value_is_normalised_and_bounded(value, shown):
    key = det._cooldown_key({"type": "bad_duration", "mode": "aram",
                             "data": {"tier": value}})
    assert key == f"bad_duration:aram:tier={shown}"


# -- cooldown store retention -----------------------------------------

def test_save_prunes_expired_stamps(cd_file, monkeypatch):
    now = datetime.now(timezone.utc)
    stale = (now - timedelta(days=8)).isoformat()
    fresh = (now - timedelta(hours=30)).isoformat()
    cd_file.write_text(json.dumps({"old:aram": stale, "recent:aram": fresh}),
                       encoding="utf-8")
    _digest(monkeypatch, {"aram": [_ins({"hour": 3})]})
    det.detect_insights_and_file(FakeScheduler(), modes=("aram",))
    saved = json.loads(cd_file.read_text(encoding="utf-8"))
    assert set(saved) == {"recent:aram", "worst_hour:aram:hour=3"}


def test_retention_covers_a_longer_cooldown(cd_file, monkeypatch):
    now = datetime.now(timezone.utc)
    old = (now - timedelta(days=9)).isoformat()
    cd_file.write_text(json.dumps({"long:aram": old}), encoding="utf-8")
    _digest(monkeypatch, {"aram": [_ins({"hour": 3})]})
    det.detect_insights_and_file(FakeScheduler(), modes=("aram",),
                                 cooldown_hours=24 * 10)
    saved = json.loads(cd_file.read_text(encoding="utf-8"))
    assert "long:aram" in saved


def test_saved_store_is_capped_keeping_newest(cd_file, monkeypatch):
    monkeypatch.setattr(det, "_MAX_ENTRIES", 3)
    now = datetime.now(timezone.utc)
    cd_file.write_text(json.dumps({
        f"k{i}": (now - timedelta(hours=i + 1)).isoformat()
        for i in range(6)}), encoding="utf-8")
    _digest(monkeypatch, {"aram": [_ins({"hour": 3})]})
    det.detect_insights_and_file(FakeScheduler(), modes=("aram",))
    saved = json.loads(cd_file.read_text(encoding="utf-8"))
    assert set(saved) == {"worst_hour:aram:hour=3", "k0", "k1"}


# -- cooldown file read cap -------------------------------------------

def test_oversize_cooldown_file_reads_as_empty(cd_file, monkeypatch):
    now = datetime.now(timezone.utc).isoformat()
    text = json.dumps({"worst_hour:aram:hour=3": now})
    monkeypatch.setattr(det, "_MAX_FILE_BYTES", len(text) + 8)
    # valid JSON padded past the cap: even the truncated read parses, so
    # only the size check can refuse it
    cd_file.write_text(text + " " * 64, encoding="utf-8")
    assert det._load_cooldowns() == {}


def test_cooldown_file_at_cap_still_loads(cd_file, monkeypatch):
    now = datetime.now(timezone.utc).isoformat()
    text = json.dumps({"a": now})
    monkeypatch.setattr(det, "_MAX_FILE_BYTES", len(text.encode()))
    cd_file.write_text(text, encoding="utf-8")
    assert det._load_cooldowns() == {"a": now}


# -- deep payload scrub -------------------------------------------------

def test_nested_non_finite_float_is_scrubbed(cd_file, monkeypatch):
    data = {"hour": 3, "detail": {"rate": float("inf"),
                                  "series": [1.0, float("nan"),
                                             {"x": -math.inf}]}}
    _digest(monkeypatch, {"aram": [_ins(data)]})
    sched = FakeScheduler()
    det.detect_insights_and_file(sched, modes=("aram",))
    got = sched.filed[0]["data"]
    assert got == {"hour": 3, "detail": {"rate": None,
                                         "series": [1.0, None, {"x": None}]}}
    _strict(sched.filed[0])


def test_deep_nesting_is_cut_not_raised(cd_file, monkeypatch):
    deep: dict = {"v": 1}
    for _ in range(50):
        deep = {"n": deep}
    _digest(monkeypatch, {"aram": [_ins({"hour": 3, "deep": deep})]})
    sched = FakeScheduler()
    det.detect_insights_and_file(sched, modes=("aram",))
    _strict(sched.filed[0])
    depth, node = 0, sched.filed[0]["data"]["deep"]
    while isinstance(node, dict):
        node, depth = node.get("n"), depth + 1
    assert depth <= det._MAX_DATA_DEPTH


def test_input_data_is_not_mutated(cd_file, monkeypatch):
    inner = {"rate": float("nan")}
    _digest(monkeypatch, {"aram": [_ins({"hour": 3, "inner": inner})]})
    det.detect_insights_and_file(FakeScheduler(), modes=("aram",))
    assert math.isnan(inner["rate"])
