"""REL-8a (ADR-021 D8): the perf harness - budgets, sampler, soak math, report, inventory.

Unit tests use fakes, never the real process table. One integration test
samples this test process itself for about 2 s, skipped without psutil.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.perf import process_inventory as inv
from tools.perf import sampler as smp
from tools.perf import soak

MB = 1024 * 1024
BUDGETS = soak.load_budgets()


# ---------------------------------------------------------------- fixtures


def _rows(n, step_s, fn, name="app.exe", pid=100, t0=1_000_000.0, **extra):
    """Return n sample rows of one process; fn(t_rel) -> dict of metric overrides."""
    rows = []
    for i in range(n):
        t_rel = i * step_s
        p = {
            "pid": pid,
            "ppid": 1,
            "name": name,
            "exe": None,
            "create_time": 1.0,
            "private_bytes": 100 * MB,
            "working_set": 80 * MB,
            "handles": 400,
            "threads": 20,
            "gdi": 10,
            "user": 12,
            "cpu_pct": 0.1,
            "in_job": True,
        }
        p.update(extra)
        p.update(fn(t_rel))
        rows.append(
            {
                "schema": 1,
                "seq": i + 1,
                "t": t0 + t_rel,
                "ts": "x",
                "root_pid": pid,
                "count": 1,
                "procs": [p],
                "errors": [],
            }
        )
    return rows


def _flat(_t):
    return {}


def _leak_mb_per_h(rate):
    return lambda t: {"private_bytes": int(100 * MB + rate * MB * t / 3600.0)}


def _sawtooth(t):
    return {"private_bytes": int(100 * MB + (t % 60) / 60.0 * 10 * MB)}


# ---------------------------------------------------------------- budgets


def test_budgets_file_holds_the_initial_rel8_budgets():
    data = json.loads(soak.BUDGETS_PATH.read_text(encoding="ascii"))
    assert data["schema_version"] == 1
    # s185 C50: the first measured baseline sits beside the budgets; it never edits them.
    base = data["measured_baseline"]
    assert isinstance(base, dict)
    for key in ("date", "commit", "agent_env", "installer_mb", "cold_start_window_s",
                "active_idle_cpu_percent_avg", "quit_to_zero_processes_s",
                "leak_private_mb_per_h", "leak_handles_per_h", "verdicts"):
        assert key in base, key
    b = data["budgets"]
    assert b["cold_start_to_window_s_max"] == 4.0
    assert b["dormant_cpu_percent_avg_max"] == 0.5
    # s186 RM-2181: re-set 150 -> 215 under ADR-021 D8 Reverses-if (bare
    # Electron 45 floor 169 MB working set; fixed DORMANT measured 190.7 MB);
    # the re-set carries its measurement in the file.
    assert b["dormant_ram_mb_total_max"] == 215.0
    reset = data["budget_resets"]["dormant_ram_mb_total_max"]
    for key in ("date", "from", "to", "floor_mb", "measured_mb", "pre_fix_mb", "ruling"):
        assert key in reset, key
    assert reset["from"] == 150.0 and reset["to"] == b["dormant_ram_mb_total_max"]
    assert reset["floor_mb"] < reset["measured_mb"] < reset["to"] < reset["pre_fix_mb"]
    assert b["active_idle_cpu_percent_avg_max"] == 3.0
    assert b["quit_to_zero_processes_s_max"] == 5.0
    assert b["installer_mb_max"] == 200.0
    assert b["leak_warmup_s"] == 600
    assert b["leak_private_mb_per_h_max"] == 1.0
    assert b["leak_handles_per_h_max"] == 10.0
    assert b["leak_allow_monotonic_thread_growth"] is False


def test_load_budgets_refuses_an_unknown_schema(tmp_path):
    bad = tmp_path / "b.json"
    bad.write_text(json.dumps({"schema_version": 9, "budgets": {}}), encoding="ascii")
    with pytest.raises(ValueError, match="unsupported budgets file"):
        soak.load_budgets(bad)


# ---------------------------------------------------------------- slope math


def test_ols_slope_flat_linear_and_degenerate():
    xs = list(range(10))
    assert soak.ols_slope(xs, [5.0] * 10) == 0.0
    assert math.isclose(soak.ols_slope(xs, [2.0 * x + 1 for x in xs]), 2.0)
    assert soak.ols_slope([1], [1]) is None
    assert soak.ols_slope([3, 3, 3], [1, 2, 3]) is None
    assert math.isclose(soak.ols_slope([0, 1, None, 3], [0, 1, 99, 3]), 1.0)


def test_flat_series_passes():
    rows = _rows(2 * 360, 10, _flat)
    s = soak.analyze(rows, BUDGETS)
    assert s["verdict"] == "pass", s["breaches"]
    p = s["processes"][0]
    assert p["private_mb_per_h"] == 0.0 and p["handles_per_h"] == 0.0
    assert soak.exit_code(s) == 0


def test_linear_leak_is_measured_and_breaches():
    rows = _rows(2 * 360, 10, _leak_mb_per_h(5.0))
    s = soak.analyze(rows, BUDGETS)
    p = s["processes"][0]
    assert math.isclose(p["private_mb_per_h"], 5.0, rel_tol=0.01)
    assert s["verdict"] == "breach"
    assert any("private bytes slope" in b for b in s["breaches"])
    assert soak.exit_code(s) == 1


def test_sawtooth_gc_pattern_passes_and_is_not_monotonic():
    rows = _rows(2 * 360, 10, _sawtooth)
    s = soak.analyze(rows, BUDGETS)
    p = s["processes"][0]
    assert abs(p["private_mb_per_h"]) < BUDGETS["leak_private_mb_per_h_max"]
    assert s["verdict"] == "pass", s["breaches"]


def test_sawtooth_on_top_of_a_leak_still_breaches():
    rows = _rows(
        2 * 360,
        10,
        lambda t: {
            "private_bytes": _sawtooth(t)["private_bytes"] + int(5.0 * MB * t / 3600.0)
        },
    )
    s = soak.analyze(rows, BUDGETS)
    assert math.isclose(s["processes"][0]["private_mb_per_h"], 5.0, abs_tol=0.3)
    assert s["verdict"] == "breach"


def test_warmup_growth_is_excluded():
    def warm_then_flat(t):
        return {"private_bytes": int(100 * MB + min(t, 600) / 600.0 * 50 * MB)}

    rows = _rows(2 * 360, 10, warm_then_flat)
    assert soak.analyze(rows, BUDGETS)["verdict"] == "pass"
    assert soak.analyze(rows, BUDGETS, warmup_s=0)["verdict"] == "breach"


def test_monotonic_handle_growth_breaches_even_under_the_slope_cap():
    # +1 handle every 10 min: 6/h, under the 10/h slope cap, but it never gives back
    rows = _rows(2 * 360, 10, lambda t: {"handles": 400 + int(t // 600)})
    p = soak.analyze(rows, BUDGETS)["processes"][0]
    assert p["handles_per_h"] < BUDGETS["leak_handles_per_h_max"]
    assert p["monotonic_handles"] is True
    assert "monotonic handle growth" in p["breaches"]


def test_monotonic_thread_growth_breaches_but_one_step_does_not():
    grow = soak.analyze(
        _rows(2 * 360, 10, lambda t: {"threads": 20 + int(t // 900)}), BUDGETS
    )
    assert "monotonic thread growth" in grow["processes"][0]["breaches"]
    one = soak.analyze(
        _rows(2 * 360, 10, lambda t: {"threads": 20 + (1 if t > 3000 else 0)}), BUDGETS
    )
    assert one["processes"][0]["monotonic_threads"] is False
    assert one["verdict"] == "pass"


def test_monotonic_growth_helper():
    assert soak.monotonic_growth([1, 2, 3, 4], 3) is True
    assert soak.monotonic_growth([1, 2, 3, 2, 4], 3) is False
    assert soak.monotonic_growth([1, 1, 2, 2], 3) is False
    assert soak.monotonic_growth([1, None, 2, 3, 4], 3) is True


def test_short_window_is_inconclusive_not_pass():
    rows = _rows(7, 10, _leak_mb_per_h(100.0))
    s = soak.analyze(rows, BUDGETS, warmup_s=0)
    assert s["processes"][0]["verdict"] == "insufficient"
    assert s["verdict"] == "inconclusive"
    assert soak.exit_code(s) == 2


def test_no_rows_is_inconclusive():
    assert soak.exit_code(soak.analyze([], BUDGETS)) == 2


def test_reused_pid_starts_a_new_series():
    a = _rows(3, 10, _flat)
    b = _rows(3, 10, _flat, create_time=2.0, t0=1_000_030.0)
    series = soak.series_by_process(a + b)
    assert len(series) == 2


# ---------------------------------------------------------------- state budgets


def _state_rows(cpu, wset_mb):
    return _rows(
        2 * 360, 10, lambda t: {"cpu_pct": cpu, "working_set": int(wset_mb * MB)}
    )


def test_dormant_budget_pass_and_breach():
    ok = soak.analyze(_state_rows(0.2, 100), BUDGETS, state="dormant")
    assert ok["state"]["verdict"] == "pass" and ok["verdict"] == "pass"
    hot = soak.analyze(_state_rows(0.8, 100), BUDGETS, state="dormant")
    assert hot["verdict"] == "breach" and any("CPU" in b for b in hot["breaches"])
    fat = soak.analyze(
        _state_rows(0.2, BUDGETS["dormant_ram_mb_total_max"] + 50), BUDGETS, state="dormant"
    )
    assert fat["verdict"] == "breach" and any("RAM" in b for b in fat["breaches"])


def test_active_idle_budget_and_equal_to_cap_breaches():
    assert (
        soak.analyze(_state_rows(2.0, 400), BUDGETS, state="active_idle")["verdict"]
        == "pass"
    )
    assert (
        soak.analyze(_state_rows(3.0, 400), BUDGETS, state="active_idle")["verdict"]
        == "breach"
    )


def test_cpu_totals_sum_processes_and_skip_unprimed_rows():
    rows = _rows(2, 10, _flat)
    rows[0]["procs"][0]["cpu_pct"] = None
    rows[1]["procs"].append(dict(rows[1]["procs"][0], pid=101, cpu_pct=0.3))
    tot = soak.totals(rows)
    assert tot[0]["cpu_pct"] is None
    assert math.isclose(tot[1]["cpu_pct"], 0.4)


# ---------------------------------------------------------------- HTML report


def _fixture_jsonl(tmp_path):
    rows = _rows(2 * 360, 10, _sawtooth, name="Amber<stone>.exe")
    rows = [
        dict(r, procs=r["procs"] + [dict(r["procs"][0], pid=200, name="python.exe")])
        for r in rows
    ]
    path = tmp_path / "fixture.jsonl"
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in rows) + '{"torn', encoding="ascii"
    )
    return path


def test_html_report_is_self_contained(tmp_path):
    rows = smp.load_jsonl(_fixture_jsonl(tmp_path))
    assert len(rows) == 720  # the torn last line is skipped
    page = soak.render_html(soak.analyze(rows, BUDGETS), rows)
    assert page.startswith("<!DOCTYPE html>")
    assert page.count("<svg") >= 6 and "<polyline" in page
    assert not re.search(r"""(src|href)\s*=\s*["']?\s*(https?:)?//""", page, re.I)
    assert "http://" not in page and "https://" not in page
    assert "<script" not in page.lower() and "<link" not in page.lower()
    assert "Amber&lt;stone&gt;.exe" in page and "Amber<stone>" not in page
    page.encode("ascii")


