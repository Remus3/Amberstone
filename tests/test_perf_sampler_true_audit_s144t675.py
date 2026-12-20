"""True-audit pass on tools/perf/sampler.py (S144-T-2708..2711).

The sampler is the REL-8 soak's data source (tools/perf/soak.py samples
through it, and process_inventory.py shares its --pid parser). These tests
pin four seams the audit found:

- S144-T-2708: run() looped forever, flat out, on an interval <= 0 or NaN or
  a NaN / infinite / negative duration (argparse type=float takes "nan" and
  "inf"), appending rows until the disk filled; soak inherited it.
- S144-T-2709: parse_pid took 0, negatives, "+5", "1_000" and non-ASCII
  digits; --pid 0 roots the walk at the idle / System pid, whose descendants
  are most of the machine, against "never the whole machine".
- S144-T-2710: load_jsonl kept a row whose "procs" was not a list of dicts or
  whose "t" was not a finite number, and soak.analyze then crashed on it.
- S144-T-2711: an unwritable --out was a traceback and exit 1.

Fakes only, except the soak usage test, which never reaches a sample.
"""

from __future__ import annotations

import json
import math

import pytest

from tools.perf import sampler as smp
from tools.perf import soak


class _StubSampler:
    """sample() returns a minimal row and refuses to run away."""

    def __init__(self, limit=50):
        self.calls = 0
        self.limit = limit

    def sample(self):
        self.calls += 1
        if self.calls > self.limit:
            msg = f"run() looped past {self.limit} rows"
            raise AssertionError(msg)
        return {"schema": 1, "seq": self.calls, "t": float(self.calls), "procs": []}


def _clock():
    state = {"t": 0.0}

    def mono():
        return state["t"]

    def sleep(d):
        state["t"] += d

    return mono, sleep


# ------------------------------------------------ S144-T-2708: run() schedule


@pytest.mark.parametrize(
    ("duration", "interval"),
    [
        (30.0, 0.0),
        (30.0, -1.0),
        (30.0, math.nan),
        (30.0, math.inf),
        (math.nan, 10.0),
        (math.inf, 10.0),
        (-1.0, 10.0),
    ],
)
def test_run_refuses_a_schedule_that_never_ends(tmp_path, duration, interval):
    mono, sleep = _clock()
    stub = _StubSampler()
    out = tmp_path / "s.jsonl"
    with pytest.raises(ValueError, match=r"interval|duration"):
        smp.run(stub, out, duration, interval, mono=mono, sleep=sleep)
    assert stub.calls == 0
    assert not out.exists()


@pytest.mark.parametrize("value", [True, "10", None])
def test_run_refuses_a_non_number_schedule(tmp_path, value):
    mono, sleep = _clock()
    with pytest.raises(ValueError, match="interval"):
        smp.run(_StubSampler(), tmp_path / "s.jsonl", 30.0, value, mono=mono, sleep=sleep)


def test_run_zero_duration_is_one_row_and_finite_schedule_still_works(tmp_path):
    mono, sleep = _clock()
    out = tmp_path / "s.jsonl"
    assert smp.run(_StubSampler(), out, 0.0, 10.0, mono=mono, sleep=sleep) == 1
    mono, sleep = _clock()
    out2 = tmp_path / "s2.jsonl"
    assert smp.run(_StubSampler(), out2, 30, 10, mono=mono, sleep=sleep) == 4


def test_check_schedule_is_public_and_accepts_ints():
    smp.check_schedule(60, 10)
    smp.check_schedule(0.0, 0.25)


