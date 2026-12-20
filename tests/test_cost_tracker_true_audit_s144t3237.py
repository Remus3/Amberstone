"""core/cost_tracker.py true-audit (S144-T-3237 .. S144-T-3240).

- 3237: one malformed ledger value (null, a string, NaN, a list bucket) raised
  out of `record_call` on every later call, so nothing more was booked that
  day, and out of `allow_call`, whose callers treat a raise as "allowed".
- 3238: a ledger, sidecar or config file that could not be OPENED read as
  empty, so the next write replaced the day with one call, and a kill switch
  read as off.
- 3239: the per-match snapshot carried no day, so the first boundary after
  midnight subtracted yesterday's spend from today's.
- 3240: a coach toggle over an unreadable or broken coach_settings.json
  replaced every other setting in it, and two toggles at once lost one.
"""
from __future__ import annotations

import json
import threading
from datetime import date
from pathlib import Path

import pytest

from core import cost_tracker as ct
from tests._timing_budget import fleet_test_guard

DAY = "2026-12-18"
MODEL = "claude-haiku-4-5"  # 1.00 USD per 1M input tokens


@pytest.fixture
def tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ct.CostTracker:
    monkeypatch.setattr(ct, "_local_today", lambda: date.fromisoformat(DAY))
    return ct.CostTracker(
        config_provider=lambda: {"daily_budget_usd": 2.0}, spend_dir=tmp_path)


def _bucket(usd: float = 1.5) -> dict:
    return {"calls": 3, "usd": usd, "tokens_in": 10, "tokens_out": 20,
            "cache_in": 30, "cache_write": 40}


def _ledger(**over: object) -> dict:
    base = {"date": DAY, "total_usd": 1.5, "calls": 3, "tokens_in": 10,
            "tokens_out": 20, "cache_in": 30, "cache_write": 40,
            "by_model": {MODEL: _bucket()},
            "by_purpose": {"sr_coach": {"calls": 3, "usd": 1.5, "tokens": 100}}}
    base.update(over)
    return base


def _put(tracker: ct.CostTracker, payload: object, name: str = f"{DAY}.json") -> Path:
    path = tracker._spend_dir / name
    path.write_bytes(json.dumps(payload).encode("utf-8"))
    return path


def _get(tracker: ct.CostTracker, name: str = f"{DAY}.json") -> dict:
    return json.loads((tracker._spend_dir / name).read_bytes())


def _book(tracker: ct.CostTracker) -> dict:
    return tracker.record_call(model=MODEL, input_tokens=100_000, purpose="sr_coach")


def _deny_reads(monkeypatch: pytest.MonkeyPatch, target: Path, times: int) -> list:
    """Make the first `times` reads of `target` fail as a share violation."""
    real = Path.read_bytes
    seen: list = []

    def fake(self: Path) -> bytes:
        if self == target:
            seen.append(1)
            if len(seen) <= times:
                raise PermissionError(13, "in use")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", fake)
    return seen


# --- S144-T-3237: malformed values ---------------------------------------

JUNK = [None, "x", "1.5", float("nan"), float("inf"), -4, True, [], {}, 10 ** 400]


@pytest.mark.parametrize("junk", JUNK, ids=lambda j: repr(j)[:12])
def test_malformed_total_is_rebuilt_from_the_model_rows(tracker, junk) -> None:
    _put(tracker, _ledger(total_usd=junk))
    assert tracker.daily_spend()["total_usd"] == pytest.approx(1.5)
    assert _book(tracker)["total_usd"] == pytest.approx(1.6)
    assert _get(tracker)["total_usd"] == pytest.approx(1.6)


def test_malformed_total_still_closes_the_cap(tracker) -> None:
    _put(tracker, _ledger(total_usd=None, by_model={MODEL: _bucket(2.5)}))
    assert tracker.allow_call() is False
    assert tracker.banner_state() == "over"


@pytest.mark.parametrize("field", ["calls", "tokens_in", "tokens_out",
                                   "cache_in", "cache_write"])
@pytest.mark.parametrize("junk", [None, "x", -1])
def test_malformed_counter_is_rebuilt(tracker, field, junk) -> None:
    _put(tracker, _ledger(**{field: junk}))
    assert tracker.daily_spend()[field] == _bucket()[field]
    _book(tracker)
    assert _get(tracker)["calls"] == 4


@pytest.mark.parametrize("section", ["by_model", "by_purpose"])
@pytest.mark.parametrize("junk", [None, [], "x", 7])
def test_malformed_section_reads_as_empty(tracker, section, junk) -> None:
    _put(tracker, _ledger(**{section: junk}))
    assert tracker.daily_spend()[section] == {}
    _book(tracker)
    key = MODEL if section == "by_model" else "sr_coach"
    assert _get(tracker)[section][key]["calls"] == 1
    assert _get(tracker)["total_usd"] == pytest.approx(1.6)


