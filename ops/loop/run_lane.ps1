# run_lane.ps1 - detached runner for one headless lane worker (spawned hidden by
# ops/loop/lane_launcher.py). The worker reads its whole prompt from stdin, so
# there is no command-line quoting risk and no argv length limit.
#
# FLEET-KIT v10 (MAIN 0839 ORDER step 5, ruled: "RC: route lanes through spawn /
# the CLI, use effort="): the worker starts ONLY through the fleet kit, via
# ops/loop/fleet_route.py -> ops/fleet_kit/fleet_headless.spawn. Never `claude`
# from here. The route fails closed through ops/loop/headless_env.py first (exit
# 3, nothing started), then the kit applies its own proxy check, the
# 120-runs-per-24h budget, the lean flags (strict MCP + project,local sources;
# not --bare, RC floors live in project hooks), the hidden console, the usage
# line, the status file, FLEET_SUBAGENT_FIRST=off for the child and a
# whole-tree kill on timeout. fleet_route.py is resolved next to THIS file, and
# this runner always lives in the MAIN tree (lane_launcher RUNNER), so the
# budget / status / usage files land in the MAIN checkout while the child runs
# in the lane worktree ($Cwd). The lane progress file progress/lane-<i>.json is
# written by lane_launcher in the MAIN checkout before this runner starts.
#
# ASCII only (PowerShell 5.1 ANSI-decodes a no-BOM script).
param(
  [Parameter(Mandatory)][string]$PromptFile,
  [Parameter(Mandatory)][string]$Cwd,
  [Parameter(Mandatory)][string]$Log
)
$ErrorActionPreference = "Continue"   # native stderr must not kill the lane; it all goes to the log

# Ride the subscription route, never the API key. MEASURED 2026-08-02: the
# `gated` lane died 3s after spawning with "Credit balance is too low", because
# ANTHROPIC_API_KEY is set at MACHINE scope on Legion, the scheduled task that
# spawns lanes inherits it, and the CLI prefers it over the login. The kit's
# child_env strips it (and every provider switch) from the child as well; it is
# cleared here too so nothing else in this runner's tree can pick it up. Scoped
# to this process only; the machine-wide variable is left alone.
$env:ANTHROPIC_API_KEY = $null

# Wait long enough for the worker's background subagents (notably the
# non-negotiable verifier gate) to finish before the CLI terminates them. The
# default ceiling is 600s; MEASURED 2026-08-30 (lane 8 cycle 3): the verifier
# was still re-running the dual suite at 600s, the CLI killed it, and the worker
# exited 0 having committed NOTHING. 2400000 ms (40 min) stays bounded so a
# truly wedged task still exits. The kit's child env is a copy of this
# process's env, so the child inherits the ceiling.
$env:CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS = "2400000"

# The route prints the worker's result text; a pipe on Windows defaults to the
# ANSI code page, which cannot encode every character a result may carry.
$env:PYTHONIOENCODING = "utf-8"

