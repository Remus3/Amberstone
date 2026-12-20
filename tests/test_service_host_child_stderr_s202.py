# arch: s202 - the service host logs the stderr tail of a service that died, bounded and redacted | section=tests | frozen=no
"""A service that dies at import leaves its traceback in service_host.log.

2026-12-20: phase3_supervisor exited with code 1 six times at 0.5 s and the
host gave up. The cause was a NameError at import, before the child opened its
own log, and the host sent child stderr to DEVNULL, so nothing recorded it.
The children here are real python processes; no RC service is started.
"""
from __future__ import annotations

import subprocess
import sys
import time

import pytest

from ops.launcher import service_host as sh
from tests._timing_budget import fleet_test_guard
from tests.test_launcher_service_host import FakeClock, FakePopen, FakeProc, make_config, make_host, make_root

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
BOUND_S = 30.0


class _ScriptPopen:
    """Run `code` for a.py; every other service is a fake that never exits."""

    def __init__(self, code: str) -> None:
        self.code = code
        self.kwargs: list[dict] = []
        self.real: list[subprocess.Popen] = []

    def __call__(self, argv, **kw):
        if FakePopen.script_of(argv) != "a.py":
            return FakeProc(1, argv)
        self.kwargs.append(kw)
        proc = subprocess.Popen([sys.executable, "-c", self.code], stdin=kw["stdin"], stdout=kw["stdout"],
                                stderr=kw["stderr"], creationflags=NO_WINDOW)
        proc.argv = list(argv)
        self.real.append(proc)
        return proc


def _run_once(tmp_path, code: str) -> list[str]:
    """Start the host, let the first a.py child end, reap it; the log lines."""
    lines: list[str] = []
    popen = _ScriptPopen(code)
    host = make_host(make_root(tmp_path), make_config(), popen=popen, clock=FakeClock())
    host._log = lines.append
    host.start()
    try:
        popen.real[0].wait(fleet_test_guard.budget(BOUND_S))
        host.tick()
    finally:
        host.stop("test")
        for proc in popen.real:
            if proc.poll() is None:
                proc.kill()
            proc.wait(fleet_test_guard.budget(BOUND_S))
    assert any("agent_a: exited with code" in line for line in lines), lines
    return lines


def _tails(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith("agent_a: stderr tail: ")]


def test_an_import_crash_is_named_in_the_host_log(tmp_path):
    tails = _tails(_run_once(tmp_path, "def f(x=SMB_GONE): pass"))
    assert len(tails) == 1
    assert "NameError: name 'SMB_GONE' is not defined" in tails[0]
    assert "\n" not in tails[0], "one log line, so a child cannot forge a host line"


def test_a_chatty_child_never_blocks_and_the_tail_is_bounded(tmp_path):
    code = ("import sys\n"
            "for i in range(40000): sys.stderr.write('noise %d\\n' % i)\n"
            "sys.exit('last words')")
    tails = _tails(_run_once(tmp_path, code))
    assert len(tails) == 1
    assert tails[0].endswith("last words")
    assert len(tails[0]) < 2 * sh.STDERR_TAIL_BYTES
    assert "stderr tail: noise " in tails[0], "a cut first line is dropped, never half shown"


@pytest.mark.parametrize("code", ["import sys; sys.stderr.write('bye'); sys.exit(0)", "import sys; sys.exit(3)"])
def test_a_clean_exit_or_a_silent_one_logs_no_tail(tmp_path, code):
    assert _tails(_run_once(tmp_path, code)) == []


def test_the_host_log_redacts_a_secret_in_the_tail(tmp_path):
    secret = "s202-not-a-real-secret-value"  # rc-credential-scan: allow-fixture
    lines = _run_once(tmp_path, f"raise SystemExit('token {secret}')")
    log = sh.HostLog(tmp_path / "service_host.log", [secret])
    for line in lines:
        log.write(line)
    text = (tmp_path / "service_host.log").read_text(encoding="utf-8")
    assert "token [redacted]" in text
    assert secret not in text


def test_a_grandchild_holding_the_pipe_does_not_hang_the_reap(tmp_path):
    code = ("import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], stdin=subprocess.DEVNULL,"
            f" stdout=subprocess.DEVNULL, creationflags={NO_WINDOW})\n"
            "sys.exit('parent gone')")
    begun = time.monotonic()
    tails = _tails(_run_once(tmp_path, code))
    # Under the grandchild's own 20 s, so a widened bound still tells the two apart.
    assert time.monotonic() - begun < min(fleet_test_guard.budget(6.0), 18.0), "the reap waited for the grandchild"
    assert tails and tails[0].endswith("parent gone")
