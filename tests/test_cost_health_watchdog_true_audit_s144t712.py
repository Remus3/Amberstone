"""tools/cost_health_watchdog.py first true-audit pass (S144-T-2860..2865).

The watchdog reads three files RC does not guarantee the shape of - the
daemon health file, the day spend ledgers and its own persisted state - and
every finding below is a merely WRONG input that used to end the run in a
traceback (exit 1, the same code as a real breach, with no state written and
no log line) or poison the persisted state with non-strict JSON:

  S144-T-2860  a JSON document of the wrong top-level type (a list, a number,
               null) in health.json, a ledger or the state file.
  S144-T-2861  a by_purpose block or entry that is not a dict, or a non-numeric
               / non-finite usd, in classify and the lane math.
  S144-T-2862  pid_change_ts holding a non-number, a bool, a non-finite or a
               FUTURE stamp (a future stamp never left the window, so one
               clock-skewed run pinned a flap count forever).
  S144-T-2863  a non-finite pid / timestamp carried into the state file as the
               bare NaN / Infinity token (invalid JSON per RFC 8259).
  S144-T-2864  incidents that is not a list (a string was split into chars).
  S144-T-2865  main read date.today() twice, so a run straddling midnight
               compared one day's total with the next day's lanes.
"""
import importlib.util
import json
import math
from datetime import date
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "chw_ta712",
    str(Path(__file__).parent.parent / "tools" / "cost_health_watchdog.py"),
)
chw = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(chw)


def _dump(p: Path, obj) -> None:
    p.write_text(json.dumps(obj), encoding="utf-8")


def _strict_load(text: str):
    def _reject(tok):
        raise ValueError("non-strict JSON token " + tok)
    return json.loads(text, parse_constant=_reject)


# ---- S144-T-2860: wrong top-level type -------------------------------------

@pytest.mark.parametrize("doc", [[1, 2], 7, None, "x"])
def test_health_file_of_wrong_type_reads_as_no_health(tmp_path, doc):
    p = tmp_path / "health.json"
    _dump(p, doc)
    h = chw.probe_health(p)
    assert h["ok"] is False
    assert h["pid"] is None


@pytest.mark.parametrize("doc", [[1, 2], 7, None])
def test_ledger_of_wrong_type_is_skipped_not_a_traceback(tmp_path, doc):
    for d in ("01", "02", "03"):
        _dump(tmp_path / f"2026-05-{d}.json", {"total_usd": 1.0})
    _dump(tmp_path / "2026-05-04.json", doc)        # corrupt prior day
    _dump(tmp_path / "2026-05-09.json", doc)        # corrupt today
    r = chw.spend_baseline(tmp_path, "2026-05-09")
    assert r["today_usd"] == 0.0
    assert r["samples"] == 3
    assert r["by_purpose"] == {}
    lanes = chw.lane_cost_signals(tmp_path, "2026-05-09")
    assert lanes["lanes"] == {}


def test_state_file_of_wrong_type_does_not_crash_main(tmp_path, monkeypatch):
    monkeypatch.setattr(chw, "_HEALTH", tmp_path / "health.json")
    _dump(tmp_path / "health.json", {"pid": 10, "alive": True,
                                      "last_reload_ok": True})
    state = tmp_path / "state.json"
    _dump(state, [1, 2, 3])
    spend = tmp_path / "spend"
    spend.mkdir()
    rc = chw.main(["--spend-dir", str(spend), "--state", str(state)])
    assert rc == 0
    st = _strict_load(state.read_text(encoding="utf-8"))
    assert st["last_pid"] == 10


def test_main_reads_the_health_path_at_call_time(tmp_path, monkeypatch):
    # probe_health's default was bound at import, so a monkeypatched _HEALTH
    # was ignored and main always read the import-time path.
    monkeypatch.setattr(chw, "_HEALTH", tmp_path / "health.json")
    _dump(tmp_path / "health.json", {"pid": 4242, "alive": True,
                                      "last_reload_ok": True})
    spend = tmp_path / "spend"
    spend.mkdir()
    state = tmp_path / "state.json"
    chw.main(["--spend-dir", str(spend), "--state", str(state)])
    st = json.loads(state.read_text(encoding="utf-8"))
    assert st["health"]["pid"] == 4242


# ---- S144-T-2861: by_purpose shape and non-finite usd ----------------------

