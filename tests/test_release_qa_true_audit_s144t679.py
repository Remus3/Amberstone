"""tools/perf/release_qa.py first true-audit pass (S144-T-2725..2731).

The module's exit code IS the REL-8 release-QA verdict (0 pass, 1 assertion
failed, 3 usage). Each case below pins one path that broke that contract or
passed an assertion it never checked.
"""

from __future__ import annotations

import json
import math

import pytest

from tests._module_view import bind_subprocess
from tools.perf import release_qa as rqa


def _budgets_file(tmp_path, **over):
    data = {
        "schema_version": 1,
        "budgets": {
            "cold_start_to_window_s_max": 4.0,
            "installer_mb_max": 200.0,
            "quit_to_zero_processes_s_max": 5.0,
        },
    }
    for key, value in over.items():
        if value is _DROP:
            data["budgets"].pop(key)
        else:
            data["budgets"][key] = value
    path = tmp_path / "budgets.json"
    path.write_text(json.dumps(data), encoding="ascii")
    return str(path)


_DROP = object()


# ---------------------------------------------------------------- S144-T-2725


@pytest.mark.parametrize(
    "argv",
    [
        ["check-path", "--path", "x", "--expect", "maybe"],
        ["check-path", "--expect", "present"],
        ["check-path", "--path", "x", "--expect", "present", "--timeout", "soon"],
        ["no-such-check"],
        [],
    ],
)
def test_argparse_errors_exit_usage_not_two(argv, capsys):
    assert rqa.main(argv) == rqa.EXIT_USAGE
    assert capsys.readouterr().err.strip()


def test_help_still_exits_zero(capsys):
    assert rqa.main(["--help"]) == rqa.EXIT_OK
    assert "usage" in capsys.readouterr().out


# ---------------------------------------------------------------- S144-T-2726


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "-1"])
def test_non_finite_or_negative_timeout_is_usage(tmp_path, bad, capsys):
    argv = ["check-path", "--path", str(tmp_path), "--expect", "present", "--timeout", bad]
    assert rqa.main(argv) == rqa.EXIT_USAGE
    assert "timeout" in capsys.readouterr().err


class _Expired(Exception):
    pass


def _bounded_timer(max_sleeps=50):
    state = {"t": 0.0, "n": 0}

    def clock():
        return state["t"]

    def sleep(s):
        state["n"] += 1
        if state["n"] > max_sleeps:
            raise _Expired
        state["t"] += s

    return rqa.PollClock(clock=clock, sleep=sleep, poll_s=1.0)


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_wait_until_refuses_a_timeout_that_never_ends(bad):
    with pytest.raises(ValueError, match="timeout"):
        rqa.wait_until(lambda: ["never"], bad, _bounded_timer())


def test_quit_and_wait_refuses_a_timeout_that_never_ends():
    with pytest.raises(ValueError, match="timeout"):
        rqa.quit_and_wait(
            launch=lambda: None,
            check=lambda: ["busy"],
            budget_s=5.0,
            timeout_s=math.nan,
            timer=_bounded_timer(),
        )


# ---------------------------------------------------------------- S144-T-2727


def test_unwritable_out_is_usage_and_the_result_still_prints(tmp_path, capsys):
    out = tmp_path / "no-such-dir" / "deeper" / "r.json"
    blocker = tmp_path / "no-such-dir"
    blocker.write_text("a file, so the parent can never be a dir", encoding="ascii")
    argv = ["check-path", "--path", str(tmp_path), "--expect", "present", "--out", str(out)]
    assert rqa.main(argv) == rqa.EXIT_USAGE
    cap = capsys.readouterr()
    assert '"check": "check-path"' in cap.out
    assert "--out" in cap.err


def test_writable_out_still_written(tmp_path):
    out = tmp_path / "r.json"
    argv = ["check-path", "--path", str(tmp_path), "--expect", "present", "--out", str(out)]
    assert rqa.main(argv) == rqa.EXIT_OK
    assert json.loads(out.read_text(encoding="ascii"))["violations"] == []


# ---------------------------------------------------------------- S144-T-2728


@pytest.mark.parametrize("value", [_DROP, None, "4", True, -1.0, 0, "NaN"])
def test_wait_ready_with_an_unusable_budget_is_usage_not_pass(tmp_path, value):
    ready = tmp_path / "ready.json"
    ready.write_text(json.dumps({"schema": 1, "window_s": 1.0}), encoding="ascii")
    over = {"cold_start_to_window_s_max": value}
    if value == "NaN":
        path = tmp_path / "budgets.json"
        path.write_text('{"schema_version": 1, "budgets": {"cold_start_to_window_s_max": NaN}}', encoding="ascii")
        budgets = str(path)
    else:
        budgets = _budgets_file(tmp_path, **over)
    argv = ["wait-ready", "--file", str(ready), "--timeout", "0", "--budgets", budgets]
    assert rqa.main(argv) == rqa.EXIT_USAGE


