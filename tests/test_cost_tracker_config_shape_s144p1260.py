"""S144-P-1260 - core/cost_tracker.py reads each spend config value through a vetted shape.

``CostTracker`` reads three keys off its merged config (S144-P-1235 / S144-P-1238): the daily
cap ``daily_budget_usd``, the banner threshold ``warn_at_fraction`` and the kill-switch list
``disabled_coaches``. Measured 2026-12-16 on lane/repo HEAD 00269a74e2 with fake config
providers:

- ``"daily_budget_usd": true`` read as a 1.0 USD cap (``float(True)``), so a JSON boolean
  silently enforced a one-dollar spend cap.
- ``"warn_at_fraction"`` true read as 1.0 and NaN / Infinity read as themselves, so the banner
  never turned ``warn`` (``cur >= budget * nan`` is always false) and no log line said why.
- ``"disabled_coaches": 5`` raised TypeError out of ``coach_disabled`` / ``gate_disabled`` /
  ``gates_state``. Every live caller swallows it and coaches anyway (the kill switch failed
  OPEN) and the Settings gate list could not be built.
- ``"disabled_coaches": "vision"`` was iterated as characters, so ``vision`` stayed enabled
  while ``v`` / ``i`` / ``s`` read as disabled, and ``set_coach_disabled`` PERSISTED the
  character list back to config/coach_settings.json.

Rules now: a bool or a non-finite cap is malformed and reads as unlimited (logged), as any
other malformed cap already did; a bool, non-finite or unparseable warn fraction reads as the
0.75 default (logged); ``disabled_coaches`` is honoured only as a JSON list, and any other
shape reads as empty (logged), matching the boot validator, which types the key "array". A
toggle over a non-list value writes a fresh list. A well-formed value reads exactly as before.
"""

from __future__ import annotations

import json
import logging

import pytest

from core import cost_tracker as ct


def _tracker(tmp_path, cfg, spend=0.0):
    t = ct.CostTracker(config_provider=lambda: cfg, spend_dir=tmp_path / "spend")
    t.daily_spend = lambda: {"total_usd": spend}
    return t


# --- daily_budget_usd -----------------------------------------------------

@pytest.mark.parametrize("raw", [True, False, float("nan"), float("inf"),
                                 float("-inf"), "nan", "inf", [1], {"a": 1}])
def test_a_malformed_budget_reads_as_unlimited(tmp_path, raw):
    t = _tracker(tmp_path, {"daily_budget_usd": raw}, spend=50.0)
    assert t._budget_usd() == 0.0
    assert t.allow_call() is True
    assert t.banner_state() == "ok"


def test_a_true_budget_logs_why_it_is_ignored(tmp_path, caplog):
    t = _tracker(tmp_path, {"daily_budget_usd": True})
    with caplog.at_level(logging.WARNING, logger=ct._log.name):
        assert t._budget_usd() == 0.0
    assert "daily_budget_usd" in caplog.text


@pytest.mark.parametrize(("raw", "want"), [(5, 5.0), (2.5, 2.5), ("5", 5.0),
                                           (-3, 0.0), (0, 0.0), (None, 0.0)])
def test_a_usable_budget_reads_as_before(tmp_path, raw, want):
    """Positive control: numbers and numeric text keep their old reading."""
    assert _tracker(tmp_path, {"daily_budget_usd": raw})._budget_usd() == want


def test_the_cap_still_blocks_at_the_budget(tmp_path):
    assert _tracker(tmp_path, {"daily_budget_usd": 10}, spend=10.0).allow_call() is False
    assert _tracker(tmp_path, {"daily_budget_usd": 10}, spend=9.0).allow_call() is True


# --- warn_at_fraction -----------------------------------------------------

@pytest.mark.parametrize("raw", [True, False, float("nan"), float("inf"),
                                 float("-inf"), "nan", "inf", "abc", None, [0.5]])
def test_a_malformed_warn_fraction_reads_as_the_default(tmp_path, raw):
    cfg = {"daily_budget_usd": 10, "warn_at_fraction": raw}
    assert _tracker(tmp_path, cfg, spend=8.0).banner_state() == "warn"
    assert _tracker(tmp_path, cfg, spend=7.0).banner_state() == "ok"