def test_non_dict_by_purpose_block_is_ignored(tmp_path):
    _dump(tmp_path / "2026-05-09.json",
          {"total_usd": 1.0, "by_purpose": [["vision_relay", 1]]})
    r = chw.spend_baseline(tmp_path, "2026-05-09")
    assert r["by_purpose"] == {}
    assert chw.lane_cost_signals(tmp_path, "2026-05-09")["lanes"] == {}


def test_non_dict_purpose_entry_is_skipped_in_lane_math(tmp_path):
    _dump(tmp_path / "2026-05-09.json",
          {"total_usd": 1.0,
           "by_purpose": {"bad": 3, "good": {"usd": 1.0, "calls": 10}}})
    lanes = chw.lane_cost_signals(tmp_path, "2026-05-09")["lanes"]
    assert list(lanes) == ["good"]
    assert lanes["good"]["calls_today"] == 10


def test_classify_skips_non_dict_entries():
    r = chw.classify({"bad": 5, "tft_coach": {"usd": 0.4}})
    assert r["hot_purpose"] == "tft_coach"


def test_classify_survives_a_non_numeric_usd():
    r = chw.classify({"aram_coach": {"usd": "lots"},
                      "tft_coach": {"usd": 0.4}})
    assert r["hot_purpose"] == "tft_coach"


def test_classify_never_picks_a_nan_usd_as_hot():
    # max() over a NaN key is order-dependent: NaN first wins every compare.
    r = chw.classify({"aram_coach": {"usd": float("nan")},
                      "tft_coach": {"usd": 0.4}})
    assert r["hot_purpose"] == "tft_coach"


def test_classify_of_only_junk_reports_no_data():
    r = chw.classify({"a": 1, "b": None})
    assert r["hot_purpose"] is None


def test_classify_of_a_non_dict_reports_no_data():
    r = chw.classify([("a", {"usd": 1.0})])
    assert r["hot_purpose"] is None


# ---- S144-T-2862: pid_change_ts hygiene ------------------------------------

def test_non_list_pid_change_ts_is_reset():
    r = chw.detect_flap({"pid_change_ts": "abc", "last_pid": 1},
                        {"pid": 1, "alive": True, "last_reload_ok": True},
                        1000.0)
    assert r["pid_change_ts"] == []
    assert r["flap"] is False


def test_junk_stamps_are_dropped():
    now = 10_000.0
    r = chw.detect_flap(
        {"pid_change_ts": ["x", None, True, float("nan"), float("inf"),
                           now - 10],
         "last_pid": 1},
        {"pid": 1, "alive": True, "last_reload_ok": True}, now)
    assert r["pid_change_ts"] == [now - 10]


def test_future_stamps_are_dropped_so_skew_cannot_pin_a_flap():
    now = 10_000.0
    far = now + 10 * 365 * 86400.0
    r = chw.detect_flap({"pid_change_ts": [far, far, far], "last_pid": 1},
                        {"pid": 1, "alive": True, "last_reload_ok": True},
                        now)
    assert r["pid_change_ts"] == []
    assert r["flap"] is False


# ---- S144-T-2863: non-finite values never reach the state file -------------

def test_nan_pid_and_nan_stamps_never_reach_the_state(tmp_path, monkeypatch):
    health = tmp_path / "health.json"
    health.write_text('{"pid": NaN, "alive": true, "last_reload_ok": true,'
                      ' "updated_at": Infinity}', encoding="utf-8")
    monkeypatch.setattr(chw, "_HEALTH", health)
    state = tmp_path / "state.json"
    state.write_text('{"last_pid": Infinity, "pid_change_ts": [NaN],'
                     ' "incidents": []}', encoding="utf-8")
    spend = tmp_path / "spend"
    spend.mkdir()
    chw.main(["--spend-dir", str(spend), "--state", str(state)])
    st = _strict_load(state.read_text(encoding="utf-8"))
    assert st["last_pid"] is None
    assert st["pid_change_ts"] == []
    assert st["health"]["pid"] is None


def test_non_finite_numeric_updated_at_has_no_age():
    assert chw._age_s(float("nan")) is None
    assert chw._age_s(float("inf")) is None
    assert chw._age_s(True) is None


# ---- S144-T-2864: incidents shape ------------------------------------------

def test_non_list_incidents_is_reset_not_split(tmp_path, monkeypatch):
    monkeypatch.setattr(chw, "_HEALTH", tmp_path / "health.json")
    _dump(tmp_path / "health.json", {"pid": 1, "alive": True,
                                      "last_reload_ok": True})
    state = tmp_path / "state.json"
    _dump(state, {"incidents": "abc", "last_pid": 1})
    spend = tmp_path / "spend"
    spend.mkdir()
    chw.main(["--spend-dir", str(spend), "--state", str(state)])
    st = json.loads(state.read_text(encoding="utf-8"))
    assert st["incidents"] == []