@pytest.mark.parametrize("value", [_DROP, None, "200", False, 0])
def test_installer_size_with_an_unusable_budget_is_usage_not_pass(tmp_path, value):
    exe = tmp_path / "setup.exe"
    exe.write_bytes(b"x" * 10)
    budgets = _budgets_file(tmp_path, installer_mb_max=value)
    assert rqa.main(["installer-size", "--file", str(exe), "--budgets", budgets]) == rqa.EXIT_USAGE


@pytest.mark.parametrize("value", [_DROP, "5", True, -5.0])
def test_quit_with_an_unusable_budget_is_usage_and_launches_nothing(tmp_path, value, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("quit launched with no usable budget")

    bind_subprocess(monkeypatch, rqa, run=boom)
    budgets = _budgets_file(tmp_path, quit_to_zero_processes_s_max=value)
    argv = ["quit", "--exe", str(tmp_path / "a.exe"), "--exe-dir", str(tmp_path), "--budgets", budgets]
    assert rqa.main(argv) == rqa.EXIT_USAGE


def test_judge_ready_names_an_unusable_cap():
    with pytest.raises(ValueError, match="cold_start_to_window_s_max"):
        rqa.judge_ready({"schema": 1, "window_s": 1.0}, {})


# ---------------------------------------------------------------- S144-T-2729


def test_installer_size_of_a_directory_is_a_violation(tmp_path):
    d = tmp_path / "setup.exe"
    d.mkdir()
    assert rqa.main(["installer-size", "--file", str(d), "--budgets", _budgets_file(tmp_path)]) == rqa.EXIT_FAIL


# ---------------------------------------------------------------- S144-T-2730


@pytest.mark.parametrize("window", [math.nan, -0.5, math.inf])
def test_judge_ready_rejects_a_window_no_clock_can_measure(window):
    bad = rqa.judge_ready({"schema": 1, "window_s": window}, {"cold_start_to_window_s_max": 4.0})
    assert bad, window


@pytest.mark.parametrize("schema", [True, 1.0, "1"])
def test_judge_ready_schema_must_be_the_integer(schema):
    bad = rqa.judge_ready({"schema": schema, "window_s": 1.0}, {"cold_start_to_window_s_max": 4.0})
    assert bad and "schema" in bad[0]


def test_judge_ready_zero_window_passes():
    assert rqa.judge_ready({"schema": 1, "window_s": 0}, {"cold_start_to_window_s_max": 4.0}) == []


# ---------------------------------------------------------------- S144-T-2731


def test_unquoted_uninstall_string_in_a_dir_with_a_space_matches():
    entries = [{"UninstallString": r"C:\Program Files\Amberstone\Uninstall Amberstone.exe /currentuser"}]
    assert rqa.find_uninstall_entries(entries, r"C:\Program Files\Amberstone") == entries
    assert rqa.find_uninstall_entries(entries, r"C:\Program Files") == []


def test_unquoted_uninstall_string_without_exe_still_splits_on_space():
    entries = [{"UninstallString": r"C:\Project\Amberstone\uninst /S"}]
    assert rqa.find_uninstall_entries(entries, r"C:\Project\Amberstone") == entries


def test_relative_install_dir_is_judged_as_absolute(tmp_path, monkeypatch):
    app = tmp_path / "app"
    entry = {"key": "x", "UninstallString": f'"{app}\\Uninstall Amberstone.exe" /currentuser'}
    monkeypatch.setattr(rqa, "read_uninstall_entries", lambda: [entry])
    monkeypatch.chdir(tmp_path)
    argv = ["check-install", "--install-dir", "app", "--expect", "absent", "--budgets", _budgets_file(tmp_path)]
    assert rqa.main(argv) == rqa.EXIT_FAIL


def test_wait_ready_checks_its_budget_before_waiting(tmp_path):
    budgets = _budgets_file(tmp_path, cold_start_to_window_s_max=_DROP)
    argv = ["wait-ready", "--file", str(tmp_path / "never.json"), "--timeout", "0", "--budgets", budgets]
    assert rqa.main(argv) == rqa.EXIT_USAGE