# Model and effort come from ops/loop/config.json (executor_model,
# executor_effort) so the lanes track the loop controller instead of a second
# hardcoded copy that silently drifts. Operator 2026-09-16: the headless lanes
# run at effort HIGH - passed as the kit's own effort=, never an RC argv knob.
# Read via $PSScriptRoot, NOT the worktree cwd: $Cwd is a fresh worktree that
# may not carry a gitignored config. A missing or unparseable file keeps the
# fallback model and passes no effort (the kit then picks), because a lane must
# never fail to spawn over a config read.
$model = "claude-opus-5-5"
$effort = ""
try {
  $cfgPath = Join-Path $PSScriptRoot "config.json"
  if (Test-Path $cfgPath) {
    $cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
    if ($cfg.executor_model) { $model = [string]$cfg.executor_model }
    if ($cfg.executor_effort) { $effort = [string]$cfg.executor_effort }
    # MAIN ORDER 2026-11-14 0930 O1 (ruling D2, lane effort trial): config
    # lane_effort[<lane>] wins over executor_effort for that lane; every lane it
    # does not name keeps executor_effort. The lane is the prompt-file stem with
    # its s144- prefix cut (the note is lane-s144-<lane>; a lane name may hold a
    # dash, so the property is read by name, not as $cfg.lane_effort.<lane>). A
    # value outside the kit's EFFORTS is ignored, so a typo never fails a spawn.
    $stem = [System.IO.Path]::GetFileNameWithoutExtension($PromptFile)
    if ($stem -cmatch '^s[0-9]+-(.+)$' -and $cfg.lane_effort) {
      $laneEffort = $cfg.lane_effort.PSObject.Properties[$Matches[1]]
      if ($laneEffort -and ([string]$laneEffort.Value) -cmatch '^(?:low|medium|high|xhigh|max)$') {
        $effort = [string]$laneEffort.Value
      }
    }
  }
} catch {
  # any read or parse fault keeps the fallbacks set above
}
# FLEET-1b per-lane model (ops/loop/lane_run_ledger.py MODEL_TRIAL): the s144 driver
# sets RC_LANE_MODEL to an exact id for this one run, and it wins over the config. Any
# other shape is ignored, so the lane keeps the config model and still spawns.
if ($env:RC_LANE_MODEL -cmatch '^claude-[a-z0-9][a-z0-9.-]*$') { $model = $env:RC_LANE_MODEL }

$pyC = "$env:LOCALAPPDATA\Programs\Python\Python314\python.exe"
if (-not (Test-Path $pyC)) { $pyC = "python" }
$route = Join-Path $PSScriptRoot "fleet_route.py"
$note = "lane-" + [System.IO.Path]::GetFileNameWithoutExtension($PromptFile)

# KIT v30 LANE-MODEL (MAIN 2026-11-12 0345 ORDER, section 6): the lane's machine
# default, fleet_lanes.lane_model("RC", None, <note>) from key lane_model in
# ~/.fleet/lanes.json (MAIN's file; RC never writes it), is taken FIRST when it
# names a model. The kit's spawn applies it only when the caller names no model,
# and this runner always passes --model, so the runner reads it itself. Same
# semantics as the s144 driver's apply_lane_model: no entry, a read fault, a
# python that cannot start or any other shape keeps the model chosen above, so a
# lane never fails to spawn over this read. The kit dir is resolved next to THIS
# file (the MAIN checkout), run isolated (-I) with single quotes only, because
# PowerShell 5.1 does not escape a double quote inside a native argument.
$laneModelPy = "import sys; sys.path.insert(0, sys.argv[1]); import fleet_lanes as L; print(L.lane_model('RC', None, sys.argv[2]) or '')"
$kitModel = ""
try {
  $kitDir = Join-Path (Split-Path $PSScriptRoot -Parent) "fleet_kit"
  $kitModel = [string](& $pyC -I -c $laneModelPy $kitDir $note 2>$null)
} catch {
  $kitModel = ""
}
$kitModel = $kitModel.Trim()
if ($kitModel -cmatch '^(?:opus|sonnet|haiku|claude-[a-z0-9][a-z0-9.-]*)(?:\[1m\])?$') { $model = $kitModel }
# 6 h ceiling per lane run: the kit's spawn is bounded, so an unattended worker
# must be too (same ceiling as tools/headless_run.ps1). queue_loop's own cycle
# timeout still applies on top.
$timeoutS = "21600"

# Arguments as an ARRAY: PowerShell 5.1 drops an empty native argument, so a
# value that may be empty is appended only when set. The `--` separator hands
# the RC permission flag to the kit's extra=.
$routeArgs = @("--caller", "run_lane", "--note", $note, "--kind", "build", "--writes-code",
  "--model", $model, "--cwd", $Cwd, "--timeout", $timeoutS,
  "--prompt-file", $PromptFile, "--prompt-stdin")