def test_main_from_jsonl_writes_summary_and_report(tmp_path):
    src = _fixture_jsonl(tmp_path)
    rc = soak.main(["--from-jsonl", str(src), "--out-root", str(tmp_path / "perf")])
    assert rc == 0
    (out,) = list((tmp_path / "perf").iterdir())
    summary = json.loads((out / "summary.json").read_text(encoding="ascii"))
    assert summary["verdict"] == "pass" and len(summary["processes"]) == 2
    assert (out / "report.html").is_file() and (out / "samples.jsonl").is_file()


def test_main_exits_nonzero_on_a_breach(tmp_path):
    rows = _rows(2 * 360, 10, _leak_mb_per_h(5.0))
    src = tmp_path / "leak.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="ascii")
    assert (
        soak.main(["--from-jsonl", str(src), "--out-root", str(tmp_path / "perf")]) == 1
    )


def test_main_without_out_root_or_sidecar_is_a_usage_error(tmp_path, monkeypatch):
    monkeypatch.setattr(soak, "default_out_root", lambda: None)
    assert soak.main(["--from-jsonl", str(tmp_path / "none.jsonl")]) == 3


# ---------------------------------------------------------------- sampler (fakes)


class _FakeErr(Exception):
    pass


class _FakeGone(_FakeErr):
    pass


