"""Pin: pytest.ini `addopts` is the slowest-test report and nothing else.

MAIN ORDER 2026-10-25 2045 item 1 put `addopts = --durations=30` in
pytest.ini so every run, the gated whole suite included, names its slowest
phases. Nothing pinned the line itself. Two failure modes this file closes:

1. The line is dropped or reworded, and the slow-test report quietly stops
   (no test fails; the evidence just disappears).
2. A flag that belongs on ONE command is added to `addopts`, where it binds
   every run. Each of these has a measured reason to stay per command:
   * `-n` / `--numprocesses` / `--dist`: parallelism is `-n 4 --dist loadfile`
     on the gated whole suite only (operator 2026-11-10); in addopts it would
     fork workers for a one-file run and break `-p no:xdist`.
   * `--basetemp`: the rootdir conftest refuses it (TEMP-1) and the per-run
     temp root (RM-878) owns the location.
   * `-p`: a plugin switch in addopts breaks a run that disables it.
   * `-x` / `--maxfail`: a stop-at-first-failure default hides the rest of a
     red run from the merger's single gated read.
   * `--timeout`: the cap is per command (`--timeout=300`) and the plugin may
     be absent.
   * `--max-worker-restart`: pinned out by test_xdist_worker_restart_cap_rm754.

The behavioural probe matters as much as the string check: reading the value
back proves the text is present, not that pytest still honours it, so a
one-test tree with the same line is run for real and its output must carry the
report header.
"""
from __future__ import annotations

import configparser
import os
import subprocess
import sys
from pathlib import Path

import pytest

_PYTEST_INI = Path(__file__).resolve().parent.parent / "pytest.ini"
_EXPECTED = ["--durations=30"]

# Flag prefixes that must stay per command. A token matches when it equals the
# flag or starts with `flag=`; the short forms also match a glued value (-n4).
_PER_COMMAND_LONG = (
    "--numprocesses", "--dist", "--basetemp", "--maxfail",
    "--timeout", "--max-worker-restart", "--tx", "--rootdir", "--confcutdir",
)
_PER_COMMAND_SHORT = ("-n", "-p", "-x", "-c", "-o")


def _addopts_tokens(ini_text: str) -> list[str]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(ini_text)
    raw = parser["pytest"].get("addopts", "")
    return raw.split()


def _offenders(tokens: list[str]) -> list[str]:
    bad = []
    for tok in tokens:
        if tok.startswith("--"):
            name = tok.split("=", 1)[0]
            if name in _PER_COMMAND_LONG:
                bad.append(tok)
        elif tok.startswith("-") and len(tok) >= 2 and tok[:2] in _PER_COMMAND_SHORT:
            bad.append(tok)
    return bad


def test_addopts_is_exactly_the_durations_report():
    text = _PYTEST_INI.read_bytes().decode("utf-8")
    assert _addopts_tokens(text) == _EXPECTED, (
        "pytest.ini addopts changed: it must stay the slowest-test report "
        "alone (MAIN ORDER 2026-10-25 2045 item 1); anything else belongs on "
        "the command line")


def test_addopts_appears_once_so_the_last_one_cannot_win_silently():
    text = _PYTEST_INI.read_bytes().decode("utf-8")
    lines = [ln for ln in text.splitlines() if ln.strip().startswith("addopts")]
    assert len(lines) == 1, lines


def test_the_loaded_config_agrees_with_the_file(pytestconfig):
    """The ini pytest actually loaded carries the same value, so a second
    pytest.ini or tox.ini above the repo cannot shadow the file pinned here."""
    assert Path(str(pytestconfig.inipath)).resolve() == _PYTEST_INI
    assert pytestconfig.getini("addopts") == _EXPECTED


@pytest.mark.parametrize("tokens, expected", [
    (["--durations=30"], []),
    (["--durations=30", "-n", "4"], ["-n"]),
    (["-n4"], ["-n4"]),
    (["--numprocesses=auto"], ["--numprocesses=auto"]),
    (["--dist", "loadfile"], ["--dist"]),
    (["--basetemp=x"], ["--basetemp=x"]),
    (["-p", "no:xdist"], ["-p"]),
    (["-x"], ["-x"]),
    (["--maxfail=1"], ["--maxfail=1"]),
    (["--timeout=300"], ["--timeout=300"]),
    (["--max-worker-restart=0"], ["--max-worker-restart=0"]),
    (["-q", "--tb=short"], []),
])
def test_the_offender_scan_catches_each_per_command_flag(tokens, expected):
    assert _offenders(tokens) == expected


def test_no_per_command_flag_is_in_addopts():
    text = _PYTEST_INI.read_bytes().decode("utf-8")
    tokens = _addopts_tokens(text)
    assert tokens, "pytest.ini has no addopts - the scan went blind"
    assert _offenders(tokens) == []


def test_the_configured_line_really_prints_the_slowest_report(tmp_path):
    """Run a one-test tree carrying the repo's own addopts line; pytest must
    print the report header. Its own ini, so RC's is not a candidate."""
    text = _PYTEST_INI.read_bytes().decode("utf-8")
    addopts = " ".join(_addopts_tokens(text))
    (tmp_path / "pytest.ini").write_text(
        f"[pytest]\naddopts = {addopts}\n", encoding="ascii", newline="\n")
    (tmp_path / "test_probe_slow.py").write_text(
        "import time\n\n\ndef test_probe():\n    time.sleep(0.05)\n",
        encoding="ascii", newline="\n")
    env = dict(os.environ)
    for name in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_CURRENT_TEST"):
        env.pop(name, None)
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "test_probe_slow.py",
         "-p", "no:cacheprovider"],
        cwd=str(tmp_path), env=env, capture_output=True, text=True,
        timeout=300, check=False, **kwargs)
    out = proc.stdout + proc.stderr
    assert "configfile: pytest.ini" in out, out
    assert proc.returncode == 0, out
    assert "slowest 30 durations" in out, out
    assert "test_probe_slow.py::test_probe" in out, out