def test_main_maps_a_bad_interval_to_exit_2_without_sampling(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(smp, "load_psutil", _no_psutil)
    out = tmp_path / "s.jsonl"
    rc = smp.main(["--pid", "self", "--interval", "0", "--out", str(out)])
    assert rc == 2
    err = capsys.readouterr().err
    assert err.startswith("sampler: ") and "interval" in err
    assert not out.exists()


def test_soak_maps_a_bad_interval_to_its_usage_code(tmp_path, capsys, monkeypatch):
    def runaway(_self):
        msg = "soak sampled despite --interval 0"
        raise AssertionError(msg)

    monkeypatch.setattr(smp.Sampler, "sample", runaway)
    rc = soak.main(
        ["--pid", "self", "--interval", "0", "--duration", "5", "--out-root", str(tmp_path / "perf")],
    )
    assert rc == soak.EXIT_USAGE
    assert "interval" in capsys.readouterr().err


def _no_psutil():
    msg = "the schedule check must run before psutil is loaded"
    raise AssertionError(msg)


# ------------------------------------------------ S144-T-2709: --pid range


@pytest.mark.parametrize(
    "value",
    ["0", "-1", "-42", "+5", "1_000", "\uff11\uff12", "\u0663", "4294967296", "1.0", "", " "],
)
def test_parse_pid_refuses_junk(value):
    with pytest.raises(ValueError, match="pid"):
        smp.parse_pid(value)


def test_parse_pid_accepts_plain_positive_ints_and_self():
    import os

    assert smp.parse_pid("42") == 42
    assert smp.parse_pid(" 7 ") == 7
    assert smp.parse_pid("SELF") == os.getpid()
    assert smp.parse_pid(" self ") == os.getpid()
    assert smp.parse_pid("4294967295") == 4294967295
    assert smp.parse_pid(None) is None


@pytest.mark.parametrize("root", [0, -1, True, 1.5, "12"])
def test_sampler_refuses_a_bad_root_pid(root):
    with pytest.raises(ValueError, match="root_pid"):
        smp.Sampler(root, ps=_TinyPs(), probe=smp._no_probe)


def test_sampler_accepts_a_positive_int_root():
    s = smp.Sampler(5, ps=_TinyPs(), probe=smp._no_probe)
    assert s.root_pid == 5


def test_main_maps_pid_zero_to_exit_2(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(smp, "load_psutil", _no_psutil)
    rc = smp.main(["--pid", "0", "--out", str(tmp_path / "s.jsonl")])
    assert rc == 2
    assert "pid" in capsys.readouterr().err


class _TinyPs:
    class Error(Exception):
        pass

    class NoSuchProcess(Error):
        pass

    def cpu_count(self):
        return 2


# ------------------------------------------------ S144-T-2710: load_jsonl shape


def _good(seq=1, t=100.0):
    return {"schema": 1, "seq": seq, "t": t, "procs": [{"pid": 1}], "errors": []}


@pytest.mark.parametrize(
    "bad",
    [
        {"t": 1.0, "procs": None},
        {"t": 1.0, "procs": "abc"},
        {"t": 1.0, "procs": {"pid": 1}},
        {"t": 1.0, "procs": [1, 2]},
        {"t": 1.0, "procs": [{"pid": 1}, None]},
        {"t": "now", "procs": []},
        {"t": None, "procs": []},
        {"t": True, "procs": []},
        {"procs": []},
    ],
)
def test_load_jsonl_skips_a_row_soak_cannot_read(tmp_path, bad):
    p = tmp_path / "s.jsonl"
    p.write_text(
        json.dumps(_good(1)) + "\n" + json.dumps(bad) + "\n" + json.dumps(_good(2, 110.0)) + "\n",
        encoding="ascii",
    )
    rows = smp.load_jsonl(p)
    assert [r["seq"] for r in rows] == [1, 2]
    soak.series_by_process(rows)
    soak.totals(rows)


def test_load_jsonl_skips_non_finite_t(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text('{"t": NaN, "procs": []}\n{"t": Infinity, "procs": []}\n', encoding="ascii")
    assert smp.load_jsonl(p) == []


def test_load_jsonl_keeps_an_empty_procs_row_and_skips_a_torn_line(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text(json.dumps({"t": 5, "procs": []}) + "\n" + '{"t": 6, "pro', encoding="ascii")
    assert smp.load_jsonl(p) == [{"t": 5, "procs": []}]


# ------------------------------------------------ S144-T-2711: unwritable --out


def test_main_unwritable_out_is_one_line_exit_2(tmp_path, capsys, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="ascii")
    monkeypatch.setattr(smp, "Sampler", lambda *a, **k: _StubSampler())
    rc = smp.main(["--pid", "self", "--out", str(blocker / "sub" / "s.jsonl"), "--duration", "0"])
    assert rc == 2
    err = capsys.readouterr().err
    assert err.startswith("sampler: ") and "Traceback" not in err
    assert err.count("\n") == 1