class _FakeProc:
    def __init__(self, pid, ppid, name, exe=None, private=50 * MB, cpu=8.0):
        self.pid, self._ppid, self._name, self._exe = pid, ppid, name, exe
        self._private, self._cpu = private, cpu
        self.info = {"pid": pid, "ppid": ppid, "name": name, "exe": exe}

    @contextlib.contextmanager
    def oneshot(self):
        yield

    def create_time(self):
        return 1.0

    def memory_info(self):
        return SimpleNamespace(
            rss=self._private, private=self._private, wset=self._private // 2
        )

    def ppid(self):
        return self._ppid

    def name(self):
        return self._name

    def exe(self):
        return self._exe

    def num_handles(self):
        return 300

    def num_threads(self):
        return 12

    def cpu_percent(self, _interval):
        return self._cpu


class _FakePs:
    Error = _FakeErr
    NoSuchProcess = _FakeGone

    def __init__(self, procs, conns=()):
        self.procs = {p.pid: p for p in procs}
        self.conns = list(conns)

    def process_iter(self, _attrs, ad_value=None):
        return list(self.procs.values())

    def Process(self, pid):  # noqa: N802 - psutil's name
        if pid not in self.procs:
            raise _FakeGone(pid)
        return self.procs[pid]

    def cpu_count(self):
        return 4

    def net_connections(self, kind="inet"):
        return self.conns