def test_a_nan_warn_fraction_logs_why_it_is_ignored(tmp_path, caplog):
    t = _tracker(tmp_path, {"daily_budget_usd": 10, "warn_at_fraction": float("nan")}, 1.0)
    with caplog.at_level(logging.WARNING, logger=ct._log.name):
        t.banner_state()
    assert "warn_at_fraction" in caplog.text


@pytest.mark.parametrize(("raw", "spend", "want"), [
    (0.5, 5.0, "warn"), (0.5, 4.0, "ok"), ("0.5", 5.0, "warn"),
    (0.9, 8.0, "ok"), (1, 9.9, "ok"), (1, 10.0, "over"),
])
def test_a_usable_warn_fraction_reads_as_before(tmp_path, raw, spend, want):
    """Positive control: a number or numeric text sets the threshold."""
    cfg = {"daily_budget_usd": 10, "warn_at_fraction": raw}
    assert _tracker(tmp_path, cfg, spend=spend).banner_state() == want


def test_an_absent_warn_fraction_uses_the_default_silently(tmp_path, caplog):
    t = _tracker(tmp_path, {"daily_budget_usd": 10}, spend=7.5)
    with caplog.at_level(logging.WARNING, logger=ct._log.name):
        assert t.banner_state() == "warn"
    assert "warn_at_fraction" not in caplog.text


# --- disabled_coaches -----------------------------------------------------

@pytest.mark.parametrize("raw", [5, 1.5, True, "vision", {"vision": 1}])
def test_a_non_list_kill_switch_reads_as_empty(tmp_path, raw):
    t = _tracker(tmp_path, {"disabled_coaches": raw})
    for gate in ("vision", "v", "i", "tft", "sr"):
        assert t.coach_disabled(gate) is False, gate
        assert t.gate_disabled(gate) is False, gate
    state = t.gates_state()
    assert set(state) == set(ct.GATES)
    assert not any(row["disabled"] for row in state.values())


def test_a_non_list_kill_switch_logs_why_it_is_ignored(tmp_path, caplog):
    t = _tracker(tmp_path, {"disabled_coaches": "vision"})
    with caplog.at_level(logging.WARNING, logger=ct._log.name):
        t.coach_disabled("vision")
    assert "disabled_coaches" in caplog.text


@pytest.mark.parametrize("raw", [None, [], ["Vision", "tft"]])
def test_a_list_kill_switch_reads_as_before(tmp_path, raw, caplog):
    """Positive control: a JSON list (or absence) is honoured case-blind, unlogged."""
    t = _tracker(tmp_path, {"disabled_coaches": raw})
    want = bool(raw)
    with caplog.at_level(logging.WARNING, logger=ct._log.name):
        assert t.coach_disabled("vision") is want
        assert t.gate_disabled("TFT") is want
        assert t.coach_disabled("sr") is False
    assert "disabled_coaches" not in caplog.text


def _point_writer_at(monkeypatch, tmp_path, doc):
    path = tmp_path / "coach_settings.json"
    path.write_bytes(json.dumps(doc).encode("ascii"))
    monkeypatch.setattr(ct, "_COACH_CFG", path)
    return path


@pytest.mark.parametrize("raw", ["vision", 5, {"vision": 1}, None])
def test_a_toggle_over_a_non_list_writes_a_fresh_list(tmp_path, monkeypatch, raw):
    path = _point_writer_at(monkeypatch, tmp_path, {"disabled_coaches": raw, "keep": 1})
    t = _tracker(tmp_path, {})
    assert t.set_coach_disabled("tft", True) == ["tft"]
    doc = json.loads(path.read_bytes())
    assert doc == {"disabled_coaches": ["tft"], "keep": 1}


def test_a_toggle_over_a_list_keeps_its_entries(tmp_path, monkeypatch):
    """Positive control: an existing list is extended / pruned as before."""
    path = _point_writer_at(monkeypatch, tmp_path, {"disabled_coaches": ["Vision", "sr"]})
    t = _tracker(tmp_path, {})
    assert t.set_coach_disabled("tft", True) == ["Vision", "sr", "tft"]
    assert t.set_coach_disabled("vision", False) == ["sr", "tft"]
    assert json.loads(path.read_bytes())["disabled_coaches"] == ["sr", "tft"]
