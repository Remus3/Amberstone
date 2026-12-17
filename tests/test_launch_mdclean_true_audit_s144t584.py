r"""True-audit (lane 8, s144 cycle 584) of ops/loop/launch_mdclean.ps1.

The launcher arms the md-cleanup loop: it binds the ONE Claude window titled
config.mdclean.json `claude_window_title`, kills this checkout's stale AHK
bridge, starts a fresh bridge plus ops/loop/loop_controller.py, and - its
header's headline claim - SELF-SERIALIZES against a sibling tree's loop: two
foreground-typing AHK bridges on one desktop interleave keystrokes.

  S144-T-2343  The self-serialization guard matched `*Sibling-A*`, a
               placeholder the public-flip name scrub left in place of the
               real sibling name, so it matched nothing and the loop armed on
               top of a typing sibling bridge. A foreign bridge is now any
               AutoHotkey process running an `ops\loop\*.ahk` script from
               a tree other than this checkout (config-free: no sibling name).
  S144-T-2344  The stale-bridge kill matched the literal checkout name
               `*Riot Commander\ops\loop*`, so from any other checkout path
               the old bridge survived beside the new one, and unlike its
               model launch_loop.ps1 it never killed this checkout's prior
               loop_controller.py, so two controllers drove one window. Both
               kills are now scoped to `<root>\ops\loop\`, derived at run
               time.
  S144-T-2345  Every destructive step (sentinel delete, bridge kill) ran
               BEFORE the window bind could refuse, so a mistyped title
               killed a live run's bridge and deleted its STOP, then refused;
               a missing config, title, AHK, python, bridge or controller
               failed late or half-armed (bridge up, no controller). All of it
               is now validated first. The sentinel pre-clean list matches
               launch_loop.ps1's (a stale heartbeat reads as a live bridge),
               the banner reports the config's max_cycles instead of a
               hard-coded 8, and a mistyped parameter is refused.
  S144-T-2346  The hidden -Deferred waiter could not be cancelled: a STOP the
               operator dropped while it waited was deleted by the arm's
               pre-clean and the loop armed anyway. The waiter now honours a
               STOP that appears while it waits (the launch that spawns it
               clears a stale STOP first, so it cannot cancel itself).

No test starts a real process or enumerates real windows: the script runs
under Windows PowerShell 5.1 with Start-Process, Start-Sleep, Get-CimInstance,
Get-Process and taskkill shadowed by stub FUNCTIONS (a function wins over a
cmdlet or an application), and a stub `WinEnum` type is defined before the
script runs so its own Add-Type is skipped. The script is COPIED into tmp_path
so every $PSScriptRoot-relative path resolves in the sandbox.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "ops" / "loop" / "launch_mdclean.ps1"
LAUNCH_LOOP = REPO / "ops" / "loop" / "launch_loop.ps1"

_STUB = r"""
Add-Type -Language CSharp -TypeDefinition @'
using System;
using System.Collections.Generic;
public class WinEnum {
  public static List<string> ListWindows() {
    var rows = new List<string>();
    var raw = Environment.GetEnvironmentVariable("LMC_WINDOWS");
    if (!String.IsNullOrEmpty(raw)) {
      foreach (var r in raw.Split('\n')) { if (r.Length > 0) rows.Add(r); }
    }
    return rows;
  }
}
'@
$global:LmcSleeps = 0
function Start-Process {
  [CmdletBinding()]
  param([Parameter(Position=0)]$FilePath, [Parameter(Position=1)]$ArgumentList,
        $WorkingDirectory, $WindowStyle)
  [IO.File]::AppendAllText($env:LMC_SPAWN,
    "file=$FilePath|args=$($ArgumentList -join ' ')|ws=$WindowStyle`n")
}
function Start-Sleep {
  [CmdletBinding()] param([Parameter(Position=0)]$Seconds, $Milliseconds)
  if ($null -eq $Seconds) { return }
  [IO.File]::AppendAllText($env:LMC_SLEEP, "$Seconds`n")
  $global:LmcSleeps++
  if ($env:LMC_STOP_AFTER -and $global:LmcSleeps -eq [int]$env:LMC_STOP_AFTER) {
    [IO.File]::WriteAllText((Join-Path $env:LMC_CTL "STOP"), "halt")
  }
}
function Get-CimInstance {
  [CmdletBinding()] param([Parameter(Position=0)]$ClassName, $Filter)
  $raw = $(if ($Filter -like "*AutoHotkey64*") { $env:LMC_AHK } else { $env:LMC_PY })
  if (-not $raw) { return }
  $gone = $env:LMC_GONE_AFTER -and ($global:LmcSleeps -ge [int]$env:LMC_GONE_AFTER)
  $rows = ConvertFrom-Json $raw
  foreach ($r in $rows) {
    if ($r.transient -and $gone) { continue }
    [pscustomobject]@{ ProcessId = $r.pid; CommandLine = $r.cmd }
  }
}
function Get-Process {
  [CmdletBinding()] param([Parameter(Position=0)]$Name)
  foreach ($i in ($env:LMC_CLAUDE_PIDS -split ',')) {
    if ($i) { [pscustomobject]@{ Id = [int]$i } }
  }
}
function taskkill { [IO.File]::AppendAllText($env:LMC_KILL, ($args -join ' ') + "`n") }
"""

_TITLE = "RC Exec"
_ONE_WINDOW = "111|10|" + _TITLE + "\n222|10|Other project\n333|99|" + _TITLE


def _powershell() -> str | None:
    return shutil.which("powershell.exe") if sys.platform == "win32" else None


pytestmark = pytest.mark.skipif(_powershell() is None,
                                reason="Windows PowerShell 5.1 absent")


def _sandbox(tmp_path: Path, *, max_cycles: int = 5) -> dict:
    root = tmp_path / "repo"
    loop = root / "ops" / "loop"
    ctl = loop / "control"
    ctl.mkdir(parents=True)
    shutil.copyfile(SCRIPT, loop / "launch_mdclean.ps1")
    (loop / "claude_gui_bridge.ahk").write_bytes(b"; stub bridge\n")
    (loop / "loop_controller.py").write_bytes(b"# stub controller\n")
    cfg = {"max_cycles": max_cycles, "claude_window_title": _TITLE}
    (loop / "config.mdclean.json").write_text(json.dumps(cfg), encoding="ascii")
    lad = tmp_path / "lad"
    py_dir = lad / "Programs" / "Python" / "Python314"
    py_dir.mkdir(parents=True)
    (py_dir / "python.exe").write_bytes(b"")
    ahk = tmp_path / "ahk" / "AutoHotkey64.exe"
    ahk.parent.mkdir()
    ahk.write_bytes(b"")
    return {"root": root, "loop": loop, "ctl": ctl, "lad": lad, "ahk": ahk,
            "tmp": tmp_path}


def _run(box: dict, args: str = "", *, windows: str = _ONE_WINDOW,
         claude_pids: str = "10", ahk_procs=(), py_procs=(),
         gone_after: int | None = None, stop_after: int | None = None,
         pass_ahk: bool = True) -> subprocess.CompletedProcess:
    script = box["loop"] / "launch_mdclean.ps1"
    if pass_ahk:
        args = f"-Ahk '{box['ahk']}' {args}"
    command = (_STUB + f"\n& '{script}' {args}\n$ok = $?\n"
               "if ($LASTEXITCODE) { exit $LASTEXITCODE }\n"
               "if (-not $ok) { exit 1 }\nexit 0\n")
    tmp = box["tmp"]
    env = dict(os.environ)
    for key in [k for k in env if k.startswith("LMC_")]:
        del env[key]
    env.update({
        "LOCALAPPDATA": str(box["lad"]),
        "LMC_SPAWN": str(tmp / "spawn.txt"),
        "LMC_SLEEP": str(tmp / "sleep.txt"),
        "LMC_KILL": str(tmp / "kill.txt"),
        "LMC_CTL": str(box["ctl"]),
        "LMC_WINDOWS": windows,
        "LMC_CLAUDE_PIDS": claude_pids,
        "LMC_AHK": json.dumps(list(ahk_procs)),
        "LMC_PY": json.dumps(list(py_procs)),
    })
    if gone_after is not None:
        env["LMC_GONE_AFTER"] = str(gone_after)
    if stop_after is not None:
        env["LMC_STOP_AFTER"] = str(stop_after)
    return subprocess.run(
        [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
         "Bypass", "-Command", command],
        cwd=tmp, env=env, capture_output=True, text=True, timeout=300, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _lines(box: dict, name: str) -> list[str]:
    p = box["tmp"] / name
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


def _killed(box: dict) -> set[str]:
    return {line.split()[-1] for line in _lines(box, "kill.txt")}


def _armed(box: dict) -> bool:
    return (box["ctl"] / "target_hwnd.txt").exists()


def _own_bridge(box: dict, pid: int = 501) -> dict:
    return {"pid": pid, "cmd": f'"{box["ahk"]}" "{box["loop"]}\\claude_gui_bridge.ahk"'}


def _foreign_bridge(pid: int = 777, tree: str = "<other-tree>",
                    transient: bool = False) -> dict:
    return {"pid": pid, "transient": transient,
            "cmd": rf'"AutoHotkey64.exe" "{tree}\ops\loop\claude_gui_bridge.ahk"'}


# --- characterization: what already held before this audit -----------------

def test_arms_on_the_one_titled_claude_owned_window(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box)
    assert done.returncode == 0, done.stdout + done.stderr
    # pid 99 also owns a window titled RC Exec but is not a claude process.
    assert (box["ctl"] / "target_hwnd.txt").read_text(encoding="utf-8").strip() == "111"
    assert (box["ctl"] / "target_pid.txt").read_text(encoding="utf-8").strip() == "10"
    assert (box["ctl"] / "ahk_mode.txt").read_text(encoding="utf-8").strip() == "live"
    spawns = _lines(box, "spawn.txt")
    assert len(spawns) == 2, spawns
    assert "claude_gui_bridge.ahk" in spawns[0]
    assert "loop_controller.py" in spawns[1] and "config.mdclean.json" in spawns[1]
    assert "ws=Hidden" in spawns[1]
    assert f"'{_TITLE}' hwnd 111" in done.stdout


def test_unrelated_autohotkey_script_neither_blocks_nor_is_killed(tmp_path):
    box = _sandbox(tmp_path)
    other = {"pid": 640, "cmd": r'"AutoHotkey64.exe" "<home>\hotkeys.ahk"'}
    done = _run(box, ahk_procs=[other])
    assert done.returncode == 0, done.stdout + done.stderr
    assert _armed(box)
    assert "640" not in _killed(box)


# --- S144-T-2344: kills scoped to THIS checkout, derived at run time ---------

def test_own_stale_bridge_and_controller_are_killed_from_any_checkout_path(tmp_path):
    box = _sandbox(tmp_path)
    own_ctrl = {"pid": 502, "cmd": f'"python.exe" "{box["loop"]}\\loop_controller.py" "x.json"'}
    other_ctrl = {"pid": 503, "cmd": r'"python.exe" "<other-tree>\ops\loop\loop_controller.py"'}
    rc_itself = {"pid": 504, "cmd": f'"pythonw.exe" "{box["root"]}\\main.py"'}
    # A sibling FOLDER whose name extends ops\loop is not this loop's.
    loop_old = {"pid": 505, "cmd": f'"{box["ahk"]}" "{box["loop"]}_old\\claude_gui_bridge.ahk"'}
    done = _run(box, ahk_procs=[_own_bridge(box), loop_old],
                py_procs=[own_ctrl, other_ctrl, rc_itself])
    assert done.returncode == 0, done.stdout + done.stderr
    assert _killed(box) == {"501", "502"}


def test_checkout_whose_path_extends_ours_is_not_ours(tmp_path):
    box = _sandbox(tmp_path)
    twin = _foreign_bridge(pid=778, tree=str(box["root"]) + " 2")
    done = _run(box, ahk_procs=[twin])
    assert done.returncode == 0, done.stdout + done.stderr
    assert "778" not in _killed(box)
    assert not _armed(box)


# --- S144-T-2343: foreign bridge serializes the arm --------------------------

def test_foreign_loop_bridge_spawns_the_hidden_waiter_and_arms_nothing(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, ahk_procs=[_foreign_bridge()])
    assert done.returncode == 0, done.stdout + done.stderr
    assert not _armed(box)
    assert not _killed(box)
    spawns = _lines(box, "spawn.txt")
    assert len(spawns) == 1, spawns
    assert spawns[0].startswith("file=powershell")
    assert "-Deferred" in spawns[0] and "ws=Hidden" in spawns[0]


def test_deferred_waiter_arms_once_the_foreign_bridge_exits(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, "-Deferred", ahk_procs=[_foreign_bridge(transient=True)],
                gone_after=2)
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(box, "sleep.txt") == ["60", "60", "120"]
    assert _armed(box)
    assert "777" not in _killed(box)


def test_deferred_waiter_gives_up_after_eight_hours(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, "-Deferred", ahk_procs=[_foreign_bridge()])
    assert done.returncode == 1, done.stdout + done.stderr
    assert len(_lines(box, "sleep.txt")) == 480
    assert not _armed(box)
    assert not _lines(box, "spawn.txt")
    note = (box["ctl"] / "mdclean_waiter_timeout.txt").read_text(encoding="utf-8")
    assert "NOT armed" in note


# --- S144-T-2346: the waiter is cancellable ----------------------------------

def test_stop_dropped_while_the_waiter_waits_cancels_the_arm(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, "-Deferred", ahk_procs=[_foreign_bridge()], stop_after=3)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not _armed(box)
    assert not _lines(box, "spawn.txt")
    assert (box["ctl"] / "STOP").exists(), "the operator's STOP was deleted"
    assert "STOP" in (box["ctl"] / "mdclean_waiter_timeout.txt").read_text(encoding="utf-8")


def test_stop_dropped_during_the_final_settle_also_cancels(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, "-Deferred", ahk_procs=[_foreign_bridge(transient=True)],
                gone_after=1, stop_after=2)
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(box, "sleep.txt") == ["60", "120"]
    assert not _armed(box)
    assert (box["ctl"] / "STOP").exists()


def test_stale_stop_is_cleared_before_the_waiter_is_spawned(tmp_path):
    box = _sandbox(tmp_path)
    (box["ctl"] / "STOP").write_text("old run", encoding="ascii")
    done = _run(box, ahk_procs=[_foreign_bridge()])
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (box["ctl"] / "STOP").exists()
    assert "-Deferred" in _lines(box, "spawn.txt")[0]


# --- S144-T-2345: validate before any side effect ---------------------------

def _break_config(box, body):
    (box["loop"] / "config.mdclean.json").write_text(body, encoding="ascii")


_REFUSALS = {
    "no-window": (lambda b: None, {"windows": ""}, "found 0"),
    "two-windows": (lambda b: None,
                    {"windows": f"1|10|{_TITLE}\n2|11|{_TITLE}", "claude_pids": "10,11"},
                    "found 2"),
    "config-missing": (lambda b: (b["loop"] / "config.mdclean.json").unlink(), {},
                       "config.mdclean.json"),
    "config-not-json": (lambda b: _break_config(b, "{not json"), {}, "JSON"),
    "config-array": (lambda b: _break_config(b, "[1, 2]"), {}, "JSON object"),
    "config-no-title": (lambda b: _break_config(b, '{"max_cycles": 8}'), {},
                        "claude_window_title"),
    "config-blank-title": (lambda b: _break_config(b, '{"claude_window_title": "  "}'),
                           {}, "claude_window_title"),
    "bridge-missing": (lambda b: (b["loop"] / "claude_gui_bridge.ahk").unlink(), {},
                       "claude_gui_bridge.ahk"),
    "controller-missing": (lambda b: (b["loop"] / "loop_controller.py").unlink(), {},
                           "loop_controller.py"),
    "ahk-missing": (lambda b: b["ahk"].unlink(), {}, "AutoHotkey64.exe"),
    "python-missing": (lambda b: (b["lad"] / "Programs" / "Python" / "Python314"
                                  / "python.exe").unlink(), {}, "python.exe"),
}


@pytest.mark.parametrize("case", sorted(_REFUSALS))
def test_refusal_happens_before_any_destructive_step(tmp_path, case):
    box = _sandbox(tmp_path)
    breaker, kw, needle = _REFUSALS[case]
    breaker(box)
    (box["ctl"] / "STOP").write_text("live run", encoding="ascii")
    done = _run(box, ahk_procs=[_own_bridge(box)], **kw)
    assert done.returncode == 1, done.stdout + done.stderr
    assert (box["ctl"] / "STOP").exists(), "STOP deleted by a launch that refused"
    assert not _killed(box), "a live bridge was killed by a launch that refused"
    assert not _lines(box, "spawn.txt")
    assert not _armed(box)
    assert needle in done.stderr, done.stderr
    assert "NOT armed" in (box["ctl"] / "mdclean_waiter_timeout.txt").read_text(encoding="utf-8")


def test_mistyped_parameter_is_refused(tmp_path):
    box = _sandbox(tmp_path)
    done = _run(box, "-Deferd")
    assert done.returncode != 0
    assert not _armed(box)
    assert not _lines(box, "spawn.txt")


def _sentinels(text: str) -> list[str]:
    m = re.search(r'^("STOP".*?)\| ForEach-Object', text, re.S | re.M)
    assert m, "sentinel pre-clean list not found"
    return re.findall(r'"([^"]+)"', m.group(1))


def test_sentinel_preclean_list_matches_launch_loop():
    want = _sentinels(LAUNCH_LOOP.read_text(encoding="utf-8"))
    assert "ahk_heartbeat.txt" in want
    assert _sentinels(SCRIPT.read_text(encoding="utf-8")) == want


def test_every_sentinel_is_removed_at_arm(tmp_path):
    box = _sandbox(tmp_path)
    names = _sentinels(LAUNCH_LOOP.read_text(encoding="utf-8"))
    for n in names:
        (box["ctl"] / n).write_text("stale", encoding="ascii")
    done = _run(box)
    assert done.returncode == 0, done.stdout + done.stderr
    assert [n for n in names if (box["ctl"] / n).exists()] == []


def test_banner_reports_the_configs_cycle_count(tmp_path):
    box = _sandbox(tmp_path, max_cycles=5)
    done = _run(box)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "5 cycles" in done.stdout
    assert "8 cycles" not in done.stdout


# --- hygiene ------------------------------------------------------------------

def test_script_is_ascii_lf_and_parses_under_powershell_51():
    data = SCRIPT.read_bytes()
    assert all(b < 0x80 for b in data)
    assert b"\r" not in data
    probe = ("$e = $null; [void][System.Management.Automation.Language.Parser]::"
             f"ParseFile('{SCRIPT}', [ref]$null, [ref]$e); "
             "if ($e.Count) { $e | ForEach-Object { $_.Message }; exit 1 }")
    done = subprocess.run(
        [_powershell(), "-NoProfile", "-NonInteractive", "-Command", probe],
        capture_output=True, text=True, timeout=120, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert done.returncode == 0, done.stdout + done.stderr


def test_no_literal_checkout_or_sibling_name_is_matched():
    code = "\n".join(line for line in SCRIPT.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("#"))
    assert "Riot Commander" not in code
    assert "Sibling-A" not in code