def test_malformed_bucket_and_bucket_field_do_not_stop_booking(tracker) -> None:
    _put(tracker, _ledger(
        by_model={MODEL: {"calls": None, "usd": "x"}, "other": 5},
        by_purpose={"sr_coach": {"calls": 2, "usd": None, "tokens": "y"}}))
    _book(tracker)
    got = _get(tracker)
    assert got["by_model"] == {MODEL: {
        "calls": 1, "usd": pytest.approx(0.1), "tokens_in": 100_000,
        "tokens_out": 0, "cache_in": 0, "cache_write": 0}}
    assert got["by_purpose"]["sr_coach"] == {
        "calls": 3, "usd": pytest.approx(0.1), "tokens": 100_000}


def test_a_good_ledger_reads_back_unchanged(tracker) -> None:
    # A purpose row with no "tokens" key predates the field and must keep
    # reading that way (tools/repair_spend_ledger.py tells the two apart).
    good = _ledger(note="kept", by_purpose={"old": {"calls": 1, "usd": 0.1}})
    _put(tracker, good)
    assert tracker.daily_spend() == good


def test_key_order_of_the_file_is_kept(tracker) -> None:
    good = _ledger()
    good = {k: good[k] for k in reversed(good)}
    path = _put(tracker, good)
    assert json.dumps(tracker.daily_spend()) == json.dumps(good)
    _book(tracker)
    got = json.loads(path.read_bytes())
    assert list(got) == list(good)
    assert list(got["by_model"][MODEL]) == list(_bucket())


def test_a_ledger_stamped_with_another_day_is_not_carried_over(tracker) -> None:
    _put(tracker, _ledger(date="2026-12-17"))
    assert _book(tracker)["total_usd"] == pytest.approx(0.1)
    assert _get(tracker)["date"] == DAY


def test_huge_integer_budget_is_malformed_not_a_raise(tmp_path) -> None:
    t = ct.CostTracker(config_provider=lambda: {"daily_budget_usd": 10 ** 400},
                       spend_dir=tmp_path)
    assert t.allow_call() is True
    assert t.banner_state() == "ok"


@pytest.mark.parametrize("rec", [
    {"matches": 5}, {"matches": {"a": 1}}, {"matches": [None, 3]},
    {"matches": [{"by_gate": None}]}, {"matches": [{"by_gate": {"sr": 4}}]},
    {"matches": [{"by_gate": {"sr": {"usd": None, "tokens": "x"}}}]},
])
def test_recent_match_avg_survives_a_malformed_sidecar(tracker, rec) -> None:
    _put(tracker, rec, "recent_matches.json")
    out = tracker.recent_match_avg()
    assert set(out) == set(ct.GATES)
    assert all(v["usd"] == 0.0 and v["tokens"] == 0 for v in out.values())


def test_boundary_heals_a_malformed_sidecar(tracker) -> None:
    _put(tracker, {"matches": 5}, "recent_matches.json")
    _put(tracker, {"by_purpose": {"sr_coach": {"usd": "x"}}}, "_match_open.json")
    _put(tracker, _ledger())
    tracker.note_match_boundary()
    recs = _get(tracker, "recent_matches.json")["matches"]
    assert [r["by_gate"] for r in recs] == [{"sr": {"usd": 1.5, "tokens": 100}}]


# --- S144-T-3238: a file that cannot be opened ----------------------------

def test_transient_read_failure_is_retried(tracker, monkeypatch) -> None:
    path = _put(tracker, _ledger())
    seen = _deny_reads(monkeypatch, path, times=2)
    assert tracker.daily_spend()["total_usd"] == 1.5
    assert len(seen) == 3