# The sampler resolves exe paths with the host's pathlib, so the fixture roots
# are authored for the host OS: a Windows drive path never matches under a
# POSIX Path (s187 CI: the exe_dir assertion selected nothing on Linux).
_PROGRAM_FILES = r"C:\Program Files" if os.name == "nt" else "/opt/Program Files"


def _pf(*parts):
    return str(Path(_PROGRAM_FILES).joinpath(*parts))


def _tree():
    return [
        _FakeProc(1, 0, "System"),
        _FakeProc(10, 1, "explorer.exe"),
        _FakeProc(20, 10, "Amberstone.exe", exe=_pf("Amberstone", "Amberstone.exe")),
        _FakeProc(21, 20, "Amberstone.exe", exe=_pf("Amberstone", "Amberstone.exe")),
        _FakeProc(22, 20, "python.exe", exe=_pf("Python", "python.exe")),
        _FakeProc(23, 22, "pythonw.exe", exe=_pf("Python", "pythonw.exe")),
        _FakeProc(30, 10, "notepad.exe"),
    ]


def test_select_pids_roots_matches_exe_dir_and_descendants():
    table = smp.process_table(_FakePs(_tree()))
    assert smp.select_pids(table, root_pid=22) == {22, 23}
    assert smp.select_pids(table, match=("amberSTONE",)) == {20, 21, 22, 23}
    assert smp.select_pids(table, exe_dir=_pf("Amberstone")) == {20, 21, 22, 23}
    assert smp.select_pids(table, exe_dir=_pf("Amber")) == set()
    assert smp.select_pids(table) == set()


def test_sampler_needs_a_selector():
    with pytest.raises(ValueError, match="no selector"):
        smp.Sampler(ps=_FakePs(_tree()))


def test_sampler_rows_and_cpu_priming():
    ps = _FakePs(_tree())
    s = smp.Sampler(
        root_pid=20,
        ps=ps,
        probe=lambda pid: {"gdi": 5, "user": 6, "in_job": True},
        clock=iter([100.0, 110.0]).__next__,
    )
    first = s.sample()
    assert [p["pid"] for p in first["procs"]] == [20, 21, 22, 23]
    p = first["procs"][0]
    assert p["private_bytes"] == 50 * MB and p["working_set"] == 25 * MB
    assert (
        p["handles"] == 300
        and p["threads"] == 12
        and p["gdi"] == 5
        and p["in_job"] is True
    )
    assert p["cpu_pct"] is None  # first observation primes psutil's counter
    del ps.procs[23]  # a child exits between samples
    second = s.sample()
    assert [p["pid"] for p in second["procs"]] == [20, 21, 22]
    assert second["procs"][0]["cpu_pct"] == 2.0  # 8 percent of one core / 4 CPUs
    assert second["seq"] == 2 and second["t"] == 110.0


def test_run_writes_one_row_per_tick(tmp_path):
    clock = {"t": 0.0}

    def sleep(d):
        clock["t"] += d

    s = smp.Sampler(root_pid=20, ps=_FakePs(_tree()), probe=smp._no_probe)
    out = tmp_path / "s.jsonl"
    n = smp.run(
        s, out, duration_s=30, interval_s=10, mono=lambda: clock["t"], sleep=sleep
    )
    assert n == 4
    assert len(smp.load_jsonl(out)) == 4


def test_parse_pid_self():
    assert smp.parse_pid("self") == os.getpid()
    assert smp.parse_pid("42") == 42
    assert smp.parse_pid(None) is None


# ---------------------------------------------------------------- inventory (fakes)


