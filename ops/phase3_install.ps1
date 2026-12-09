# Phase 3 installer for Legion-PC (section 11.12).
#
# Status (2026-10-31 launcher cutover): the cutover UNREGISTERED the
# RC-Phase3-Supervisor task below (docs/OPERATIONS.md, "Moved to the app") and
# the rc-shell service host now runs `-m agents.supervisor` itself, dev profile
# only. Do NOT re-run this script on a cut-over host: it would register a
# second starter beside the host (tools/rc_facts.py LAUNCHER_OWNED_TASKS flags
# that). Kept for a host that still registers the task.
#
# Idempotent: safe to re-run. Requires an elevated shell.
#
# What this does:
#   1. Removes the retired inbound LAN firewall rules, if present
#      (RC-Phase3-WebUI TCP 8890, RC-Phase3-WSIngest TCP 8891). RC is
#      single-machine and loopback-only (OPERATOR ORDER 2026-12-08), so no
#      inbound rule is needed: loopback traffic never crosses the firewall.
#   2. Task Scheduler entry "RC-Phase3-Supervisor":
#       - Triggers at startup, 30s delay
#       - Runs pythonw.exe -m agents.supervisor in the repo root
#       - Highest privileges as the installing account
#       - Restart 5x on failure, 1 min interval

$ErrorActionPreference = 'Stop'

$ProjectRoot  = Split-Path -Parent $PSScriptRoot
$PythonExe    = "$env:LOCALAPPDATA\Programs\Python\Python314\pythonw.exe"
$TaskName     = 'RC-Phase3-Supervisor'

function Remove-RetiredFirewallRule {
    param([string]$Name)
    $existing = Get-NetFirewallRule -DisplayName $Name -ErrorAction SilentlyContinue
    if ($existing) {
        Remove-NetFirewallRule -DisplayName $Name -ErrorAction SilentlyContinue
        Write-Host "retired LAN firewall rule removed: $Name"
    }
}

Write-Host '=== Phase 3 installer ==='
Write-Host "ProjectRoot: $ProjectRoot"
Write-Host "Python:      $PythonExe"
Write-Host 'Network:     loopback only (no inbound firewall rule)'
Write-Host ''

# --- 1. firewall: loopback-only, so the old LAN rules go -----------------
Remove-RetiredFirewallRule -Name 'RC-Phase3-WebUI'
Remove-RetiredFirewallRule -Name 'RC-Phase3-WSIngest'

# --- 2. scheduled task --------------------------------------------------
$action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument '-m agents.supervisor' `
    -WorkingDirectory $ProjectRoot

# Trigger: at the installing account's logon + 30s delay. Matches the existing
# RC-Supervisor convention (CLAUDE.md "Scheduled tasks"). With the
# machine set to auto-logon as that account, this is effectively
# at-boot. It runs as that account, not SYSTEM, because the box is
# 1-PC (ADR-011): RC, the supervisor and the game all live in the
# operator's own interactive logon session on this one machine, and
# $PythonExe is that account's per-user Python install.
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trigger.Delay = 'PT30S'

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 5 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

$principal = New-ScheduledTaskPrincipal `
    -UserId $env:USERNAME `
    -LogonType Interactive `
    -RunLevel Highest

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "scheduled task already present: $TaskName -- replacing"
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description 'Riot Commander Phase 3 -- agent-framework supervisor' | Out-Null

Write-Host "scheduled task registered: $TaskName"
Write-Host ''
Write-Host '=== done ==='