if ($effort) { $routeArgs += @("--effort", $effort) }
# RM-2116: each run streams its claude output as stream-json into its own file beside
# the lane log (the kit's log_path=), so the rc-cause line in the usage row names the
# run's last tool_use, not only a permission-denied one. The .stream.jsonl name never
# matches lane_launcher's lane_<lane>_*.log run count; it is gitignored like the log.
$streamLog = [System.IO.Path]::ChangeExtension($Log, ".stream.jsonl")
$routeArgs += @("--log-path", $streamLog)
$routeArgs += @("--", "--dangerously-skip-permissions")

"lane start $(Get-Date -Format s) cwd=$Cwd model=$model kit_lane_model=$kitModel effort=$effort prompt=$PromptFile route=fleet_route" | Out-File $Log -Encoding utf8
# HOOKS GUARD (s197). On 2026-12-16 a worker unset core.hooksPath; worktrees share one
# config file, so every lane committed with no hooks for over four hours. Every lane
# launch passes here, so the executor's own gate_inactive_reason() is asked about the
# lane worktree right before the route. Only the exact answer "active" passes: a reason,
# a fault or no python at all starts nothing. A $Cwd with no .githooks is not a checkout
# of this repo and has no gate to check (same rule as gate_inactive_reason).
if (Test-Path -LiteralPath (Join-Path $Cwd ".githooks")) {
  $hooksPy = "import sys; sys.path.insert(0, sys.argv[1]); import executor as E; print(E.gate_inactive_reason(sys.argv[2]) or 'active')"
  $hooks = ""
  try {
    $hooks = [string](& $pyC -I -c $hooksPy $PSScriptRoot $Cwd 2>$null)
  } catch {
    $hooks = ""
  }
  $hooks = $hooks.Trim()
  if ($hooks -cne "active") {
    if (-not $hooks) { $hooks = "the hooks check could not run" }
    "lane refused $(Get-Date -Format s) - git hooks are off: $hooks; nothing started" | Out-File $Log -Append -Encoding utf8
    exit 3
  }
}
# `*>&1 |` merges every stream into the pipeline so Out-File sets the encoding
# (UTF-8): the redirection operators alone write UTF-16LE on Windows PowerShell
# 5.1 (MEASURED 2026-08-02, a mixed-encoding lane log). The reader stays
# tolerant of the old shape for logs already on disk
# (dashboard/routes_loop_status._decode_lane_log).
# FAIL CLOSED WHEN PYTHON ITSELF CANNOT START. A command PowerShell cannot
# resolve or launch (no interpreter, PATHEXT missing) sets NO exit code, and
# `exit $null` is exit 0 - MEASURED on PS 5.1: the lane logged "code=" and
# read as a clean run. The automatic variable is cleared first, so a stale
# value can never stand in for this call's, and anything that is not an
# integer afterwards is a refusal (exit 3, the old route's code).
$global:LASTEXITCODE = $null
try {
  & $pyC $route @routeArgs *>&1 | Out-File $Log -Append -Encoding utf8
} catch {
  "lane route error $(Get-Date -Format s): $($_.Exception.Message)" | Out-File $Log -Append -Encoding utf8
}
$code = $LASTEXITCODE
if ($null -eq $code -or "$code" -notmatch '^-?\d+$') {
  "lane refused $(Get-Date -Format s) - python could not start the fleet route ($pyC, exit code '$code'), nothing started" | Out-File $Log -Append -Encoding utf8
  exit 3
}
if ($code -eq 3) {
  # fleet_route logs every refusal (headless_env gate and kit alike) through
  # headless_env._log_refusal, in the MAIN checkout this runner lives in.
  "lane refused $(Get-Date -Format s) - fleet route refused (exit 3), nothing started; see logs\headless_route.log in the main checkout" | Out-File $Log -Append -Encoding utf8
  exit 3
}
"lane exit $(Get-Date -Format s) code=$code" | Out-File $Log -Append -Encoding utf8
exit $code