def _conn(ip, port, status="LISTEN", pid=20, udp=False, raddr=None):
    return SimpleNamespace(
        laddr=SimpleNamespace(ip=ip, port=port),
        raddr=raddr,
        status=status,
        type=2 if udp else 1,
        pid=pid,
    )


def test_is_loopback():
    for ip in ("127.0.0.1", "127.5.0.1", "::1", "::ffff:127.0.0.1", "localhost"):
        assert inv.is_loopback(ip), ip
    for ip in ("0.0.0.0", "::", "192.0.2.10", "100.64.0.5", "fe80::1%12", "", "bogus"):
        assert not inv.is_loopback(ip), ip


def test_listeners_and_non_loopback_detection():
    conns = [
        _conn("127.0.0.1", 8888),
        _conn("0.0.0.0", 9000),
        _conn("::", 5353, status="NONE", udp=True),
        _conn("127.0.0.1", 50000, status="ESTABLISHED", raddr=("127.0.0.1", 8888)),
        _conn("0.0.0.0", 135, pid=999),
        _conn("127.0.0.1", 8860, pid=999),
    ]
    rows = inv.listeners_from_conns(conns, pids={20}, ports=[8860])
    assert {(r["ip"], r["port"]) for r in rows} == {
        ("127.0.0.1", 8888),
        ("0.0.0.0", 9000),
        ("::", 5353),
        ("127.0.0.1", 8860),
    }
    snap = {"listeners": rows, "processes": [{"pid": 20}], "_selected": {20}}
    bad = inv.evaluate(snap, expect_empty=False)
    assert len(bad) == 2 and all("non-loopback" in b for b in bad)
    assert not any(
        ":135" in b for b in bad
    )  # another process, not selected, not watched


def test_loopback_only_tree_is_clean_and_expect_empty_flags_leftovers():
    snap = {
        "listeners": inv.listeners_from_conns([_conn("127.0.0.1", 8888)], {20}, [8888]),
        "processes": [{"pid": 20}],
        "_selected": {20},
    }
    assert inv.evaluate(snap, expect_empty=False) == []
    after_quit = inv.evaluate(snap, expect_empty=True)
    assert any("still running" in b for b in after_quit) and any(
        "port 8888" in b for b in after_quit
    )
    assert (
        inv.evaluate(
            {"listeners": [], "processes": [], "_selected": set()}, expect_empty=True
        )
        == []
    )


def test_snapshot_with_fake_ps_builds_parent_chain():
    ps = _FakePs(
        _tree(), conns=[_conn("127.0.0.1", 8888, pid=22), _conn("0.0.0.0", 445, pid=1)]
    )
    snap = inv.snapshot(
        ps=ps,
        match=("amberstone",),
        ports=[8888],
        probe=lambda pid: {"in_job": pid != 20},
    )
    assert snap["process_count"] == 4
    by_pid = {p["pid"]: p for p in snap["processes"]}
    assert by_pid[23]["parent_chain"][:3] == [
        "python.exe[22]",
        "Amberstone.exe[20]",
        "explorer.exe[10]",
    ]
    assert by_pid[20]["in_job"] is False and by_pid[21]["in_job"] is True
    assert [(r["pid"], r["port"]) for r in snap["listeners"]] == [(22, 8888)]
    assert inv.evaluate(snap, expect_empty=False) == []


# ---------------------------------------------------------------- integration (real psutil)


def test_integration_samples_this_test_process(tmp_path):
    pytest.importorskip("psutil")
    s = smp.Sampler(root_pid=os.getpid())
    out = tmp_path / "self.jsonl"
    n = smp.run(s, out, duration_s=2.0, interval_s=0.5)
    rows = smp.load_jsonl(out)
    assert n == len(rows) >= 4
    mine = [p for r in rows for p in r["procs"] if p["pid"] == os.getpid()]
    assert len(mine) == len(rows)
    assert all(
        p["private_bytes"] > 0 and p["working_set"] > 0 and p["threads"] >= 1
        for p in mine
    )
    assert mine[-1]["cpu_pct"] is not None
    if sys.platform == "win32":
        assert mine[-1]["handles"] > 0
        assert mine[-1]["in_job"] in (True, False)
        assert isinstance(mine[-1]["gdi"], int) and isinstance(mine[-1]["user"], int)
    summary = soak.analyze(rows, BUDGETS, warmup_s=0)
    assert summary["verdict"] == "inconclusive"  # 2 s cannot support a per-hour slope