# ---- S144-T-2865: one day per run ------------------------------------------

def test_main_reads_today_once(tmp_path, monkeypatch):
    days = iter([date(2026, 5, 9), date(2026, 5, 10)])

    class _D(date):
        @classmethod
        def today(cls):
            return next(days)

    monkeypatch.setattr(chw, "date", _D)
    monkeypatch.setattr(chw, "_HEALTH", tmp_path / "health.json")
    _dump(tmp_path / "health.json", {"pid": 1, "alive": True,
                                      "last_reload_ok": True})
    seen = []
    real_sb, real_lc = chw.spend_baseline, chw.lane_cost_signals
    monkeypatch.setattr(chw, "spend_baseline",
                        lambda d, t: (seen.append(t), real_sb(d, t))[1])
    monkeypatch.setattr(chw, "lane_cost_signals",
                        lambda d, t: (seen.append(t), real_lc(d, t))[1])
    spend = tmp_path / "spend"
    spend.mkdir()
    chw.main(["--spend-dir", str(spend), "--state", str(tmp_path / "s.json")])
    assert seen == ["2026-05-09", "2026-05-09"]


def test_percentile_rejects_a_nan_pct():
    with pytest.raises(ValueError, match="pct must be finite"):
        chw.percentile([1.0, 2.0], float("nan"))


def test_percentile_ignores_non_finite_samples():
    assert chw.percentile([1.0, float("nan"), 2.0, 3.0], 100) == 3.0
    assert math.isfinite(chw.percentile([float("inf"), 1.0], 100))


def test_a_carried_nan_inside_an_old_incident_is_written_as_null(
        tmp_path, monkeypatch):
    monkeypatch.setattr(chw, "_HEALTH", tmp_path / "health.json")
    _dump(tmp_path / "health.json", {"pid": 1, "alive": True,
                                      "last_reload_ok": True})
    state = tmp_path / "state.json"
    state.write_text('{"last_pid": 1, "incidents": [{"today_usd": NaN}]}',
                     encoding="utf-8")
    spend = tmp_path / "spend"
    spend.mkdir()
    chw.main(["--spend-dir", str(spend), "--state", str(state)])
    st = _strict_load(state.read_text(encoding="utf-8"))
    assert st["incidents"] == [{"today_usd": None}]


def test_stdout_report_is_strict_json(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(chw, "_HEALTH", tmp_path / "health.json")
    _dump(tmp_path / "health.json", {"pid": 1, "alive": True,
                                      "last_reload_ok": True})
    spend = tmp_path / "spend"
    spend.mkdir()
    chw.main(["--spend-dir", str(spend), "--state", str(tmp_path / "s.json")])
    out = capsys.readouterr().out.strip().splitlines()[-1]
    assert _strict_load(out)["breached"] is False


@pytest.mark.parametrize("raw", [5, 2.5, {"a": 1}])
def test_non_iterable_or_mapping_pid_change_ts_is_reset(raw):
    r = chw.detect_flap({"pid_change_ts": raw, "last_pid": 1},
                        {"pid": 1, "alive": True, "last_reload_ok": True},
                        1000.0)
    assert r["pid_change_ts"] == []


@pytest.mark.parametrize("pid", [float("nan"), float("inf"), True])
def test_probe_health_reports_a_non_finite_or_bool_pid_as_none(tmp_path, pid):
    p = tmp_path / "health.json"
    p.write_text(json.dumps({"pid": pid, "alive": True}), encoding="utf-8")
    assert chw.probe_health(p)["pid"] is None


def test_numeric_incidents_is_reset_not_a_traceback(tmp_path, monkeypatch):
    monkeypatch.setattr(chw, "_HEALTH", tmp_path / "health.json")
    _dump(tmp_path / "health.json", {"pid": 1, "alive": True,
                                      "last_reload_ok": True})
    state = tmp_path / "state.json"
    _dump(state, {"incidents": 5, "last_pid": 1})
    spend = tmp_path / "spend"
    spend.mkdir()
    assert chw.main(["--spend-dir", str(spend), "--state", str(state)]) == 0
    assert json.loads(state.read_text(encoding="utf-8"))["incidents"] == []
