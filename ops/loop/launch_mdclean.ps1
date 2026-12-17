# launch_mdclean.ps1 - arm the 2026-07-16 md-cleanup loop pinned STRICTLY to the
# ONE Claude Code session window titled config.mdclean.json claude_window_title.
# Mirrors launch_loop.ps1 live branch, plus:
#   - SELF-SERIALIZING vs a sibling tree's loop (the Sibling-A loop): if another
#     tree's AHK bridge is typing, spawn a hidden waiter that arms this loop only
#     after that bridge exits (two foreground-Send AHK bridges on one desktop WILL
#     interleave keystrokes). A foreign bridge is any AutoHotkey process running
#     an ops\loop\*.ahk script from a tree OTHER than this checkout - config-free,
#     so no sibling name is needed here (S144-T-2343: the guard matched a scrub
#     placeholder and never fired).
#   - SCOPED kills: this checkout's stale bridge and stale loop_controller.py
#     only, matched on "<root>\ops\loop\" derived at run time, never a literal
#     checkout name (S144-T-2344).
#   - VALIDATE FIRST: config, title, AutoHotkey, python, bridge, controller and
#     the window bind are all checked before any sentinel is deleted or any
#     process is killed, so a refused launch leaves a live run untouched
#     (S144-T-2345). A refusal exits 1 and writes control\mdclean_waiter_timeout.txt
#     (read it after a hidden waiter ends).
#   - the waiter is cancellable: a control\STOP that appears while it waits ends
#     it without arming (S144-T-2346).
#   - errors out instead of grabbing the first titled Claude window.
# -Ahk overrides the AutoHotkey v2 executable path.
[CmdletBinding()]
param(
  [switch]$Deferred,
  [string]$Ahk = "C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe"
)
$ErrorActionPreference = "Stop"
$py = "$env:LOCALAPPDATA\Programs\Python\Python314\python.exe"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ownLoop = "$root\ops\loop\"
$ctl = "$root\ops\loop\control"
$bridge = "$root\ops\loop\claude_gui_bridge.ahk"
$ctrl = "$root\ops\loop\loop_controller.py"
$cfg = "$root\ops\loop\config.mdclean.json"
$outcome = "$ctl\mdclean_waiter_timeout.txt"
$env:GEMINI_API_KEY = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User")

function Stop-Arm([string]$Why) {
  # Refuse: record why (the hidden waiter has no console), say it on stderr, exit 1.
  $line = "$Why; loop NOT armed ($(Get-Date -Format s))"
  try {
    New-Item -ItemType Directory -Force -Path $ctl | Out-Null
    Set-Content -LiteralPath $outcome -Value $line -Encoding ascii
  }
  catch {
    [Console]::Error.WriteLine("launch_mdclean: could not write ${outcome}: $($_.Exception.Message)")
  }
  [Console]::Error.WriteLine("launch_mdclean: $line")
  exit 1
}

function Test-OwnLoop([string]$CommandLine) {
  if (-not $CommandLine) { return $false }
  return $CommandLine.IndexOf($ownLoop, [StringComparison]::OrdinalIgnoreCase) -ge 0
}

function Get-ForeignBridge {
  Get-CimInstance Win32_Process -Filter "Name='AutoHotkey64.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match '\\ops\\loop\\[^\\"]+\.ahk' -and -not (Test-OwnLoop $_.CommandLine) }
}

function Read-Config {
  if (-not (Test-Path -LiteralPath $cfg -PathType Leaf)) { Stop-Arm "config $cfg not found" }
  try { $c = Get-Content -LiteralPath $cfg -Raw | ConvertFrom-Json }
  catch { Stop-Arm "config $cfg is not valid JSON ($($_.Exception.Message))" }
  if ($c -isnot [System.Management.Automation.PSCustomObject]) { Stop-Arm "config $cfg is not a JSON object" }
  $t = $c.claude_window_title
  if ($t -isnot [string] -or -not $t.Trim()) { Stop-Arm "config $cfg has no claude_window_title - cannot window-bind" }
  return $c
}

function Assert-Prereqs {
  foreach ($need in @(@("python", $py), @("AutoHotkey", $Ahk), @("bridge", $bridge), @("controller", $ctrl))) {
    if (-not (Test-Path -LiteralPath $need[1] -PathType Leaf)) { Stop-Arm "$($need[0]) not found at $($need[1])" }
  }
}

function Test-StopDropped {
  if (Test-Path -LiteralPath "$ctl\STOP") {
    Set-Content -LiteralPath $outcome -Value "cancelled: control\STOP appeared while waiting; loop NOT armed ($(Get-Date -Format s))" -Encoding ascii
    exit 0
  }
}

$config = Read-Config
Assert-Prereqs

