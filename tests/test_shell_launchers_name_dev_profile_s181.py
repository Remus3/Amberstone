"""Every checkout launcher of rc-shell names --profile dev, so the app starts its services (s181).

Operator report 2026-12-05: "the companion overlay is not displaying properly",
clarified as BLANK. Measured live the same evening: the Desktop "Legion ON"
shortcut (tools/legion_on.ps1) had started rc-shell as ``electron.exe .``; the
companion window was up on screen titled "Amberstone" (the BrowserWindow
title, not the page's "Amberstone - Phase 3"), :8888 refused, and
ops/runtime/launcher_status.json had not been written since 2026-11-13.

Cause: since the 2026-10-31 launcher cutover the scheduled tasks are gone and
the rc-shell service host runs the supervisor (:8888) and the agents, but
rc-shell/src/launcher.js hostLaunchPlan starts that host on a checkout launch
only when a profile is NAMED (--profile dev or RC_LAUNCHER_PROFILE); with none
it returns ``checkout-launch-needs-profile`` and main.js loads the dead origin
straight into the companion, which paints nothing. tools/legion_on.ps1 and
rc-shell/launch_overlay.bat both launched with no profile.

The pin runs the shell's own hostLaunchPlan (node) over the argv each launcher
really passes, so it reads red for exactly the launch that left the companion
blank and green only when the host would start.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
LEGION_ON = REPO / "tools" / "legion_on.ps1"
LAUNCH_BAT = REPO / "rc-shell" / "launch_overlay.bat"
LAUNCHER_JS = REPO / "rc-shell" / "src" / "launcher.js"

_NODE = shutil.which("node")

# The canonical dev interpreter is resolved under env.LOCALAPPDATA, which launcher.js
# accepts only when it is an absolute path ON THE HOST OS. A Windows
# drive-letter literal is relative to node on a Linux runner, so CI read
# "no-interpreter" instead of the plan under test. The path is computed per host
# and the probe fakes the filesystem, so nothing under it needs to exist.
_LOCALAPPDATA = str(Path(tempfile.gettempdir()) / "rc-s181-localappdata")

_PLAN_JS = r"""
const lch = require(process.argv[1]);
const argv = JSON.parse(process.argv[2]);
const plan = lch.hostLaunchPlan({
  root: process.argv[3],
  argv: ["electron.exe"].concat(argv),
  env: { LOCALAPPDATA: process.argv[4] },
  isPackaged: false,
  parentPid: 4242,
  probe: () => "file",
});
process.stdout.write(JSON.stringify({ enabled: plan.enabled, reason: plan.reason, profile: plan.profile || null, command: plan.command || null }));
"""


def _plan(shell_args: list[str]) -> dict:
    out = subprocess.run(
        [_NODE, "-e", _PLAN_JS, str(LAUNCHER_JS), json.dumps(shell_args), str(REPO),
         _LOCALAPPDATA],
        capture_output=True, text=True, timeout=60, check=True,
    )
    return json.loads(out.stdout)


def legion_on_shell_args(text: str) -> list[str]:
    """The args legion_on.ps1 hands electron.exe: the literal after ``$electron + '"``."""
    code = [ln for ln in text.splitlines() if not ln.strip().startswith("#")]
    lines = [ln for ln in code if re.match(r"\s*\$cmdLine\s*=", ln) and "$electron" in ln]
    assert len(lines) == 1, lines
    m = re.search(r"\$electron\s*\+\s*'\"([^']*)'\s*$", lines[0])
    assert m, lines[0]
    return m.group(1).split()


def bat_shell_args(text: str) -> list[str]:
    """The args launch_overlay.bat hands electron.exe: the text after ``electron.exe"``."""
    lines = [ln for ln in text.splitlines()
             if re.match(r"\s*start\b", ln, re.IGNORECASE) and "electron.exe" in ln]
    assert len(lines) == 1, lines
    m = re.search(r'electron\.exe"\s*(.*)$', lines[0])
    assert m, lines[0]
    return m.group(1).split()


needs_node = pytest.mark.skipif(_NODE is None, reason="node not on PATH")


@needs_node
def test_premise_an_unnamed_checkout_launch_starts_no_host():
    """Positive control: the shape that left the companion blank reads disabled."""
    plan = _plan(["."])
    assert plan == {"enabled": False, "reason": "checkout-launch-needs-profile",
                    "profile": None, "command": None}


@needs_node
def test_premise_a_dev_profile_launch_starts_the_host():
    plan = _plan([".", "--profile", "dev"])
    assert plan["enabled"] is True and plan["profile"] == "dev", plan


@needs_node
def test_legion_on_launch_starts_the_service_host():
    args = legion_on_shell_args(LEGION_ON.read_text(encoding="ascii"))
    plan = _plan(args)
    assert plan["enabled"] is True and plan["profile"] == "dev", (
        f"tools/legion_on.ps1 launches rc-shell with {args!r}: hostLaunchPlan says {plan}, "
        "so no supervisor starts and the companion loads a dead :8888 (blank)")


@needs_node
def test_launch_overlay_bat_starts_the_service_host():
    args = bat_shell_args(LAUNCH_BAT.read_text(encoding="ascii"))
    plan = _plan(args)
    assert plan["enabled"] is True and plan["profile"] == "dev", (
        f"rc-shell/launch_overlay.bat launches rc-shell with {args!r}: hostLaunchPlan says {plan}")


def test_extractors_read_the_old_and_new_shapes():
    old_ps = """$cmdLine = '/c start "rcshell" /d "' + $rcShellDir + '" "' + $electron + '" .'\n"""
    new_ps = """$cmdLine = '/c start "rcshell" /d "' + $rcShellDir + '" "' + $electron + '" . --profile dev'\n"""
    assert legion_on_shell_args(old_ps) == ["."]
    assert legion_on_shell_args(new_ps) == [".", "--profile", "dev"]
    old_bat = 'start "" /d "%~dp0" "%~dp0node_modules\\electron\\dist\\electron.exe" .\n'
    assert bat_shell_args(old_bat) == ["."]


@needs_node
def test_the_interpreter_resolves_under_the_per_host_localappdata():
    """The injected LOCALAPPDATA is the one launcher.js really used: the canonical
    interpreter lies under it. Red if the snippet reverts to a hard-coded value."""
    plan = _plan([".", "--profile", "dev"])
    command = Path(plan["command"])
    assert Path(_LOCALAPPDATA) in command.parents, (plan, _LOCALAPPDATA)


def test_launchers_stay_ascii_lf():
    for p in (LEGION_ON, LAUNCH_BAT):
        raw = p.read_bytes()
        raw.decode("ascii")
        if p.suffix == ".ps1":
            assert b"\r\n" not in raw, p