def test_unreadable_ledger_is_never_overwritten(tracker, monkeypatch, caplog) -> None:
    path = _put(tracker, _ledger())
    before = path.read_bytes()
    with monkeypatch.context() as m:
        _deny_reads(m, path, times=10 ** 6)
        with caplog.at_level("WARNING", logger="rc.cost_tracker"):
            assert _book(tracker)["usd"] == pytest.approx(0.1)
    assert path.read_bytes() == before
    assert any("not booked" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("name", [f"{DAY}.json", "_match_open.json",
                                  "recent_matches.json"])
def test_boundary_writes_nothing_when_an_input_is_unreadable(
        tracker, monkeypatch, name) -> None:
    _put(tracker, _ledger())
    _put(tracker, {"date": DAY, "by_purpose": {}}, "_match_open.json")
    _put(tracker, {"matches": [{"ts": 1, "by_gate": {}}]}, "recent_matches.json")
    names = [f"{DAY}.json", "_match_open.json", "recent_matches.json"]
    before = [(tracker._spend_dir / n).read_bytes() for n in names]
    with monkeypatch.context() as m:
        _deny_reads(m, tracker._spend_dir / name, times=10 ** 6)
        tracker.note_match_boundary()
    assert [(tracker._spend_dir / n).read_bytes() for n in names] == before


def test_kill_switch_survives_a_transient_read_failure(tmp_path, monkeypatch) -> None:
    cfg = tmp_path / "coach_settings.json"
    cfg.write_bytes(b'{"disabled_coaches": ["vision"]}')
    monkeypatch.setattr(ct, "_COACH_CFG", cfg)
    monkeypatch.setattr(ct, "_RC_CFG", tmp_path / "absent.json")
    t = ct.CostTracker(spend_dir=tmp_path / "spend")
    _deny_reads(monkeypatch, cfg, times=1)
    assert t.gate_disabled("vision") is True


# --- S144-T-3239: the per-match snapshot belongs to one day ----------------

def test_first_boundary_after_midnight_counts_all_of_today(tracker) -> None:
    _put(tracker, {"date": "2026-12-17",
                   "by_purpose": {"sr_coach": {"calls": 1, "usd": 1.0, "tokens": 60}}},
         "_match_open.json")
    _put(tracker, _ledger())
    tracker.note_match_boundary()
    rec = _get(tracker, "recent_matches.json")["matches"][-1]
    assert rec["by_gate"] == {"sr": {"usd": 1.5, "tokens": 100}}


@pytest.mark.parametrize("stamp", [{"date": DAY}, {}], ids=["dated", "legacy"])
def test_same_day_boundary_books_the_difference(tracker, stamp) -> None:
    _put(tracker, {**stamp,
                   "by_purpose": {"sr_coach": {"calls": 1, "usd": 1.0, "tokens": 60}}},
         "_match_open.json")
    _put(tracker, _ledger())
    tracker.note_match_boundary()
    rec = _get(tracker, "recent_matches.json")["matches"][-1]
    assert rec["by_gate"] == {"sr": {"usd": 0.5, "tokens": 40}}
    assert _get(tracker, "_match_open.json")["date"] == DAY


# --- S144-T-3240: the coach toggle ----------------------------------------

@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "coach_settings.json"
    path.write_bytes(b'{"model": "m", "disabled_coaches": ["sr"]}')
    monkeypatch.setattr(ct, "_COACH_CFG", path)
    return path


def test_toggle_keeps_the_other_settings(tracker, settings) -> None:
    assert tracker.set_coach_disabled("ARAM", True) == ["sr", "aram"]
    assert json.loads(settings.read_bytes()) == {
        "model": "m", "disabled_coaches": ["sr", "aram"]}


def test_toggle_creates_a_missing_file(tracker, settings) -> None:
    settings.unlink()
    assert tracker.set_coach_disabled("sr", True) == ["sr"]
    assert json.loads(settings.read_bytes()) == {"disabled_coaches": ["sr"]}


def test_toggle_refuses_an_unreadable_file(tracker, settings, monkeypatch) -> None:
    before = settings.read_bytes()
    with monkeypatch.context() as m:
        _deny_reads(m, settings, times=10 ** 6)
        with pytest.raises(OSError, match="in use"):
            tracker.set_coach_disabled("sr", False)
    assert settings.read_bytes() == before


@pytest.mark.parametrize("raw", [b'{"model": "m",', b"[1]", b"\xff\xfe",
                                 b"[" * 200_000],
                         ids=["torn", "list", "not-utf8", "too-deep"])
def test_toggle_refuses_a_broken_file(tracker, settings, raw) -> None:
    settings.write_bytes(raw)
    with pytest.raises(ValueError, match=r"coach_settings\.json"):
        tracker.set_coach_disabled("sr", False)
    assert settings.read_bytes() == raw


def test_two_toggles_at_once_both_land(tracker, settings, monkeypatch) -> None:
    """The second toggle may not read until the first one has written."""
    real = ct.atomic_write_json
    first_in_write = threading.Event()
    second_done = threading.Event()

    def slow(path: Path, payload: object) -> None:
        if not first_in_write.is_set():
            first_in_write.set()
            # With the lock the second toggle cannot finish here, so this
            # times out; without it the second one lands and is overwritten.
            second_done.wait(0.5)
        real(path, payload)

    monkeypatch.setattr(ct, "atomic_write_json", slow)
    one = threading.Thread(target=tracker.set_coach_disabled, args=("aram", True))
    one.start()
    assert first_in_write.wait(fleet_test_guard.budget(10))

    def second() -> None:
        tracker.set_coach_disabled("tft", True)
        second_done.set()

    two = threading.Thread(target=second)
    two.start()
    one.join(10)
    two.join(10)
    assert set(json.loads(settings.read_bytes())["disabled_coaches"]) == {
        "sr", "aram", "tft"}