if (-not $Deferred) {
  if (Get-ForeignBridge) {
    # A stale STOP would cancel the waiter at its first poll; the arm clears it anyway.
    Remove-Item -LiteralPath "$ctl\STOP" -Force -ErrorAction SilentlyContinue
    Start-Process powershell -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Deferred", "-Ahk", "`"$Ahk`"" -WindowStyle Hidden
    Write-Host "another tree's loop bridge is active - hidden waiter spawned; the RC md-cleanup loop arms itself when it exits (poll 60s, cap 8h; drop control\STOP to cancel)."
    exit 0
  }
}
else {
  $tries = 0
  while (Get-ForeignBridge) {
    Start-Sleep -Seconds 60
    Test-StopDropped
    $tries++
    if ($tries -ge 480) { Stop-Arm "another tree's loop bridge still alive after 8h" }
  }
  Start-Sleep -Seconds 120   # let the other run finish its final commit/push before we take the desktop
  Test-StopDropped
  $config = Read-Config      # the operator may have retitled the window while we waited
}
$title = $config.claude_window_title
$cycles = if ($null -ne $config.max_cycles) { $config.max_cycles } else { "?" }

# STRICT window-bind (LW a703ac1 parity): ONE claude.exe process owns MULTIPLE
# project windows (Image/RC/Claude), so Get-Process MainWindowTitle sees only one
# of them and a bare pid is AMBIGUOUS across all of them. Enumerate top-level
# windows, require exactly ONE titled config claude_window_title AND owned by a
# claude process, and bind its HWND. The bridge targets ahk_id only (no fallback).
if (-not ([System.Management.Automation.PSTypeName]'WinEnum').Type) {
  Add-Type -Language CSharp -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public class WinEnum {
  public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  public static System.Collections.Generic.List<string> ListWindows() {
    var rows = new System.Collections.Generic.List<string>();
    EnumWindows(delegate(IntPtr h, IntPtr l) {
      if (!IsWindowVisible(h)) return true;
      var sb = new StringBuilder(512);
      GetWindowText(h, sb, 512);
      if (sb.Length == 0) return true;
      uint pid; GetWindowThreadProcessId(h, out pid);
      rows.Add(((long)h).ToString() + "|" + pid + "|" + sb.ToString());
      return true;
    }, IntPtr.Zero);
    return rows;
  }
}
'@
}
$cpids = @(Get-Process claude -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
$rows = @([WinEnum]::ListWindows() | ForEach-Object {
  $p = $_ -split '\|', 3
  [pscustomobject]@{ Hwnd = $p[0]; OwnerPid = [int]$p[1]; Title = $p[2] }
} | Where-Object { $cpids -contains $_.OwnerPid })
$wins = @($rows | Where-Object { $_.Title -eq $title })
if ($wins.Count -ne 1) {
  $seen = ($rows | ForEach-Object { $_.Title }) -join ' | '
  Stop-Arm "need exactly ONE Claude window titled '$title' at arm time (found $($wins.Count)); claude window titles: [$seen] - retitle the executor session first (strict match, no fallback)"
}

# Everything validated: only now touch the previous run's state.
# pre-clean stale sentinels so a prior run's STOP cannot early-kill this one (same
# list as launch_loop.ps1: a stale ahk_heartbeat.txt reads as a LIVE bridge).
"STOP", "gemini.ready", "typed.flag", "claude.done", "cycle.txt",
"ahk_heartbeat.txt", "ahk_heartbeat.tmp", "ahk_partial.flag", "adjudicator_active.txt" | ForEach-Object {
  Remove-Item -LiteralPath "$ctl\$_" -Force -ErrorAction SilentlyContinue
}
# kill ONLY this checkout's prior controller (a relaunch would otherwise orphan it
# typing into the same window on its own stale deadline) and bridge instances
# (never another tree's, never RC itself).
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
  Where-Object { (Test-OwnLoop $_.CommandLine) -and $_.CommandLine -like "*loop_controller.py*" -and $_.ProcessId -ne $PID } |
  ForEach-Object { & taskkill /F /PID $_.ProcessId | Out-Null }
Get-CimInstance Win32_Process -Filter "Name='AutoHotkey64.exe'" -ErrorAction SilentlyContinue |
  Where-Object { Test-OwnLoop $_.CommandLine } |
  ForEach-Object { & taskkill /F /PID $_.ProcessId | Out-Null }
Start-Sleep -Milliseconds 300

Set-Content -LiteralPath "$ctl\target_hwnd.txt" -Value $wins[0].Hwnd -Encoding ascii
Set-Content -LiteralPath "$ctl\target_pid.txt" -Value $wins[0].OwnerPid -Encoding ascii
Set-Content -LiteralPath "$ctl\ahk_mode.txt" -Value "live" -Encoding ascii
Start-Process $Ahk -ArgumentList "`"$bridge`""
Start-Process $py -ArgumentList "`"$ctrl`"", "`"$cfg`"" -WorkingDirectory $root -WindowStyle Hidden
Write-Host "mdclean loop armed -> Claude window '$title' hwnd $($wins[0].Hwnd) (pid $($wins[0].OwnerPid)) cfg=config.mdclean.json ($cycles cycles, Tier-0 docs-only)"
