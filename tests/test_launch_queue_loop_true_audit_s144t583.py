"""True-audit (lane 8, s144 cycle 583) of ops/loop/launch_queue_loop.ps1.

The launcher starts ops/loop/queue_loop.py detached and prints
`queue-loop driver started pid=...`. Its own header names the failure it
exists to prevent - a success banner over a process that did no work - and the
audit found three more routes to exactly that banner:

  S144-T-2338  -Cycles 0 / negative and a negative -Settle were bound as-is.
               The driver clamps cycles to max(0, n) and exits EXIT_OK after
               zero cycles, so the banner printed over a guaranteed no-op; a
               negative settle reaches time.sleep() after cycle 1 and raises.
               And with no [CmdletBinding()] a mistyped name (`-Cycels 3`) fell
               into $args unseen, so the night ran the 12-cycle default.
  S144-T-2339  A driver that died at once (EXIT_ALREADY_RUNNING because a
               second launch lost the DRIVER_MUTEX test, an import error, a
               bad interpreter) still got the banner and the launcher exited
               0. It now waits up to -ProbeSeconds for an early exit, prints
               the driver's own log tail, and exits with the driver's code
               (EXIT_ALREADY_RUNNING stays 3), or 1 if that code was 0 / unread.
  S144-T-2340  A bare -Log file name (`-Log q.log`) made Split-Path return ""
               and Test-Path "" threw a parameter-binding error, so a valid
               relative log path was refused; relative paths are now resolved
               against the caller's location before use.

No test here starts a real process: the script runs under Windows PowerShell
5.1 with `Start-Process` shadowed by a stub FUNCTION (command precedence puts a
function ahead of a cmdlet), so the launch is recorded, never performed. The
script is COPIED into tmp_path so its $PSScriptRoot-relative sentinels, driver
and log default resolve inside the sandbox, never in the checkout.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ops.loop import queue_loop

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "ops" / "loop" / "launch_queue_loop.ps1"

_STUB = r"""
function Start-Process {
  param($FilePath, $ArgumentList, $WorkingDirectory, $WindowStyle,
        [switch]$PassThru, $RedirectStandardOutput, $RedirectStandardError)
  $rec = @("file=$FilePath", "args=$($ArgumentList -join ' ')",
           "out=$RedirectStandardOutput", "err=$RedirectStandardError")
  [IO.File]::WriteAllLines($env:LQL_SPAWN_MARK, [string[]]$rec)
  if ($env:LQL_DRIVER_SAYS) {
    [IO.File]::WriteAllText($RedirectStandardOutput, $env:LQL_DRIVER_SAYS + "`n")
  }
  $o = [pscustomobject]@{ Id = 4242; Handle = [IntPtr]::Zero;
                          ExitCode = $(if ($env:LQL_EXIT -eq 'null') { $null }
                                       else { [int]$env:LQL_EXIT }) }
  $o | Add-Member -MemberType ScriptMethod -Name WaitForExit -Value {
    param($ms)
    [IO.File]::WriteAllText($env:LQL_WAIT_MARK, [string]$ms)
    return ($env:LQL_EXITED -eq '1')
  }
  return $o
}
"""


def _powershell() -> str | None:
    return shutil.which("powershell.exe") if sys.platform == "win32" else None


pytestmark = pytest.mark.skipif(_powershell() is None,
                                reason="Windows PowerShell 5.1 absent")


def _sandbox(tmp_path: Path) -> dict:
    loop_dir = tmp_path / "repo" / "ops" / "loop"
    (loop_dir / "control" / "lanes").mkdir(parents=True)
    shutil.copyfile(SCRIPT, loop_dir / "launch_queue_loop.ps1")
    (loop_dir / "queue_loop.py").write_bytes(b"# stub driver, never run\n")
    lad = tmp_path / "lad"
    py_dir = lad / "Programs" / "Python" / "Python314"
    py_dir.mkdir(parents=True)
    (py_dir / "pythonw.exe").write_bytes(b"")
    return {"loop": loop_dir, "lad": lad, "spawn": tmp_path / "spawn.txt",
            "wait": tmp_path / "wait.txt", "cwd": tmp_path}


def _run(box: dict, args: str, *, exited: bool = False, exit_code="0",
         driver_says: str = "") -> subprocess.CompletedProcess:
    script = box["loop"] / "launch_queue_loop.ps1"
    # `$?` is false after a parameter-binding refusal, which leaves
    # $LASTEXITCODE untouched; -File (the real entry) exits 1 for it, see
    # test_real_file_entry_exits_nonzero_on_a_bad_argument.
    command = (_STUB + f"\n& '{script}' {args}\n$ok = $?\n"
               "if ($LASTEXITCODE) { exit $LASTEXITCODE }\n"
               "if (-not $ok) { exit 1 }\nexit 0\n")
    env = dict(os.environ)
    env.update({"LOCALAPPDATA": str(box["lad"]),
                "LQL_SPAWN_MARK": str(box["spawn"]),
                "LQL_WAIT_MARK": str(box["wait"]),
                "LQL_EXITED": "1" if exited else "0",
                "LQL_EXIT": exit_code,
                "LQL_DRIVER_SAYS": driver_says})
    return subprocess.run(
        [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
         "Bypass", "-Command", command],
        cwd=box["cwd"], env=env, capture_output=True, text=True, timeout=120, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _spawn_record(box: dict) -> dict:
    lines = box["spawn"].read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines)


# --- characterization: what already held before this audit -----------------

def test_alive_driver_gets_the_banner_and_exit_0(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, "-Cycles 3 -Settle 7")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "queue-loop driver started pid=4242 cycles=3 settle=7" in done.stdout
    rec = _spawn_record(box)
    assert rec["file"].endswith("pythonw.exe")
    assert rec["args"].endswith("--cycles 3 --settle 7")
    # The driver path is quoted (the repo root may hold a space).
    assert rec["args"].startswith('"') and 'queue_loop.py"' in rec["args"]


@pytest.mark.parametrize("rel", queue_loop.STOP_RELPATHS)
def test_each_driver_sentinel_refuses_before_spawn_with_the_driver_code(
        tmp_path, rel):
    box = _sandbox(tmp_path)
    sentinel = box["loop"] / "control" / Path(rel)
    sentinel.write_text("halt\n", encoding="utf-8")
    done = _run(box, "")
    assert done.returncode == queue_loop.EXIT_STOP_SENTINEL
    assert not box["spawn"].exists()


def test_launcher_sentinel_list_is_the_drivers_list():
    text = SCRIPT.read_text(encoding="utf-8")
    found = re.findall(r'Join-Path \$PSScriptRoot "control\\([^"]+)"', text)
    assert tuple(p.replace("\\", "/") for p in found) == queue_loop.STOP_RELPATHS


# --- S144-T-2338: argument ranges -------------------------------------------

@pytest.mark.parametrize("args", ["-Cycles 0", "-Cycles -4", "-Settle -1",
                                  "-ProbeSeconds -1", "-Cycels 3"])
def test_out_of_range_argument_is_refused_before_spawn(tmp_path, args):
    box = _sandbox(tmp_path)
    done = _run(box, args)
    assert done.returncode != 0
    assert not box["spawn"].exists(), "a launch happened over a bad argument"
    assert "driver started" not in done.stdout
    name = args.split()[0].lstrip("-")
    assert name in done.stderr


def test_real_file_entry_exits_nonzero_on_a_bad_argument(tmp_path):
    """The operator's entry is -File, not -Command. No fake interpreter here,
    so the unfixed script stops at "python not found" and never reaches the
    launch; the fixed one must refuse at binding and name the parameter."""
    box = _sandbox(tmp_path)
    (box["lad"] / "Programs" / "Python" / "Python314" / "pythonw.exe").unlink()
    done = subprocess.run(
        [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
         "Bypass", "-File", str(box["loop"] / "launch_queue_loop.ps1"),
         "-Cycles", "0"],
        cwd=box["cwd"], env={**os.environ, "LOCALAPPDATA": str(box["lad"])},
        capture_output=True, text=True, timeout=120, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert done.returncode != 0
    assert "Cycles" in done.stderr
    assert "python not found" not in done.stdout + done.stderr


# --- S144-T-2339: early driver exit -----------------------------------------

def test_driver_that_loses_the_mutex_is_reported_with_its_exit_code(tmp_path):
    box = _sandbox(tmp_path)
    says = "queue-loop refused: another driver already holds RC_QueueLoop"
    done = _run(box, "", exited=True,
                exit_code=str(queue_loop.EXIT_ALREADY_RUNNING),
                driver_says=says)
    assert done.returncode == queue_loop.EXIT_ALREADY_RUNNING, done.stdout
    assert "driver started" not in done.stdout
    assert says in done.stdout + done.stderr


@pytest.mark.parametrize("code", ["0", "null"])
def test_driver_gone_with_code_0_or_unread_is_still_a_failure(tmp_path, code):
    box = _sandbox(tmp_path)
    done = _run(box, "", exited=True, exit_code=code)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "driver started" not in done.stdout


def test_probe_window_is_the_probe_seconds_argument(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, "-ProbeSeconds 2")
    assert done.returncode == 0, done.stdout + done.stderr
    assert box["wait"].read_text(encoding="utf-8") == "2000"


def test_probe_seconds_0_skips_the_probe(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, "-ProbeSeconds 0", exited=True, exit_code="3")
    assert done.returncode == 0, done.stdout + done.stderr
    assert not box["wait"].exists()
    assert "driver started" in done.stdout


# --- S144-T-2340: relative -Log ---------------------------------------------

@pytest.mark.parametrize("log", ["q.log", r"sub\q.log"])
def test_relative_log_resolves_against_the_callers_location(tmp_path, log):
    box = _sandbox(tmp_path)
    done = _run(box, f"-Log '{log}'")
    assert done.returncode == 0, done.stdout + done.stderr
    want = box["cwd"] / log
    rec = _spawn_record(box)
    assert Path(rec["out"]) == want
    assert Path(rec["err"]) == Path(str(want) + ".err")
    assert want.parent.is_dir()
    assert f"log:    {want}" in done.stdout


def test_script_is_ascii_and_lf():
    data = SCRIPT.read_bytes()
    assert all(b < 0x80 for b in data)
    assert b"\r" not in data
