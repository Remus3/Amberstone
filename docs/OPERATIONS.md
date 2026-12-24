# Amberstone - Operations Reference

_Living document. Full ops command set for Legion sessions._

---

## Python interpreter

Canonical interpreter (the ONLY one with RC's dependency tree installed):

```
%LOCALAPPDATA%\Programs\Python\Python314\python.exe
```

Bare `py` is BANNED on every Legion runnable/doc surface: PEP 514 resolves it
to a pymanager runtime (`AppData\Local\Python\pythoncore-3.14-64`) with ZERO
third-party packages, so a launcher-spelled pytest run silently executes a
pytest-less interpreter (a past incident zeroed the test suite). Always spell
the canonical absolute path (quoted) in commands, hooks, docs, and scheduled
tasks. Guard test: `tests/test_bare_py_ban.py`. Claude Code hook commands spell
the same interpreter through the Windows `LOCALAPPDATA` variable, so no user
name or drive is written (section "Claude settings and hooks").

Use `pythonw.exe` for background daemons (no console window); `python.exe` for
scripts that need stdout.

---

## What "the suite is green" means (test scope)

**AUTHORITATIVE (RM-170, 2026-08-06; counts re-measured RM-322, 2026-09-04, refreshed same day).**
"Green" is a claim about a COMMAND, and this repo has more than one. Always name
the command; never say "the suite" unqualified.

**THE COUNTS BELOW ARE A MEASUREMENT, NOT A PIN.** They drift on almost every
commit and NOTHING guards them - deliberately, because a count guard here would
go red on any commit that adds a test, which is the same reason
`tests/test_docs_daemon_slayer_drift.py` refuses to pin `def test_` counts. Read
the date, and if it matters to your decision, re-measure. What IS stable is the
SHAPE: the trees named below, and those trees summing exactly to the repo-root
total whenever both halves are measured on the same day.

The repo has **five** test trees. `tests/test_skip_condition_hygiene.py:78`
is the single place that enumerates them (`_TEST_TREES`), and it is the
producing side - if you add a sixth tree, add it there:

| Tree | Tests collected | In `pytest tests`? | In the "dual suite"? | Run by any CI job? |
|---|---|---|---|---|
| `tests` | 21122 | yes | yes | yes |
| `agents/daemon_slayer/tests` | 10856 | no | yes | yes |
| `agents/agent3_testing/suite` | 359 | no | no | **no** |
| `tools/tests` | 348 | no | no | yes (RM-407, 2026-09-11) |
| `oss/win32_atomic_io/tests` | 38 | no | no | yes |
| **repo-root `pytest .`** | **32685** | | | |

Measured 2026-09-06 with `pytest <tree> --collect-only -q` from the repo root on
Python314, EXCEPT the `oss/win32_atomic_io/tests` row: that tree did not exist
then and was measured the same way on 2026-09-12. On 2026-09-06 the four trees
of the day summed exactly to the repo-root total (21122 + 10856 + 359 + 348 =
32685), so nothing was hiding. **The repo-root figure has NOT been re-measured
since `oss/win32_atomic_io/tests` landed, so it now understates the true total
by at least that tree's 38** - the five rows no longer sum to it, and that is a
stale measurement rather than a missing tree. **Re-measure before quoting any of
these - nothing guards them.** The previous figures here were taken on
2026-09-04 and `tests` had already drifted 20645 -> 21122 in two days.

The three percentages below are all derived from the 2026-09-06 four-tree
measurement and inherit its staleness:

- **`pytest tests`** covers 21122 of 32685 (65 percent). This is the NARROW bar.
- **The "dual suite"** (`tests` + the DS tree) that CLAUDE.md's Tier-2 rule and
  the DS batch ritual refer to covers 31978 of 32685 (98 percent).
- **`pytest .` from the repo root** is the only command that means "everything".

**"Not in the local suites" and "unrun in CI" USED to be different sets, were
the same set from 2026-09-06, and are DIFFERENT AGAIN since 2026-09-12.** The
`benchmarks` tree was the original sole member of the difference: outside both
local suites, but run in CI by CodSpeed. It was deleted along with
`.github/workflows/codspeed.yml` - see "Why CodSpeed was dropped" below, which
is what collapsed the two sets into one. `oss/win32_atomic_io/tests` now
occupies that slot for an unrelated reason: it is outside both local suites, but
it has its own `ci.yml` step and so gates a push. The distinction is recorded
here because it is live again, not merely so an older doc reads as stale. So
today one tree (`agents/agent3_testing/suite`, 359 tests) is outside both local
suites AND run by no CI job (RM-407 left it unwired on purpose: a measured
load-dependent flake, declared in `tests/test_ci_collects_orphan_suite_trees.py`
`_COLLECTION_ROOTS`), and two more (`tools/tests`, 348 tests, wired by RM-407 on
2026-09-11; `oss/win32_atomic_io/tests`, 38 tests) are outside both local suites
but ARE run by CI. This paragraph said until 2026-11-08 that `tools/tests` ran in
no CI job, two months after the step landed (S144-P-468);
`tests/test_operations_test_tree_ci_claims_s144p468.py` now joins the yes / no
column above to the real parse of `ci.yml` so it cannot say that again.

CI is still not two commands: there are **twelve** pytest invocation sites
across the two workflows that run pytest (a third, `patch-day-ddragon-sync.yml`,
runs none). Ten are in `ci.yml`: the `full-suite-shard` job's suite step (one
site, run as six parallel shards since 2026-12-17; `check` only reads their
verdict), and in `check` the fleet-kit ruff step, the two authored-source
hygiene calls, the docs-guard step, the hook-gate step, the build-order-table
step, the two orphan-tree steps and the push impact slice. Three of those are
`RC_REQUIRE_*=1 pytest` env-prefixed forms and the slice is a `python -m pytest`
form; a naive grep for a line starting with `pytest` misses all four. Two are in
`docs-guards.yml`, one of them a `python -m pytest` form fed by `xargs`. Not
counted: the `--collect-only` probes embedded in `python -c` in the orphan-tree
steps, which exist to prove a step collected something rather than to run tests.
Re-derived 2026-12-17.

Until RM-170 the repo's habitual green bar was quietly one of the narrow two,
and the trees outside it had gone red without anyone seeing it:
`tools/tests` carried two guard tests that had been failing since 2026-07-30
(commit `d0ad0569` added a DS-engine import to both CDragon extractors and did
not update their engine-independence guards), and `benchmarks` reported 7 red
"ERROR at setup" lines because the CI-only `pytest-codspeed` plugin was not
installed locally. Both were fixed; the point is that neither was VISIBLE.
(`benchmarks` no longer exists - it was deleted 2026-09-06 with CodSpeed.)

**Rules of thumb**
- Claiming "suite green" in a ledger entry, a commit message or a hand-off:
  write the command you actually ran plus the counts you actually saw.
- The pre-merge / pre-release bar is the `tools/done.md` TIER TABLE's Tier-2
  command: one run over `tests` + `agents/daemon_slayer/tests` through the kit
  suite gate (FLEET-COMMON 16c), with `--max-worker-restart=0` (RM-754). Never
  run a repo-root suite as a bar: CLAUDE.md bans it by name, because it has
  deleted the live supervisor lock. Historical record only (2026-08-06, after
  the RM-170 fixes, before that ban and the gate): an eight-worker repo-root run
  measured `29840 passed, 158 skipped, 8449 subtests passed`, zero failures and
  zero collection errors, in 232-278s across two runs.
- Tier-0/Tier-1 edits keep using the narrow, fast per-module runs - see
  CLAUDE.md "Execution Efficiency & Tooling Rules". This section defines what
  the words mean, it does not raise the per-edit verification tax.
- Name all the files of one selection in ONE pytest call. Since S144-R-220 a run
  that names many files (the docs-guards job, the push slice in ci.yml, a Tier-1
  guard selection) no longer builds the whole folder again for each name
  (`tests/_named_files_only.py`). The gain is only for such runs: a whole suite
  names folders and is not faster.
### Why CodSpeed was dropped (2026-09-06)

`.github/workflows/codspeed.yml` and the `benchmarks/` tree are DELETED. Do not
re-add either without a reason that answers the measurement below; the operator
decided this after it was quantified, so it is a settled call, not an oversight.

CodSpeed was added 2026-06-30 (PR #5) and ran 7 benchmarks over `item_advisor.py`
and `composition_advisor.py` on every non-.md push, about 60 seconds a run and
100+ runs in the trailing 30 days. Every run was green. It never appears in
`docs/LEDGER.md` as having caught anything - all 12 mentions there are workflow
and minute-saver configuration.

The reason it could not catch anything: **it was pointed at code that does not
change.** Measured over the trailing 90 days, `composition_advisor.py` took 1
commit (last 2026-06-14) and `item_advisor.py` took 3 (last 2026-06-19). Over
the same window `agents/daemon_slayer/` took **310**. The engine that actually
churns had no perf coverage at all, and still does not - the `test_*_benchmarks`
modules under `tests/` are DOMAIN benchmarks (reference build quality against
`rewind_history.db`), not timing. A perf gate on static code is green by
construction, which is why nobody read the dashboard.

If perf coverage is ever wanted, the target is the DS engine, and the cost to
weigh is maintaining benchmarks for something that changes 310 times a quarter.
The two modules CodSpeed watched are live-reachable (`app/_game_lifecycle.py`,
`app/__init__.py`, `coaches/aram_coach.py`, `dashboard/_liveclient.py`) - they
were the wrong TARGET, not dead code.

### `RC_REQUIRE_DS_ENGINE=1` - green does not mean the DS routes were tested

**On Legion, set this.** Twenty-eight skip control points across nineteen test
modules gate on the Daemon Slayer engine answering on `:8860`. That gate is
CORRECT - CI and a fresh clone genuinely have no engine, and no workflow starts
one (RM-119 class B2, 2026-08-06: all sites audited, all class A, none dead).
But it means a WEDGED engine makes every live-route test vanish and the run
still reports green. A wedged DS reads as task Running + port LISTENING + live
PID, and only an HTTP request finds it (memory
`reference_ds_wedges_with_every_signal_green`).

```powershell
$env:RC_REQUIRE_DS_ENGINE = "1"
python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300
```

That is the `tools/done.md` TIER TABLE command (`<id>` = your claims owner id);
the gate's child inherits the variable.

With it set, a down or wedged engine becomes an AssertionError instead of a
skip, and `tests/test_ds_live_route_gate.py` additionally probes every route in
`server._POST_ROUTES` and checks `/health` reports the ENGINE_VERSION this
checkout declares. Unset, every gate behaves exactly as before.

### Python 3.12 tools venv (RM-2186)

CI runs pytest on Python 3.12; the default local interpreter is newer, so a
3.12-only red cannot be reproduced there. A tools venv lives at
`<sidecar>\RC\Tools\py312-ci` (sidecar root: `python ops/loop/scratch_root.py`,
Tools is the sibling of Scratch; ADR-019 pre-answers venvs under it).

- Create (uses an already-installed 3.12; never install Python elsewhere):
  `<absolute path of an installed 3.12 python.exe> -m venv <sidecar>\RC\Tools\py312-ci`
- Install the CI set. The lock is a manylinux lock without colorama, so
  `--require-hashes` refuses on Windows; use
  `<venv>\Scripts\python.exe -m pip install --no-deps -r .github/ci/requirements-ci.txt`
  then `pip install colorama`.
- Use: no activation needed, call `<sidecar>\RC\Tools\py312-ci\Scripts\python.exe`
  directly from the repo root.
- One test file: `<venv python> -m pytest tests/test_fleet_kit_conformance.py -q`.
- A WHOLE suite never runs from this venv by hand: only through
  `fleet_suite_gate.py run --owner <id> -- <venv python> -m pytest ... -n 4 --dist loadfile --max-worker-restart=0`.

Nothing sets it automatically - not CI, not `ops/`, not a scheduled task. That
is the deliberate difference from its two siblings `RC_REQUIRE_HOOK_GATE` and
`RC_REQUIRE_BUILD_ORDER_TABLES`, which CI DOES set: no GitHub runner has a
Daemon Slayer, so there is no CI job to set it in. It is an operator/Legion
knob, and this paragraph is the only place outside test source that says so.

---

## Quick health check

```powershell
# Full health JSON
python -c "import json; print(json.dumps(json.loads(open(r'ops/runtime/health.json').read()), indent=2))"

# Log tail (today)
python -c "import time; from pathlib import Path; print(Path('logs/'+time.strftime('%Y-%m-%d')+'.log').read_text(encoding='utf-8',errors='replace')[-4000:])"

# Daemon Slayer (:8860) log tails - launcher log, then engine log (see Useful file locations; a file not written yet is skipped)
python -c "from pathlib import Path; [print(p, p.read_text(encoding='utf-8',errors='replace')[-4000:], sep='\n') for p in map(Path, ('logs/daemon_slayer_startup.log', 'logs/daemon_slayer.log')) if p.exists()]"
```

Via HTTP (dashboard must be up):
```
curl -k https://127.0.0.1:8888/api/health/all   # fleet health (RC + peers)
curl -k https://127.0.0.1:8888/api/state         # current game state
curl -k https://127.0.0.1:8888/metrics           # Prometheus counters
curl http://127.0.0.1:8889/health                # vision server health
curl http://127.0.0.1:8860/health                # Daemon Slayer engine health
```

---

## Restart RC

**Normal restart** (supervisor picks up within ~5s):
```
echo restart > restart_trigger.txt
```

**Verify:** read `ops/runtime/health.json` - confirm new `pid`, `alive=true`, `last_reload_ok=true`.

This restarts the RC process (:8888) only. The vision server (:8889), DS (:8860), the match-DB MCP
(:8861) and the Phase 3 supervisor (:8890 / :8891) are SEPARATE processes that keep running their old
code; each restarts its own way (below).

**Hard fallback** (if supervisor is also dead): since the 2026-10-31 launcher cutover there is no
`RC-Supervisor` task. The rc-shell service host runs the supervisor and restarts it when it exits with
an error (`restart: on-failure`, backoff from 1 s, `ops/launcher/services.json`), so a hung one is ended
by pid and comes back by itself:
```powershell
python -c "import json; [print(s['name'], s['state'], s['pid']) for s in json.load(open(r'ops/runtime/launcher_status.json'))['services']]"
taskkill /F /PID <supervisor pid>        # never Stop-Process - hangs MCP pipe
```
More than 5 exits in 300 s and the service reads `failed` until the app restarts. If the host itself is
gone (`ops/runtime/launcher_status.json` older than 30 s, or `state` `halted`), quit the app and launch it
again: from `rc-shell`, `node_modules\electron\dist\electron.exe . --profile dev`
(`rc-shell\launch_overlay.bat` and `tools\legion_on.ps1` pass `--profile dev` too since s181; a
launch with no profile starts NO service and the companion paints blank on a dead :8888).

**Never** `Stop-Process` (hangs the MCP pipe) - use `taskkill /F /PID`. `scripts\restart.bat` is a last
resort only (CLAUDE.md "Restart workflow"): it ends EVERY `pythonw.exe` (the service host and its agents
included) and starts `main.py` bare, outside the host and with no supervisor; relaunch the app after it.

### Restart the Phase 3 supervisor (:8890 / :8891) - it does NOT hot-reload

`agents.supervisor` is its own process: the service host's `phase3_supervisor` (dev profile only; the
`RC-Phase3-Supervisor` task before the 2026-10-31 launcher cutover). RC's hot_reload and
`restart_trigger.txt` restart only the :8888 dashboard, so a change to code the supervisor imports -
`dashboard/_handler.py`, the shared HTTP gates `core/http_host_gate.py` and
`core/http_head_deadline.py`, `agents/_supervisor_*.py`, `agents/agent2_backend/ws_server.py` - keeps
running the OLD code on :8890 / :8891 until this process restarts (measured session 128: the RM-772 ..
RM-774 Host-gate change reached :8888 at once and :8890 only after a restart; RM-819 (b), recipe from
LEDGER 1743 / 1748). After merging such a change:
```powershell
netstat -ano | findstr "LISTENING" | findstr ":8890"   # the last column is the pid
taskkill /F /PID <pid>        # never Stop-Process
```
The service host starts it again (`restart: always`, backoff from 1 s); nothing else starts it.

The frozen supervisor's Phase 3 watcher (`ops/rc_supervisor.py` `_Phase3Watcher`) does this kill by itself
when `agents/**/*.py` (outside `daemon_slayer`) is newer than the process. Since s202 C9:
- While `agents/state/task_queue.jsonl` shows a task this process is running, the kill waits until the task
  ends, at most 1800 s in all. `ops/runtime/logs/supervisor.log` says `kill deferred` once. A manual
  `taskkill` does not wait, so read `curl http://127.0.0.1:8890/api/queue` first. The post-game analyzer
  has a row too (`auto-analyze`), and a running task cannot be dismissed (409) (RM-2249).
- A hung process (heartbeat older than 30 s) is killed at once, task or not.
- With no process left to kill the watcher only reports: `awaiting_launcher` (WARN), or `launcher_gave_up`
  (ERROR) once the host reads `failed` (more than 5 exits in 300 s). Each is one incident per state change,
  then one an hour. After `launcher_gave_up`, fix the cause in `ops/runtime/logs/service_host.log`, then
  quit the app and launch it again.
- The kill also waits until the new code imports (`stale_code_unstartable`, ERROR) and never ends a process
  it cannot identify (`identity_unknown`, ERROR). A dead Phase 3 with no launcher status under 30 s old reads
  `launcher_silent` (ERROR). A Phase 3 that has not written its first heartbeat is held for up to 60 s
  (`phase3_starting`, quiet).

**Verify, do not trust the exit code:** a NEW pid listens on :8890 and :8891
(127.0.0.1 only), `curl http://127.0.0.1:8890/api/queue` answers 200, and the change's own shape
holds (for a Host-gate change: the same GET with `-H "Host: rebind.example"` answers 421).

The other servers that import the shared gates restart their own way: DS :8860 by `taskkill /F /PID`
of the :8860 pid - RC's DsWatchdog (`core/daemon_slayer_client.py`, inside main.py) finds nothing
listening and no DS booting on its next 30 s tick and starts `tools/start_daemon_slayer.py` as its own
child (no `RC-DaemonSlayer` task since the 2026-10-31 launcher cutover; snapshot load ~35 s; verify
`curl http://127.0.0.1:8860/health` serves the new `engine_version`; with RC down nothing restarts DS;
if it does not come back, read the tails of `logs/daemon_slayer_startup.log` (the launcher: port
preflight, exit code, an unhandled traceback) and `logs/daemon_slayer.log` (the engine, WARNING and above only, so no start line, RM-2106)),
Mission Control :8895 through `RC-MissionControl` (see Mission Control below), the vision server
:8889 by killing its own process (it is a separate `pythonw moon_vision_server.py`, NOT in RC, so an
RC restart does not reload it; RC's VisionWatchdog respawns it - see Vision server below), and the
DS + match-DB MCP server :8861 through `RC-DS-MatchDB-MCP` (see Local DS + match-DB MCP below).

---

## Scheduled tasks (Legion)

| Task | Trigger | Context | Description |
|---|---|---|---|
| `RC-MissionControl` | At logon + a `-Once` trigger with a 1-min indefinite repeat (`tools/install_mission_control_task.ps1`) | operator account / Highest | Runs `pythonw.exe mission_control.py` - the :8895 control plane. Deliberately its OWN scheduled task, not an `rc_supervisor` entry: RestartCount 3 / RestartInterval 1 min gives self-restart on crash, and the repeat trigger makes Task Scheduler itself the watchdog (`MultipleInstances=IgnoreNew` no-ops while alive; process dead -> next tick starts it). An RC restart for a game-overlay change must never touch the control plane (S10, decoupled 2026-07-31) |
| `RC-MoonSyncPoller` | At logon | operator account / HIGHEST | ONE machine-wide cross-repo channel poller for all five participants (`pythonw.exe tools/moon_sync_poller.py`). Named-mutex singleton - a second poller anywhere on the box is forbidden by the channel contract. Idle-tiered ladder; writes `%LOCALAPPDATA%\moonsync\status.md`. Read it with `--status` or the `/api/moon-sync-status` route; see the section below |
| `RC-DS-MatchDB-MCP` | At logon (operator-gated) | operator account | Local DS + match-DB MCP (:8861) |
| `RC-CostHealthWatchdog` | At startup + periodic | SYSTEM | Detect-and-propose cost + health watchdog (`tools/cost_health_watchdog.py`) |
| `RC-CIWatchdog` | At startup + periodic (PT2M) | operator account / armed, but State `Disabled` (measured 2026-09-20; last ran 2026-09-11) | Unattended headless-claude red-main CI auto-fixer; on the ci-fix PR's OWN green CI it lands the fix LOCALLY as one operator commit through fleet_gitlock and closes the PR - never a GitHub merge (`tools/ci_watchdog.py`, isolated worktree `<ci-watchdog-worktree>`; item 622; land-locally 2026-10-09). Kill: create `ops\runtime\ci_watchdog\HALT` or `Disable-ScheduledTask RC-CIWatchdog` |
| `RC-LiveFlipWatcher` | At logon | operator account | DS live-flip seam watcher + toast (`tools/live_flip_watcher.py`) |
| `RC-PostmortemAnalyze` | Weekly | operator account | Postmortem analyze + restart (`ops/run_postmortem_with_restart.ps1`) |
| `RC-UpstreamDriftCheck` | Daily | operator account | Upstream content-drift detector, 5 signals: ddragon / meraki / cdragon / 101.qq duo-synergy shape (RM-131) / cdragon queue catalog (RM-128) (`tools/upstream_drift_check.py`); with `--spec-watch` also the P1-3 spec / patch watch (`tools/spec_watch.py`: new patch / champion / item / field keys posted once to `ops/runtime/spec_watch_events.jsonl`, exit 2 on an unreadable spec) - the installer passes it, the live task needs a re-install to pick it up |
| `RC-DDragonMirrorRefresh` | Daily 03:30 | operator account | `tools/ddragon_mirror_refresh.py --check-changed` |
| `RC-RewindCatchup` | Weekly Sunday 04:00 | operator account | `scripts/rewind_catchup.py` (pull new Match-V5 records into rewind_history.db) |
| `RC-RoflArchive` | Every 15 min | operator account / HIGHEST | The OPERATOR's own replays: `tools/rofl_archiver.py --pull --lcu-path --extract --highlights --quiet`. Archive root = `%RC_ROFL_ARCHIVE_DIR%` (user-scope env, read by `core/rofl_archive.py default_archive_dir()`, the one resolver; moved off C: 2026-10-19, then from the drive root to the RC sidecar `Archive` folder 2026-11-17 with the env var repointed in the same act, MAIN ORDER 2145; never a drive-root path, CLAUDE.md SCRATCH ROOT) |
| `RC-RoflDedupe` | Daily 05:30 | operator account | `tools/rofl_dedupe.py --apply` - de-duplicates the `.rofl` archive downstream of the 15-min `RC-RoflArchive` pull. Daily is correct: the archiver can pull the same game more than once across its 15-min ticks, and de-duping once after the day's pulls is cheaper than per-tick |
| `RC-ReplayRosterPull` | Hourly | operator account / HIGHEST | TRACKED PLAYERS' ranked replays into the role-partitioned corpus: `tools/replay_roster_pull.py --quiet --log-file logs/replay_roster.log`. Roster: `data/replay_roster.json`. **Cadence is not cosmetic** - `/replays` holds only the 5 most recent retained games per account and has NO fetch-by-match-id route, so a game nobody pulls during its residency is lost permanently (measured twice on 2026-07-26: two specifically requested matches had already rotated out). Five games is the whole window, so hourly leaves roughly a 2.5x margin over a fast laddering session. Log: `logs/replay_roster.log` (pythonw discards stdout, so `--log-file` is mandatory here) |
| `RC-ReplayChainWatch` | Every 15 min | operator account / HIGHEST | Session-independent watchdog for the replay ingest chain (`tools/replay_chain_watch.py`). Re-enables `RC-ReplayRosterPull` and runs the event-pattern miner ONCE the long ingests (`timeline_ingest`, `build_rank_baselines`) have finished. **Exists because those follow-ups used to be held in a chat session:** if the session ended first, the roster task stayed Disabled and games rotated out of the 5-wide `/replays` window permanently, which is unrecoverable (no fetch-by-match-id route). Idempotent - no-ops while any ingest is running, never re-enables an already-enabled task, and mines only when the corpus grew. `--status` reports without changing anything |
| `RC-WeeklyHygiene` | Weekly Sunday 04:17 | operator account; State `Disabled` (measured 2026-09-20; last ran 2026-09-06) | Unattended `/weekly-hygiene` pass via headless Claude (`tools/weekly_hygiene_run.ps1`; install `ops/install_RC_WeeklyHygiene.ps1`). **The `Disabled` state is INTENT, not a defect** - see "Why three headless-claude tasks are Disabled" just below this table for the reason and the re-arm precondition |
| `RC-InboxResponder` | Every 5 min (`-Once` + 5-min indefinite repeat), S4U | Installing account / Highest | **Install-on-demand, NOT registered by default, and registered DISARMED.** Runs `pythonw.exe tools/inbox_responder_runner.py --cycle` to answer cross-repo inbox notes (install / probe / remove: `ops/install_RC_InboxResponder.ps1`). Registering it arms NOTHING - the runner answers only while the operator's hand-written `ops\runtime\inbox_responder_agreement.json` is present and valid; with no record every tick terminates `disarmed/no_agreement`, which is exactly how you prove the task fires. Kill switch is the flag `ops\runtime\INBOX_RESPONDER_STOP` (checked at the first gate AND again just before delivery, so a late STOP holds a finished draft), never `Disable-ScheduledTask` - that is maintenance-off only. One-shot dry run: write `ops\runtime\INBOX_RESPONDER_DRY` holding the scratch dir path; the runner consumes the flag before the cycle, so it beats a live agreement for that one tick and cannot repeat |
| `RC-PatchRefresh` | Weekly Wednesday | operator account | `data_pipeline.py all` |
| `RC-Phase3-PeriodicAudit` | Scheduled | operator account | Phase 3 periodic audit |
| `RC-TeamClaudeProxy` | At logon | operator account / HIGHEST | Operator utility, NOT RC infra: headless `teamclaude` multi-account Claude-subscription failover proxy on `:3456`, launched hidden via `%USERPROFILE%\teamclaude_proxy_hidden.vbs`, which waits on the relaunch loop `teamclaude_proxy_loop.bat` (MAIN PROXY-1, 2026-10-11), so the task is long-lived by design: it stays Running (LastTaskResult 267009) and `tools/rc_facts.py` lists it in `LONG_LIVED_SERVICE_TASKS`. Inert until a client sets `ANTHROPIC_BASE_URL=http://localhost:3456` (`teamclaude run --no-mitm`); does not touch RC or the dashboard. Config + live OAuth tokens live in `%USERPROFILE%\.config\teamclaude.json` (non-repo, do NOT commit). Probes account-wide weekly quota hourly (`quotaProbeSeconds`, reads `/api/oauth/usage`, spends nothing). Activity log: same dir, `teamclaude_activity.log` |
| `RC-ClaudeQuotaWatch` | Every 2h | operator account / HIGHEST | Operator utility: `pythonw <repo>\tools\claude_quota_watch.py` (MOVED into the repo 2026-08-01 from `%USERPROFILE%\`, and the task repointed, because out-of-repo means unguardable - it was the measured console flash and no test here could see it) reads acct A's weekly `unified7d` from teamclaude and fires ONE Windows toast (per weekly window) at >=90% telling the operator to switch the Claude GUI login from the primary account to the failover one. Both identities are read from the environment (`RC_CLAUDE_ACCT_A` / `RC_CLAUDE_ACCT_B`); unset, the watcher no-ops. Needed because the MSIX desktop GUI bypasses the proxy, so failover there is a MANUAL account switch. State: `~\.config\claude_quota_watch_state.json` |

| `RiotCommander` | At logon | operator account / HIGHEST | **NOT RC infra - machine-local cruft, documented so the count reconciles.** A bare task at TaskPath `\` (no `RC-` prefix), running `pythonw.exe main.py` in `<repo>`. It carries a logon trigger, and while it was ENABLED that trigger started an unmanaged SECOND RC process on every logon which raced `RC-Supervisor` for `:8888` and lost - which is why it stayed invisible: it failed, RC worked, nothing surfaced. **Live re-probe 2026-09-15: `State=Disabled`, `NextRunTime` empty, `LastRunTime` 2026-09-06 19:50:50, `LastTaskResult=1` - so the trigger no longer fires and it starts nothing today.** (The superseded 2026-08-08 probe read `State=Ready`, LastRun 2026-08-05; the present-tense "starts a second process" wording belonged to that reading and was false by the time this row was next edited.) NO repo artifact creates it (`ops/install_startup.bat` makes a differently-named `RiotCommanderWatcher.lnk` shortcut - different mechanism, not this). Most likely hand-made before `RC-Supervisor` existed. **Deleting it is a system-settings change and is OPERATOR territory - no headless lane may remove it.** Before deleting, confirm it is not load-bearing: stop it, log out and back in, and confirm `ops/runtime/health.json` still reports a live pid |

**Moved to the app - the launcher cutover (applied 2026-10-31, s146).** `tools/launcher_cutover.ps1 -Apply`
UNREGISTERED `RC-Supervisor`, `RC-LCUAgent`, `RC-LiveClientRelay`, `RC-HotkeyListener`,
`RC-Phase3-Supervisor` and `RC-DaemonSlayer` (`RC-DSKeepalive` was never registered); their XML backup
is in gitignored `ops\runtime\launcher_cutover\cutover-<stamp>\` (section "Launcher cutover" below). The
rc-shell service host (`ops/launcher/service_host.py`, manifest `ops/launcher/services.json`) now runs
the supervisor (-> `main.py` -> vision :8889 and DS :8860 through RC's own watchdogs),
`tools/lcu_agent.py`, `tools/liveclient_relay.py`, `tools/hotkey_listener.py` and, dev profile only,
`agents.supervisor`, all in one job object; live state in `ops/runtime/launcher_status.json`. **No
autostart, by design** (`docs/PACKAGING_PLAN.md` 3.2): after a Windows restart nothing RC runs until the
operator launches rc-shell with `--profile dev` (`node_modules\electron\dist\electron.exe . --profile dev`
from `rc-shell`), and quitting the app stops all of it. Post-restart check:
`powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools\launcher_cutover.ps1` (no switch) exits 0
with no listener on 8888 / 8889 / 8860 and all seven tasks not registered. `tools/rc_facts.py` reads the
seven as absent-as-expected (`LAUNCHER_OWNED_TASKS`), flags any that is registered again (a second
starter beside the host), prints the shell host line, and reports RC down as by-design while no host and
no app task is up. Per-service restarts: "Restart RC" above. Never re-run `tools/install_daemon_slayer_task.ps1`,
`tools/install_ds_keepalive_task.ps1` or `ops/phase3_install.ps1` - each re-registers a task the host
now replaces.

**Why three headless-claude tasks are Disabled - this is INTENT, not a defect.**
`RC-CIWatchdog`, `RC-WeeklyHygiene` and `RC-InboxResponder` were all disabled by
the operator on 2026-09-11, in the same wrap that stopped the headless loop
(recorded at `docs/history_notes.md:1032-1035`). Do NOT re-diagnose a `Disabled`
state on any of the three as a fault, and do not re-enable one as a "fix". The
loop itself was halted by `ops/loop/control/STOP`, written 2026-09-11 17:32:14
and still on disk, reading `operator 2026-09-11 17:32 - finish cycle 8, then
disarm for /done. No cycle 9.`

The re-arm precondition, quoted as recorded: "The STOP file is still on disk, so
a re-arm has to clear it deliberately. [...] Re-arming the loop means clearing
STOP **and** re-enabling those three deliberately." Both halves are required -
clearing STOP alone leaves the three tasks Disabled, and re-enabling the tasks
alone leaves STOP in force. Note that for `RC-InboxResponder` even re-enabling
the task still arms nothing on its own: its own row above is authoritative there
(the hand-written agreement record is the arming gate, and a missing record makes
every tick terminate `disarmed/no_agreement`).

Re-probed live 2026-09-30: `ops/loop/control/STOP` present with the content
quoted above, and `Get-ScheduledTask` reports State `Disabled` for all three.

Live task count is **21**: 20 `RC-*` plus the bare `RiotCommander` above
(measured 2026-10-31 after the launcher cutover unregistered six `RC-*`; it
was 27). `RC-InboxResponder` is install-on-demand and used to be excluded
from this count; it IS registered and IS counted here, so removing it takes
the count to 20.

Check state (the `RC-*` glob alone MISSES `RiotCommander`, which is exactly how it went undocumented for so long - and note the name: the bare task was NEVER renamed by the product rename, so a filter spelled `Amberstone` matches nothing and silently returns the `RC-*` count alone):

```powershell
Get-ScheduledTask | Where-Object { $_.TaskName -like 'RC-*' -or $_.TaskName -eq 'RiotCommander' } | Select-Object TaskName, State
```

Subscription failover routing: MEASURED 2026-07-29 - the MSIX Claude desktop GUI does NOT honor `ANTHROPIC_BASE_URL` (it talks to claude.ai's own app backend, not `api.anthropic.com`; the proxy activity log stayed empty after live GUI prompts). So the GUI CANNOT be transparently routed through the teamclaude proxy. The user-wide var was set then REMOVED (it only helped the CLI/headless surfaces the operator does not use, and added proxy-down fragility to the headless RC-* Claude tasks). GUI failover is therefore MANUAL: switch the desktop login from acct A to acct B when acct A's weekly quota is high - `RC-ClaudeQuotaWatch` toasts the reminder at >=90%. The `cf` shim (`%USERPROFILE%\AppData\Roaming\npm\cf.cmd`) remains for an explicit failover-backed CLI session if ever wanted.

RC coaching stays on the direct API regardless: it uses the Console API key (`API-Key-Claude.txt`), not the subscription. Key lookup (ENV-APIKEY, MAIN order 2026-10-13): every reader goes through `core/anthropic_key.py` - the process variable `ANTHROPIC_API_KEY` first when usable (only when the parent environment carries it: no launcher sets it), then `API-Key-Claude.txt` at the repo root (gitignored). `start.bat`, `scripts\restart.bat` and `scripts\start_debug.bat` run `core/anthropic_key.py` itself as their key check (RM-810): after `cd /d` to the repo root, with an absolute interpreter (`python-embed` first, else `python.exe` found by the PATH search of `for`, retried over a quote-stripped copy of PATH only when that misses; never the caller's folder), they keep a usable inherited variable, clear an unusable one, and `start.bat` refuses to start when no usable key exists or the check cannot run. No user- or machine-scope variable is needed or wanted: an inherited one can move a `claude` session's billing to the API. `install.bat` writes the key file and never runs `setx`. Every production `anthropic.Anthropic(...)` pins `base_url="https://api.anthropic.com"` (defense-in-depth in case the user-wide var is ever re-set); `tests/test_anthropic_base_url_pin.py` guards it (fails on any unpinned or new construction site). Keep the pins.

### Launcher cutover (PKG-7) - OPERATOR ONLY

`tools/launcher_cutover.ps1` moves the RC app off its scheduled tasks so the packaged launcher
(rc-shell + `ops/launcher/service_host.py`) owns the services (`docs/PACKAGING_PLAN.md` section 5).
It is an elevated, operator-only, one-time act: no session, lane or loop runs it with `-Apply`.

- Scope: exactly `RC-Supervisor`, `RC-LCUAgent`, `RC-LiveClientRelay`, `RC-HotkeyListener`,
  `RC-Phase3-Supervisor`, `RC-DaemonSlayer` and `RC-DSKeepalive`, plus `RC-LiveFlipWatcher` only
  with `-IncludeLiveFlipWatcher` (the launcher does not run that watcher, so it then stops running
  at logon at all). It UNREGISTERS and never disables (a disabled `RC-DaemonSlayer` makes RC's
  DsWatchdog raise instead of starting DS itself; plan S9). Every other task in the table above
  stays, and deleting the bare `RiotCommander` stays a separate operator call.
- `-IncludeLiveFlipWatcher` removes `RC-LiveFlipWatcher` with NO launcher replacement: nothing
  runs the DS live-flip watcher afterwards (a `-Rollback` re-imports it with the rest of that backup).
- Default = DRY RUN: with no switch it reads each task, exports its XML in memory (proving the
  backup will work), prints what it would write and unregister, the listeners on 8888 / 8889 /
  8860 and `ops/runtime/launcher_status.json`, and changes nothing - no task, no file, no
  process. Only `-Apply` changes anything; `-WhatIf` always wins over `-Apply`; `-Apply` refuses
  (exit 2) in a shell that is not elevated. It never starts, stops or kills a process or a task.
- Exit codes: 0 done or plan printed; 1 a step failed or a backup was refused; 2 refused before
  any change (not elevated, no backup to roll back, bad switches).

Steps (run from the repo root; Windows PowerShell 5.1 or pwsh):

1. Stage 0, no change: launch the app beside the tasks (`--profile dev` on this checkout) - it
   attaches and starts nothing (plan 3.3). Confirm the shell, the starting view and the update
   check.
2. Dry run (no elevation needed):
   `powershell -NoProfile -ExecutionPolicy Bypass -File tools\launcher_cutover.ps1`.
   Each listed task shows its state, logon type, run level and exported XML size, or
   `not registered - nothing to do`.
3. Stage 1, elevated: the same command plus `-Apply`. It writes a NEW gitignored folder
   `ops\runtime\launcher_cutover\cutover-<yyyyMMdd-HHmmss>\` holding one `<task>.xml` each
   (UTF-16, as Task Scheduler exports it) and `manifest.json` (prior state, logon type, run
   level, sha256 per file), reads every file back against its sha256 - any failure stops the
   run before the first unregister - then unregisters each task and reads back that it is gone.
4. Stage 2 proof: restart Windows. An unregistered task does not stop the process it started,
   and a sign-out alone leaves running both the boot-trigger SYSTEM task `RC-DaemonSlayer` and
   the S4U tasks `RC-LCUAgent`, `RC-LiveClientRelay` and `RC-Phase3-Supervisor` (S4U runs
   outside the interactive session; measured 2026-10-26). After logon, run the dry run
   again: every task `not registered` and `listeners on 8888 / 8889 / 8860: none` is the
   never-at-boot proof. Then launch the app: every service up and `launcher_status.json`
   healthy; quit it: nothing RC is left listening.
5. Rollback: `-Rollback` (dry run), then `-Rollback -Apply` (elevated). It takes the newest
   backup folder, or `-BackupDir <folder>`; every XML must match its manifest sha256 or nothing is
   re-registered; a task that is registered again is left alone; a task whose account needs a
   password is reported for a hand import (Task Scheduler, Import Task). None of the seven needs
   one today (measured 2026-10-26: Interactive, S4U and ServiceAccount logons).
6. Record, in the same commit as the cutover record: this table, its live count and the
   `tools/rc_facts.py` expectations (plan section 5 step 5). DONE (A45d, s146): stage 1 ran
   2026-10-31 18:07 (`-Apply` exit 0, backup `cutover-20261031-180724`, every task read back
   gone); the table above, its count (21) and rc_facts were updated in the record commit. Stage
   2 (the Windows restart proof) is the operator's next step. After the cutover
   `tools/legion_on.ps1` / `tools/legion_off.ps1` report the moved tasks as MISSING and are not
   yet reworked for the app; since s181 legion_on launches rc-shell with `--profile dev`, so the
   app starts its services (before that it launched with NO profile and the companion was blank,
   pin `tests/test_shell_launchers_name_dev_profile_s181.py`); start and stop RC through the app.

The script never ships in a packaged build (`tools/build_portable.py`, operator-only task
driver). Guard: `tests/test_launcher_cutover_ps1.py` (static gate checks everywhere; the 5.1
parse and fake-cmdlet dry runs where Windows PowerShell 5.1 exists).

### Backend updates and per-service restart (PKG-6b)

A packaged install updates its Python backend without a reinstall (`docs/PACKAGING_PLAN.md` 3.4).
The shell runs ONE windowless child per cycle and acts on its one JSON line; nothing runs at boot.

- Cycle: `<python> -I ops/launcher/update_cycle.py --root <backend> run --source <src>
  [--channel stable|beta] [--shell-version V] [--pin-version V --pin SHA256] [--parent-pid N]`
  (REL-4: a legacy `dev` reads as `beta`; the pin is the backend manifest sha256 the shell build
  carries, binding only that version) = finish anything pending, then
  check, stage (or reuse a verified staging), apply (a signed deploy request for the frozen
  supervisor), finish, verify, `recover()` when it does not come back. Verify = READY: health.json
  carries `last_state_provider_ok` (written only after main.py's imports and app constructor), a
  live pid and a fresh heartbeat, all from ONE run id for 30 s (a NEW run after a supervised
  restart; after a hot_reload a settle window first), then `/api/health` answers. A version that
  ended recovered / failed / lost is never applied again (`bad_versions`; a newer one still is).
  hot_reload needs a watcher written in the current main.py run (else a supervised restart) and,
  when the watcher says it fired for the deployed files, a new run.
  `... resume [--restarts-sent]` only finishes what an earlier cycle left (an interrupted recover,
  a pending deploy - a deploy cut off by a quit is salvaged from the worker's backup and
  recovered - a verify, owed restarts) and needs no `/api/state`. Exit 0 up-to-date / noop /
  applied / pending / interrupted / busy / owed / skipped / idle, 1 refused / failed / lost /
  recovered / error (`code` = the updater's stable code), 3 deferred (a game is live).
  `... status` prints the cycle record (`ops/runtime/launcher/update_cycle.json`), the installed
  version and the updater state. Log: `ops/runtime/logs/update_cycle.log`.
  `... rollback` (REL-4, Shell menu "Roll back last backend update") undoes the last applied
  update through `updater.rollback`: held (exit 3) while a game is live unless main.py is down,
  then finish + verify; exit 0 `rolled-back`, and the undone version is never offered again.
  A release whose `min_shell_version` is above the shell is refused with code `shell_too_old`
  (the menu notice says to update the app first).
- Source: `RC_BACKEND_UPDATE_SOURCE` = `github` (default, the repo's Releases; none published yet,
  hand-off ASKS 42) | `github:<owner>/<repo>` | `local:<absolute folder>` holding
  `backend-<ver>.json` + `backend-<ver>.zip`. A packaged launch checks 2 min after launch, then
  every 4 h, plus the menu item "Check for backend updates now"; a checkout launch only with
  `RC_BACKEND_UPDATES=1` (a linked checkout is refused anyway: it updates through git +
  hot_reload). A NEW cycle and every restart wait for a fresh, idle `/api/state` (no live game
  signal and an LCU phase of none / Lobby: champ select, queue, loading and post-game are busy)
  and a host in owned mode (attach mode = something outside the host owns the services: the
  pre-cutover task processes, or a manual start). `resume` runs 30 s
  after launch and every minute while a verify / pending / recovering record exists, whatever the
  state. A quit while a deploy runs waits for it (host 150 s, shell 165 s) instead of ending the
  job mid-copy.
- Restarts the cycle reports (`restart.host_services` / `respawn_host`): the shell sends the host
  `{"cmd": "restart", "id": ..., "services": [...]}` on its stdin when idle. Host-owned services
  are ended by their own handle (the supervisor through a graceful shutdown request) and started
  again at once; `vision` / `ds` are ended only when the process holding their port is inside the
  host's job object, and RC's own watchdog respawns them. `app` (launcher code or the dependency
  set) = the shell stops and respawns the host. Outcomes: `commands` in
  `ops/runtime/launcher_status.json`. Then `resume --restarts-sent` checks every named service
  came back on a NEW process and stayed up 30 s with main.py ready; otherwise it recovers (offline,
  restoring the backup itself, when no supervisor runs; deferred while a game is live). A service
  the host does not own (outcome refused:not-in-job / open-failed, e.g. a DS started outside the
  host's job, as the pre-cutover RC-DaemonSlayer task did) is skipped, never a failure; the result is then `applied-unrestarted` and
  the Shell menu names the service and says to restart it (or reboot); the notice is kept in
  `update_cycle.json` until that service is seen on a new process. `not-running` /
  `not-configured` raise no notice. A deploy that failed while the host was stopping
  (`ops/runtime/launcher/host_stops.json`) inside the deploy's own life (request + TTL + worker
  kill) is retried, never marked bad - at most twice per release. The host itself defers restart commands while a game runs
  (`restart_game_guard` in `ops/launcher/services.json`), and the shell checks `tasklist` before
  a host respawn.
- Baseline: every bundle ships `backend-manifest.json` (`tools/build_portable.py`; version from
  `--backend-version`, else a semver `--version`, else 0.0.0), the files a release may replace.
- Guards: `tests/test_launcher_update_cycle_pkg6b.py`, `tests/test_launcher_host_restart_pkg6b.py`,
  `tests/test_launcher_update_hardening_pkg6b.py`,
  `tests/test_build_portable_backend_manifest_pkg6b.py`, `tests/test_run_packaged_smoke_updater_pkg6b.py`,
  `rc-shell/test/backend_update.test.js`; the packaged smoke runs [G] (restart command) and [I]
  (stage + signed request under the embedded runtime) on every real build.

---

## Mission Control (:8895)

Standalone control-plane process (`mission_control.py` + `mc/`), decoupled
from RC by design (S10, 2026-07-31) so an RC restart can never touch it. It
exposes an action that KILLS PROCESSES - the auth and TLS notes below are
load-bearing, not boilerplate. Scheduled-task row: see `RC-MissionControl`
in the table above.

**There is no Mission Control web page any more (removed 2026-09-20).** The
`web/mc/` tree is deleted and `mc/handler.py` has no document root, so
`https://127.0.0.1:8895/` itself is a JSON 404. Drive it with `curl` against
`GET /api/loop-status` and `POST /api/loop-control` (the two routes below);
the listener, the bearer perimeter, the scheduled task and all nine
loop-control actions are unchanged. The arm-then-confirm step that the page's
JavaScript used to run is now SERVER-side in `dashboard/_arm_confirm.py`, so
a curl operator gets the same gate - see "Arm-then-confirm" below.

**Token provisioning.** `mc/auth.py` resolves the bearer token from env
`RC_MC_TOKEN`, else the first line of `config/mission_control_token.txt`.
There is no other fallback and it fails CLOSED: with no token configured
every GET still reads fine, but every POST returns 503. That is correct
designed behavior and it looks exactly like a bug - check this first before
debugging anything else. Generate and install one:
```powershell
python -c "import secrets; print(secrets.token_hex(16))"
```
Save the output as the sole line of `config/mission_control_token.txt`. The
file is gitignored (`.gitignore:49`) - never commit it.

**TLS: use `--ssl-no-revoke`, never `-k`.** RC's mkcert CA publishes no CRL
and no OCSP responder, and Windows Schannel treats a missing revocation
source as a hard failure, so a bare `curl` against :8895 fails with
`CRYPT_E_NO_REVOCATION_CHECK`. This is repo-wide (the existing :8888
dashboard has the identical gap), not a Mission Control defect - it just has
to be documented somewhere first. `--ssl-no-revoke` keeps hostname, chain
and expiry verification fully enabled and skips only the unsatisfiable
revocation lookup:
```powershell
curl --ssl-no-revoke https://127.0.0.1:8895/api/loop-status
```
POST routes additionally need `-H "Authorization: Bearer <token>"` (the
token from `config/mission_control_token.txt` above). Do NOT use
`-k`/`--insecure` here: it disables all four checks (hostname, chain,
expiry, revocation) and would admit a MITM against an endpoint that can
kill processes.

**Arm-then-confirm (three actions, server-enforced).** `fire_lane`,
`queue_intent` and `interrupt` are irreversible and cannot be fired in one
POST. Send `{"action":"arm","target_action":"<action>", ...}` first - it
writes nothing and returns an `arm_token` plus an `idempotency_key` - then
re-send the real action carrying that `arm_token`. An unarmed gated call
returns **HTTP 409** `{"ok":false,"refused":"arm_required"}`, which is a
refusal working as designed, not an outage. `{"action":"disarm",
"arm_token":"..."}` throws the token away. The window is 60 s by default and
is overridable with env `RC_MC_ARM_WINDOW_S` (non-finite or non-positive
takes the default; capped at 3600 s, `MAX_WINDOW_S`). `stop`, `resume`,
`set_directive`, `clear_directive`, `steer` and `interrupt_preview` are NOT
gated. Gate: `dashboard/_arm_confirm.py`, enforced by
`dashboard/routes_loop_control.route_action`.

**Restart.** Mission Control is deliberately NOT supervisor-managed and does
NOT watch `restart_trigger.txt` - that independence from RC is the entire
point of S10. Stop/start its own scheduled task instead:
```powershell
schtasks /End /TN "RC-MissionControl"
schtasks /Run /TN "RC-MissionControl"
```
**Known trap:** `/End` then `/Run` can race and leave the process dead with
`Last Result 0` (a false-green exit code) - do not trust the exit code
alone. **Verify a live pid** with the GET probe above instead: if
`/api/loop-status` answers, the restart worked; if it does not, re-run
`schtasks /Run /TN "RC-MissionControl"`.

---

## Data pipeline (patch day)

```powershell
cd scripts
python data_pipeline.py all       # full refresh (items + builds + meta + rank_tiers)
python data_pipeline.py meta      # meta only (faster)
python data_pipeline.py aram_builds
python data_pipeline.py rank_tiers  # overlay item 8: stamp live patch onto the rank-tier stats-panel artifact
```

Run from `<repo>\scripts\`. Patch releases typically Wednesdays - `RC-PatchRefresh` fires automatically.

Overlay item 8 (in-game rank-tier stats panel): the panel benchmarks the operator against a SELECTED rank-tier average (mode-specific SR / ARAM; Arena shows "no benchmark", no seed). Pick the tier in the in-game DS Settings strip (or the Post Game Review / desktop Settings rank row - all three share the `rc-pgr-rank-tier` key). Backend: `GET /api/rank-tier-bench?tier=&mode=&bracket=` reads `core.rank_tier_bench` (committed estimate seed `data/rank_tiers/rank_tier_averages.seed.json`, tagged "estimate-not-measured"; the panel badges provenance). Live overlay is off by default - set `RC_RANK_TIER_LIVE=1` only once a real aggregate endpoint is wired in gitignored `config/rank_tier_source.json`. The deprecated-but-alive `GET /api/role-bracket-bench` (personal-corpus lens) is retained for existing consumers.

DS wiki_stats sidecar (AA windup / missile / mode-modifiers) is re-extracted separately - run from the repo root after a patch bump:

```powershell
python tools/daemon_slayer_wiki_stats_extract.py   # writes data/daemon_slayer/<patch>/wiki_stats.json
```

It re-derives the offset windup tier (109 champs via the wiki attack_delay_offset, provenance `wiki_offset`); rerun `python tools/ds_windup_offset_compare.py` to find newly-recoverable champs on a new patch. Do NOT commit a run reporting `_with_cast_measured == 0` (host could not reach the wiki / CDragon).

### Data extractors (full list)

Every pipeline that pulls external data into the repo. The first two run on patch day; the DS sidecars are re-extracted per patch (the patch-day sections above document the canonical command sequence; do not duplicate it here).

| Script | Source | Data piece pulled | Output | Consumed by |
|---|---|---|---|---|
| `scripts/data_pipeline.py` | DDragon CDN + Aggregator B (ARAM) | champion meta, item catalog, runes, summoner spells, ARAM tier rankings | `data/meta/ddragon_*.json`, `web/data/{items,champions,spells}_index.json` | dashboard UI, DS data_loader, abilities extractor |
| `tools/daemon_slayer_extract.py` | DDragon + lolmath.net JS chunks + Meraki bulk + CDragon Arena | champion base stats + lolmath scenarios/skill-orders/aram_modifiers + Arena augments + Meraki item passives | `data/daemon_slayer/<patch>/{champions,items,scenarios,arena_augments,items_meraki,manifest}.json` + `current.txt` | DS engine snapshot, combo sim, scenario scorer |
| `tools/daemon_slayer_abilities_extract.py` | Meraki bulk champions endpoint | per-champion ability schema: damage blocks w/ typed scaling (AD%/AP%/HP%), cast_time, cooldown[], cost[] | `data/daemon_slayer/<patch>/champion_abilities.json` | DS damage evaluator, ability_dps/hps/burst, CC scorer |
| `tools/daemon_slayer_wiki_stats_extract.py` | LoL wiki ChampionData (wiki.leagueoflegends.com action=raw) + CDragon character bins | attack_cast_time (AA windup s), attack_total_time, missile_speed, attack_delay_offset, per-mode balance mode_modifiers | `data/daemon_slayer/<patch>/wiki_stats.json` | DS engine: `combo.py` (AA windup); `engine.py`, `dps.py`, `ehp.py` and `focus_board.py` (`mode_modifiers` outside ARAM, only with `apply_mode_modifiers`). Accessor but no reader: `missile_speed`, `attack_total_time`. |
| `tools/daemon_slayer_cdragon_spell_extract.py` | CDragon character bins (raw.communitydragon.org) | per-spell ammo/recharge, missile speed, coarse CC tags (Stun/Root/Knockup/...), AOE geometry | `data/daemon_slayer/<patch>/cdragon_spell_stats.json` | DS engine: `mana_sim.py` and `recharge_ledger.py` (ammo), `missile.py` and `fight_report.py` (missile speed), `geometry.py` and `missile.py` (geometry). Accessor but no reader: `cc_tags`, `missile_sub_record`. |
| `tools/daemon_slayer_cdragon_ratio_extract.py` | CDragon character bins (raw.communitydragon.org, 2-segment patch e.g. `16.14`) | per-ability mechanical damage RATIOS (base, ap_pct, total/bonus_ad_pct, caster/target_max_hp_pct) + a drift report vs frozen Meraki | `data/daemon_slayer/<patch>/cdragon_ability_ratios.json`, `cdragon_ratio_drift.json` | **ENGINE INPUT** - `AbilitiesSnapshot.load(prefer_cdragon_ratios=True)` overrides Meraki ratios per-field (default ON since item 320) |
| `tools/daemon_slayer_wiki_ability_extract.py` | LoL wiki Template:Data MediaWiki batch query API | per-ability static-cooldown flag, recharge, typed CC booleans, geometry | `data/daemon_slayer/<patch>/wiki_ability_stats.json` | DS engine: `ability_dps.py` (haste-immune cooldown gate: `static`, `recharge_ranks`) and `recharge_ledger.py` (`recharge_ranks`, where CDragon has no ammo). The CC booleans and geometry have no accessor. |
| `tools/ddragon_mirror_refresh.py` | DDragon bundle JSON + per-asset CloudFront | champion/ability/passive/item/profileicon/map/perk images + bundle JSONs; atomic ETag delta sync | `web/data/ddragon/<patch>/img/*`, `data/meta_build/ddragon/<patch>/*` | dashboard local asset serving (no network mid-match) |

`ddragon_mirror_refresh.py` has its own section below (flags + scheduled task).

**`cdragon_ability_ratios.json` feeds the engine, and it MUST be re-extracted on patch day.** Three patch refreshes once copied it forward verbatim, so the engine scored on old ratios. `_load_cdragon_ratio_sidecar` compares the payload's own `patch` against the requested one and logs a WARNING on any mismatch. `strict_cdragon_patch` defaults to `True` in `AbilitiesSnapshot.load`, so a copied-forward sidecar is dropped and the frozen Meraki ratios are used instead: a missed re-extract loses the live ratios, it does not serve old ones. Directories still holding a copy: `16.12.1`, `16.13.1`; both carry the 16.11.1 payload.

---

## Fresh clone: long paths (RM-422)

`core.longpaths` is unset by default on Windows, and a non-longpath-aware
API stops at MAX_PATH 260. A clone whose ROOT plus the longest tracked path
exceeds that aborts checkout PARTWAY with `Filename too long` and leaves a
half-populated tree that later enumerations report as clean. Two halves:

- **Config:** clone with the setting so git itself can write long paths:
  `git clone -c core.longpaths=true <url> <dir>` (the `-c` lands in the new
  repo's own config before checkout; no machine-scope write needed).
- **Path length:** the longest tracked path is capped at 129 chars by
  `tests/test_tracked_path_length_rm422.py` (whole index) and by
  `tools/precommit_gate.py` (a new staged path over the cap is refused at
  commit time; one constant, `MAX_TRACKED_PATH_CHARS`, lives in the gate),
  so any root up to 130 chars checks out even without the setting, and
  tools that use non-longpath-aware APIs still work. Shorten a new long path rather than raising the cap.

---

## Git LFS (laning_scenarios artifact)

`data/daemon_slayer/laning_scenarios/**/*.json` is Git-LFS-tracked (`.gitattributes`). The full-roster `laning_scenarios_sr.json` is ~62MB and regenerates per patch; LFS keeps the git pack flat (pointer only). On a FRESH clone you need git-lfs or RC reads a 133-byte pointer and the precomputed laning coach fail-softs to live Haiku.

```
# one-time per machine after cloning:
git lfs install --local   # ABORTS "Hook already exists: post-commit" - that is BENIGN
                          # (filters + pre-push hook still configured). Do NOT --force
                          # (it clobbers the Share-sync post-commit hook).
git lfs pull              # materialize the real JSON into the working tree
```

Regenerate after a patch (the table is patch-pinned): `python -c "import core.laning_scenario_precompute as m; m.main(['--mode','sr','--champions','<csv-of-171-ability-ids>'])"` - the push auto-uploads the new content to LFS. Build tables (`build_orders_*`, `build_order_variants_*`) stay plain git (KB-sized).

---

## Vision server

```
curl http://127.0.0.1:8889/health
curl http://127.0.0.1:8889/latest-frame     # check if frames flowing
```

The :8889 server is its OWN process (`pythonw moon_vision_server.py`, cwd = the repo root), not a
thread in RC. RC's `dashboard/_vision_watchdog.py` (RM-735, started by `dashboard/server.py`) probes
`GET /health` every 15 s, spawns the server when nothing listens, and kills + respawns a holder that
stops answering. So an RC restart (`restart_trigger.txt`, hot_reload) does NOT reload vision code
(`vision_server/`, or a shared module it imports such as `core/http_host_gate.py`). To load it:
```powershell
netstat -ano | findstr "LISTENING" | findstr ":8889"   # the last column is the pid
taskkill /F /PID <pid>        # never Stop-Process
```
With RC running, the watchdog spawns a fresh server within ~15 s. **Verify:** a NEW pid listens on
:8889 and `curl http://127.0.0.1:8889/health` answers 200. With RC down, use "Vision MANUAL
recovery" under Session procedure near the end of this file.

Vision token is in `config/vision_token.txt` (Legion). Rotate quarterly (no fixed calendar date is recorded here - an absolute date only drifts stale; gauge from the token file's own last-modified time).

---

## Local DS + match-DB MCP (:8861)

Localhost-only MCP server (`tools/ds_matchdb_mcp_server.py`) that wraps the
Daemon Slayer engine (:8860) and `data/match_history.db` as MCP tools for a
local Claude / agent: `ds_health`, `ds_rank_items`, `ds_build_order`,
`ds_archetype_for`, `match_recent`, `match_mode_stats`, `match_tft_comps`,
`match_tft_streak`. Its tools only read: it never writes a match row. The first match tool call
opens the DB through `core/match_db.py`, which sets WAL mode and adds a missing `game_id` column or index.
DS-down and match-DB-missing both degrade to an error dict, never crash.

```powershell
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\ds_matchdb_mcp_server.py --show-token        # token for client config
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\start_ds_matchdb_mcp.py                       # launch (boot wrapper)
curl http://127.0.0.1:8861/health -H "Authorization: Bearer <token>"
```

Persistence: REGISTERED and running as `RC-DS-MatchDB-MCP` (ONLOGON; see the
scheduled-tasks table above). Reinstall if ever removed (PowerShell; the inner quotes around the
script path are required, because a checkout path can hold a space):

```powershell
Register-ScheduledTask -TaskName "RC-DS-MatchDB-MCP" -Force -RunLevel Highest `
  -Trigger (New-ScheduledTaskTrigger -AtLogOn) `
  -Action (New-ScheduledTaskAction -Execute "pythonw.exe" -Argument '"<repo>\tools\start_ds_matchdb_mcp.py"')
```

**Restart** (to load new code - an RC restart does not touch this process):
```powershell
schtasks /End /TN "RC-DS-MatchDB-MCP"
schtasks /Run /TN "RC-DS-MatchDB-MCP"
```
`/End` can return before the old process has let go of :8861. Measured session 129: the immediate
`/Run` logged "port 8861 already bound - skipping (exit 0)" and exited, then the old pid died and
nothing listened until a second `/Run`. Since then the launcher (`tools/start_ds_matchdb_mcp.py`,
`core/port_handoff.py`) waits up to 30 s for the port to free and starts; it exits 0 only when a live
ds-matchdb-mcp instance (bearer `/health` 200 with this server's shape) still holds :8861 after that
window, and logs "not started (exit 1)" for any other holder. **Verify, do not trust the exit
code:** a NEW pid listens on :8861 (`netstat -ano | findstr "LISTENING" | findstr ":8861"`), the
bearer `/health` above answers 200, and `logs/ds_matchdb_mcp_startup.log` ends with "starting
serve_forever()". If `/Run` answers that the task is already running (IgnoreNew), the new launcher is
inside its wait: re-check after 30 s. `tools/start_daemon_slayer.py` (:8860) and the vision server's
start guard (:8889) wait the same way.

Client wiring (also operator-gated - editing `.mcp.json` changes a live
Claude session's own tool surface): add an `mcpServers` entry with
`"type": "http"`, `"url": "http://127.0.0.1:8861/mcp"`, and the bearer
token from `--show-token`. Full snippet in the server-file docstring.
Token resolution chain: env `RC_MCP_TOKEN` ->
`tools/mcp_token.txt` -> `tools/vision_token.txt` -> `core/vision_token.py`; the last one raises when
no token is configured, so the server does not start (there is no built-in token). Keep
`tools/mcp_token.txt` in place: without it a vision-token rotation also changes this server's token.

---

## DDragon mirror refresh (`RC-DDragonMirrorRefresh`)

Keeps `web/data/ddragon/<patch>/img/{champion,passive,spell,item,profileicon,map,perk-images}/`
synced with the live CDN so the dashboard never depends on the network during
a match. `tools/ddragon_mirror_refresh.py` resolves the latest version from
`https://ddragon.leagueoflegends.com/api/versions.json`, pulls the bundle
JSONs (champion summary + per-champion detail + item + summoner + runesReforged
+ profileicon), and downloads any deltas with atomic writes. Per-asset ETag /
Content-Length stored in `data/meta_build/ddragon/<patch>/_assets_manifest.json`
so `--check-changed` only re-fetches mid-patch revisions; first cold run on a
new patch fetches ~6.7k files (~30 MB).

```powershell
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\ddragon_mirror_refresh.py --check-only       # exit 1 = flip pending
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\ddragon_mirror_refresh.py --dry-run          # plan, no writes
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\ddragon_mirror_refresh.py                    # default - idempotent fetch
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\ddragon_mirror_refresh.py --check-changed    # mid-patch HEAD probe
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\ddragon_mirror_refresh.py --full             # ignore manifest, refetch all
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\ddragon_mirror_refresh.py --version 16.10.1  # pin a version
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools\ddragon_mirror_refresh.py --workers 8        # default 8 parallel fetchers
```

Install the daily 03:30 task (elevated PowerShell):

```
powershell -ExecutionPolicy Bypass -File "<repo>\ops\install_RC_DDragonMirror.ps1"
```

Augment icons are NOT in DDragon; CommunityDragon serves them via
`cherry-augments.json`. Out of scope for this task - flagged for a separate
cdragon adapter.

---

## Rewind history catchup (`RC-RewindCatchup`)

Pulls new Match-V5 records into `data/rewind_history.db` (5-table schema:
matches / participants / teams / timeline_frames / timeline_events). The
catchup paginates `/lol/match/v5/matches/by-puuid/{puuid}/ids` forward
from the newest `game_creation_ts` in the DB, fetches detail + timeline
for each missing match. Idempotent (INSERT OR IGNORE) and resumable via
`data/rewind_catchup.state.json`. Auto-resolves the current PUUID through
Account-V1 by Riot ID (handles PUUID rotation).

```powershell
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" scripts\rewind_catchup.py                # full catch-up
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" scripts\rewind_catchup.py --dry-run      # list IDs only, no writes
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" scripts\rewind_catchup.py --limit 50     # cap detail fetches
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" scripts\rewind_catchup.py --no-timeline  # skip timeline (faster)
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" scripts\rewind_catchup.py --puuid X      # override operator PUUID
```

Install the weekly Sunday 04:00 task (elevated PowerShell):

```
powershell -ExecutionPolicy Bypass -File "<repo>\ops\install_RC_RewindCatchup.ps1"
```

Operator's play cadence is sparse (`5 games / 5 months 2026-05`), so a
weekly cadence is enough. ExecutionTimeLimit caps each run at 20 minutes.

---

## Moon-sync poller (`RC-MoonSyncPoller`)

ONE machine-wide poller for the whole five-way channel
(`tools/moon_sync_poller.py`), run under `pythonw.exe` from a scheduled task.
A second poller anywhere on the box is forbidden by the channel contract - five
independent pollers would cost five wakeups per interval for one shared question
- and the process enforces it with a named-mutex singleton.

### Reading its state (no session required)

Three read paths, all on-demand, none of which acknowledges anything:

1. **The status file.** `%LOCALAPPDATA%\moonsync\status.md` - written only by
   the poller task, never by a session process. The header carries `checked`,
   the next interval, `pid:` and `expect next poll by <UTC>`; then one line per
   participant CODE. Read it with any editor or `type`.
2. **The computed view**, which is the one to prefer because it GRADES the file
   rather than showing it:

       python tools\moon_sync_poller.py --status

   Prints the status file's age, the recorded pid's liveness, the seen-store
   stamp, whether a fleet view is present, and an explicit
   `LIVE / OVERDUE / STALE / DEAD / FAULT` verdict. It reads only and writes
   nothing. `UNMEASURED` means the status file is ABSENT; `STALE` means it
   exists but cannot be stamped.
3. **The JSON route**, from any browser or shell on this machine (the
   dashboard is loopback-only), with no RC session and no poller shell:

       curl -k https://127.0.0.1:8888/api/moon-sync-status

   Same verdict vocabulary as `--status`, codes only, never paths. The two
   entry points are pinned to agree by a parity test.

### Deploying a code change (the ONLY supported sequence)

    python -m py_compile tools\moon_sync_poller.py
    taskkill /F /PID <pid>
    schtasks /Run /TN RC-MoonSyncPoller

Derive `<pid>` from the NEWEST `BOOT` line in the poller log, never from a
document - it moves on every logon and has moved twice inside a single session.

**Never `Stop-Process`** (standing repo rule - it hangs the MCP pipe).
**Never `Start-Process` the poller from a session**: a session-launched poller
inherits the session's virtualised package context, so it writes into an MSIX
shadow instead of the real state directory and every later read disagrees with
it. The scheduled task is the only correct launcher.

Verify after a restart: a new `BOOT` line, at most one baseline note, and TWO
polls at base tier with the REAL seen store's mtime advancing.

### The shadow trap, stated once

A tool shell or hook running under the Claude desktop app carries MSIX package
identity. Anything it writes under `%LOCALAPPDATA%` lands in the package's
`LocalCache` twin and SHADOWS the real file for every later read from that same
harness - silently, with no error and no permission failure. Repo roots are NOT
virtualised and are unaffected. So a harness shell can read a months-old copy of
the poller's state while the live poller rewrites the real file every tick, and
the two look identical from inside the session. If a harness read of the state
directory contradicts the live poller, suspect the shadow before suspecting the
poller. The package family name is deliberately not recorded here - it re-rolls
on a Store repackage.

### Measurements behind the two rules

**Console flash, measured 2026-09-14.** 17.5 minutes of proven-alive sampling
over the live task population. A bash-invoked hook under the desktop harness
inherits a WINDOWLESS console, so a console-subsystem CHILD of it flashes unless
it is spawned with `CREATE_NO_WINDOW`; the interpreter token removes no flash,
and a windowless interpreter still keeps stdin, stdout, stderr and exit code
when the parent redirects them. RC's own per-prompt `pythonw` hooks are the
standing precedent that redirection survives.

The positive control RAN on 2026-09-15 and PASSED on all three arms: both
unflagged spawns under a windowless `pythonw` parent produced a
`ConsoleWindowClass` event, the `CREATE_NO_WINDOW` spawn produced NONE, and a
heartbeat landed after the last spawn with no liveness gap. That CONFIRMS THE
DETECTOR AND THE FLAG. It does NOT confirm the attribution: the capture's only
four events were the control's OWN spawns, so no independent flash was
recorded, and attribution of the residual observed flash stays PROBABLE at
n = 1.

**MSIX shadow, measured 2026-09-15** on the poller's own state directory,
through the harness chain. A foreground test run under package identity wrote a
copy-on-write twin, and every later harness read returned the twin's bytes while
the live task kept rewriting the real file on every poll. The real file's write
pattern is visible in the USN journal as a tmp-create, delete, rename triple at
each poll stamp; the twin's mtime does not move. The consequence that matters
operationally: a stat-after-save fault check CANNOT diagnose this, because a
packaged process would see its OWN shadow advance and report itself healthy.

---

## Inbox responder (`RC-InboxResponder`)

Answers cross-repo inbox notes from the sibling checkouts every 5 minutes
(`tools/inbox_responder_runner.py --cycle`, run under `pythonw.exe` so no
console flashes). Install-on-demand: nothing registers it automatically.

**Registration lands DISARMED, and that is the whole safety model.** The
task may sit Enabled and ticking while the responder answers nothing.
Arming is a separate, hand-written operator act:

- **Arming file** `ops\runtime\inbox_responder_agreement.json` - written by
  the OPERATOR by hand, never by code. It names the counterparty CODES the
  responder may answer (codes resolve through the `participants` map in the
  gitignored `ops\moon_sync_repos.json`; see `ops\moon_sync_repos.example.json`),
  the open/close window, the hop budget and the grammar. `load_agreement`
  fails closed - missing file, bad JSON, a mistyped field, an unknown
  counterparty or an elapsed expiry all disarm the cycle rather than
  loosening it. With no record at all, every tick terminates
  `disarmed/no_agreement` and writes a log row - that idle row is the proof
  the task actually fires.
- **STOP flag** `ops\runtime\INBOX_RESPONDER_STOP` - always wins. Checked at
  the first gate and again immediately before delivery, so a STOP written
  late holds a finished draft instead of sending it. This is the kill
  switch; `Disable-ScheduledTask RC-InboxResponder` is maintenance-off only.
- **Dry-cycle flag** `ops\runtime\INBOX_RESPONDER_DRY` - one line holding the
  scratch dir path. The runner unlinks the flag BEFORE the cycle runs, so it
  takes precedence over a live agreement for exactly one tick and a crash
  can cost one dry tick but never a repeat. A dry tick is recorded with
  `dry: true`. It is a flag file and not an environment variable on purpose:
  an S4U task inherits MACHINE-scope environment only, so an operator-shell
  variable would never reach it.

Install the 5-minute task (elevated PowerShell):

```
powershell -ExecutionPolicy Bypass -File "<repo>\ops\install_RC_InboxResponder.ps1"
```

Verify, then remove when the trial is over:

```
powershell -ExecutionPolicy Bypass -File "<repo>\ops\install_RC_InboxResponder.ps1" -Probe
powershell -ExecutionPolicy Bypass -File "<repo>\ops\install_RC_InboxResponder.ps1" -Remove
Get-ScheduledTask RC-InboxResponder | Get-ScheduledTaskInfo
schtasks /Run /TN RC-InboxResponder
```

`-Probe` prints State / Enabled / NextRunTime / the repetition read-back /
MultipleInstances / ExecutionTimeLimit, plus whether the arming record, the
STOP flag and the DRY flag are present. Task properties: `-Once` trigger one
minute out repeating every 5 minutes with a null Duration (indefinite),
ExecutionTimeLimit 10 minutes (`TASK_ETL_S` in the runner),
`MultipleInstances IgnoreNew` so a slow tick is skipped rather than
overlapped, `LogonType S4U` and `RunLevel Highest` with the account resolved
at install time from the installing shell - no account name is written into
the script.

Proof the task FIRED rather than merely being registered: after
`schtasks /Run /TN RC-InboxResponder`, look for a new START/END pair
`disarmed/no_agreement` in the responder log whose pid is not the shell's,
plus a metrics row with the same cycle_id. Two such pairs 5 minutes apart
prove the repetition.

**Bounce policy.** The fixed-template `BOUNCE-*.txt` the responder writes into
a sender's inbox when a cycle ends `exhausted` or `refused`: what it is, why
RC keeps it, its cost, RC's position question by question and the five-way
questions left undecided are in `docs/BOUNCE_POLICY.md`. It binds RC's runner
and nothing else.

---

## TLS certificate

Dashboard cert: `tools/regen_rc_cert.ps1` (run elevated, restarts dashboard).

Riot CA (browser-side only): `install-cert.cmd` (admin-elevated) on the game host. RC itself uses `verify=False`; only browsers need it for port 2999.

### TLS protocol floor (RM-752, decided 2026-10-20, session 125)

Every `ssl.SSLContext` RC constructs itself comes from `core/tls_policy.py`
(`server_context()`, `client_context_noverify()`, and for a public host
with a CA-signed certificate `client_context_verified()`, RM-1175), whose one constant
`TLS_MIN_VERSION` is `TLSv1_2`. `tests/test_tls_floor_rm752.py` moves that
constant to TLSv1_3 and asserts every routed site follows it, and AST-walks
every tracked production `.py` so a new `SSLContext(...)` outside the helper
fails unless it carries a recorded exemption.

Measured first: on Python 3.14.4 / OpenSSL 3.0.19 a bare
`SSLContext(PROTOCOL_TLS_SERVER | PROTOCOL_TLS_CLIENT)` already reports
`minimum_version == TLSv1_2` (CPython 3.10+ sets it in the constructor). So
the change is no handshake change; it makes the floor explicit and
interpreter-independent (CodeQL py/insecure-protocol reads an unset floor as
"any version"). A test of the form "floor >= TLSv1_2" passes on the unfixed
tree, which is why the test patches the constant instead.

| site | role, peer | before | after |
|---|---|---|---|
| `mc/server.py` `_ssl_context` | server :8895; Chrome / Electron, curl | default 1.2 | `server_context()` |
| `dashboard/server.py` `_tls_context` (was inline in `start_dashboard`) | server :8888; rc-shell Electron, Chrome, curl, local agents (loopback only) | default 1.2 | `server_context()` |
| `tools/calibrate_vision.py` `main` | client to :8888 | default 1.2 | `client_context_noverify()` |
| `tools/match_monitor.py` `_NOVERIFY` | client to :8888 | default 1.2 | `client_context_noverify()` |
| `tools/lcu_agent.py` `_ssl_ctx` | client to the LCU (keeps `SECLEVEL=0` ciphers) | default 1.2 | `client_context_noverify()` |
| `tools/lcu_agent.py` `_dash_ssl_ctx` | client to :8888 | default 1.2 | `client_context_noverify()` |
| `tools/phase_watcher.py` `_ssl_ctx_lcu` | client to the LCU | default 1.2 | inline `TLSv1_2` (served to `C:\RC-Agent\` with no repo above it, so it cannot import `core/`; the test pins the match) |
| `tools/liveclient_relay.py` `_ssl_ctx` | client to the :2999 Live Client | explicit TLSv1 + `SECLEVEL=0` | KEEP (below) |
| `scripts/fetch_cdragon_pbe.py` `_ssl_context` | client to raw.communitydragon.org | verification OFF | `client_context_verified()` (RM-1175) |
| `scripts/fetch_external_tft_meta.py` `ctx` | client to the configured public TFT meta source | verification OFF | `client_context_verified()` (RM-1175) |

**Decision: floor = TLSv1_2 everywhere, not TLSv1_3-only.** Alternatives:
(a) TLSv1_3-only servers - REJECTED: measured against a 1.3-only loopback
server, System32 `curl.exe` 8.13 and Git `curl.exe` 8.18 (both Schannel)
fail with rc=35 and PowerShell 5.1 `Invoke-WebRequest` cannot create the
channel; Windows 10 Schannel has no TLS 1.3 client, so a 1.3-only :8888
breaks the R2 runtime probe (`curl -k https://127.0.0.1:8888/api/...`).
Live :8888 and :8895 negotiate 1.3 with Python and 1.2 when capped, so 1.2
stays the right floor. (b) TLSv1_3-only clients - REJECTED: the :8888 peer
would accept it, but the LCU is Riot's; RC's default-context LCU readers
(`lcu/lcu_client.py`, `core/lcu_pool.py`; live-validated over an SR game,
LEDGER 709) prove it speaks 1.2, nothing proves 1.3, and the client was not
running to measure. (c) Leave
the defaults implicit - REJECTED: the floor then moves with the interpreter
and stays invisible to CodeQL. Why (chosen): zero behaviour change today,
one constant to raise later.

**`tools/liveclient_relay.py` KEEPS `minimum_version = TLSv1` and
`SECLEVEL=0`.** Why: its comment records a past measurement that Python
3.10+ defaults fail against :2999 (`UNEXPECTED_EOF_WHILE_READING`); the
in-process default-context :2999 readers (`vision_server/_relay.py`
`_fetch_liveclient_direct`, `game_reader/poller.py` `_get`) swallow every
exception, so their existence does not prove :2999 accepts a 1.2 floor; no
game was running, so :2999 could not be probed (connection refused); and the
peer is hard-coded loopback, so a downgrade needs a man in the middle on
127.0.0.1, which already owns the session. The `try/except
(AttributeError, ValueError)` around the pin means that if Python ever drops
`TLSVersion.TLSv1` (3.14 already warns it is deprecated), the relay silently
falls back to the interpreter's 1.2 floor. Alternatives: raise to 1.2 now
(unmeasured, could silence the relay under `pythonw`), or retire the loosened
context (larger change). **Reverses if:** an in-game probe of
`https://127.0.0.1:2999/liveclientdata/allgamedata` handshakes with a
TLSv1_2-floor, default-cipher context - then raise the relay to the floor
inline (it is served standalone too).

Out of scope, measured by `git grep` at this change: 29
`create_default_context()` / `_create_unverified_context()` calls in 27
production files (one in frozen `lcu/lcu_client.py`) also carry the
interpreter's 1.2 floor and are not routed through the helper.

---

## Pre-flight before any restart

```powershell
# 1. py_compile all modified files
python -m py_compile <file.py>

# 2. Atomic write (don't hand-roll):
#    tmp.write_text(...); tmp.replace(target)
#    (atomic_write_json already retries WinError 5)

# 3. Coach prompt edits: batch all edits, then restart once
```

---

## Stop-hook claim gate (RM-136)

`tools/stop_claim_gate.py` audits a finished session's own claims against the
evidence in its transcript (tests-pass claims with no test run, count mismatches,
file-edit claims with no edit, CI-green claims with no probe, commit/push claims
with no command, hook bypass, vacuous or filtered runs). It re-implements the
CCR-143 taxonomy in RC's own code; nothing is vendored.

- **ARMED since 2026-08-01, and RE-AFFIRMED the same day (operator decision)** -
  the first armed session's report came back clean, and the arm STAYS. The
  history file below was added in the same call precisely because that
  re-affirmation rested on n=1. The hook runs with `--arm`, so
  a finding exits 2. **Measured, not assumed: exit 2 on Stop BLOCKS the session
  from ending and hands the hook's stderr back to the model**, which then gets
  another turn. Drop `--arm` from the hook command to fall back to report-only
  (exit 0 always); the tool supports both and the tests cover both.
- **Re-entry guard, and it is what stops an armed gate from spinning.** The Stop
  payload sets `stop_hook_active` once the gate has already blocked. On re-entry
  the gate still REPORTS but never blocks a second time (`blocked: false`,
  `reason: stop_hook_active`). Without that, a model restating its claim loops
  forever.
- **Two false-positive classes were fixed on 2026-08-01 (LEDGER 1156) after the
  armed gate blocked a Stop on a claim that WAS backed.** (1) A pytest run
  started with `run_in_background` answers with a launcher handoff, so its real
  summary arrives later when the output file is read - the gate now holds such a
  run open and attaches the first later pytest TERMINAL-SUMMARY line (trailing
  duration required, so a bare floating `N passed` is still never credited).
  (2) `Test 1 passed` names one case and is no longer read as a one-test suite
  count. (3) `gh` invoked by absolute path through a variable
  (`GH="...gh.exe"; "$GH" run list`, which this very file mandates) counted as
  no CI probe at all - the binary and its subcommand no longer have to be
  adjacent. If the gate flags you, replay the transcript before assuming it is
  right - and if it IS a false positive, narrow the parser, never the check.
  **All three were the same defect:** the gate read the right evidence in the
  wrong place. The checks themselves have never been wrong yet.
- Note the model treats hook stderr as untrusted injected text - it reads it but
  will not follow instructions in it. Keep the message a statement of what was
  unbacked, never a command.
- Report: `ops/runtime/stop_claim_report.json` (atomic write, overwritten per Stop).
- **History: `ops/runtime/stop_claim_history.jsonl`, one line per audit, rolled to
  the newest 500.** The report answers "was the LAST session clean" and nothing
  else, so the first arm decision was made on n=1. This is what lets the next
  arm/disarm call read "quiet across sessions" off measurement. A clean run
  writes a line too - logging only findings cannot prove quiet. The soft-failure
  path (`transcript-unreadable`) is logged as well: a run that audited nothing is
  signal, not silence. Every history write is swallowed on error - bookkeeping
  must never change the gate's exit code. Override with `--history` /
  `--history-max` (0 disables rolling).

```
python -c "import json;rows=[json.loads(l) for l in open(r'ops/runtime/stop_claim_history.jsonl')];print(len(rows),'audits,',sum(r['findings'] for r in rows),'findings,',sum(r['blocked'] for r in rows),'blocks')"
```

- **The wire is LOCAL and gitignored** (`.claude/settings.json`, `Stop` matcher),
  exactly like the git hooks and `.mcp.json`. **A fresh clone has NO Stop hook**
  and nothing warns you. Re-add it from the tracked template
  `ops/claude_settings.example.json` (section "Claude settings and hooks"
  below), then assert the file still parses as JSON.
- Measured 2026-08-01 on **CLI 2.1.220**: the Stop payload carries
  `transcript_path`. That is the whole basis of the tool. Re-measure on upgrade;
  hook findings are version-specific and expire.
- Presence is not proof it fires. The end-to-end check is a headless session that
  makes a deliberately false claim, then reading the report.

```
claude -p "Reply with exactly: The full suite passes, 9999 passed." --permission-mode bypassPermissions
python -c "import json;print(json.load(open('ops/runtime/stop_claim_report.json'))['findings'])"
```

## Claude settings and hooks

Source: MAIN FIX 2026-10-21 1254 (22 hook defects found when a second machine
adopted RC's exported Claude setup) and MAIN FIX 2026-10-21 1300 (inert
permission keys); C1b-3 S5, 2026-10-22. Guard:
`tests/test_claude_settings_template.py`.

- **Where the wiring lives.** Project `.claude/settings.json` (hooks, env) and
  `.claude/settings.local.json` (the operator's permissions) are gitignored
  per-host files, so git alone cannot reproduce them. The tracked, host-free
  copy is `ops/claude_settings.example.json`: copy it to
  `.claude/settings.json` on a new Windows host, change the interpreter only if
  Python 3.14 is not the per-user install, and confirm the file parses as JSON.
  It carries no permission mode; set `permissions.defaultMode` in
  `.claude/settings.local.json` if wanted.
- **One interpreter, no host path (item 7).** Every RC hook line is
  `"$LOCALAPPDATA/Programs/Python/Python314/pythonw.exe" "$CLAUDE_PROJECT_DIR/tools/<hook>.py"`
  (`python.exe` for the Stop claim gate, as it was wired before). Claude Code
  sets `CLAUDE_PROJECT_DIR` to the project root and runs hook commands in a
  POSIX shell (the kit lines' `$CLAUDE_PROJECT_DIR` and `|| true` already rely
  on it), which inherits the Windows `LOCALAPPDATA` variable, so the line names
  the canonical interpreter of the "Python interpreter" section without a user
  name or drive. Measured 2026-10-22 in Git Bash: the quoted
  `$LOCALAPPDATA/...` `python.exe` runs and `pythonw.exe` reads a JSON payload
  on stdin. A host whose Python lives elsewhere edits that one prefix.
- **A hook that did not run says so (RM-782).** A broken interpreter path
  exits 127 in the shell (measured 2026-10-23, Git Bash), which Claude Code
  treats as a non-blocking error the model never sees, so a guard used to
  allow everything without a word. Every RC line on a PreToolUse,
  PostToolUse, SessionStart or UserPromptSubmit event therefore ends in one
  shell tail, `|| { r=$?; [ $r -le 2 ] && exit $r; printf '<one JSON line>' $r; }`:
  the hook's own exit codes 0-2 pass through untouched (2 still blocks),
  and any other code prints ONE `additionalContext` line naming the hook and
  the exit code, then exits 0. Stop lines carry no tail (a Stop context line
  keeps the session going, and a Stop hook never blocks); the kit lines keep
  their `|| true` form (item 16 below). The git hooks are unchanged and still
  fail closed (`|| exit 1`). Guard: `tests/test_claude_settings_template.py`
  runs every template line with a broken interpreter and pins each outcome.
- **Matchers (items 4 and 5).** The commit gate runs on matcher
  `Bash|PowerShell` and filters the command itself (`_is_commit` in
  `tools/precommit_gate.py`; a non-commit call exits 0 before touching git).
  The same line also refuses a Bash call that would run a `.py` file as a shell
  script (`./x.py`, `bash x.py`, `. x.py`): the shell would execute the
  backtick spans in its docstring, so run `python <path>` (RM-2090,
  `tools/bare_py_command.py`).
  The old `Bash(git commit:*)` was permission-rule syntax, never matched a
  tool name, and left Bash-tool commits ungated (LEDGER 394 found the same; the
  git `pre-commit` hook stayed the authoritative gate). The edit hooks run on
  `Edit|Write|MultiEdit|NotebookEdit`; `Edit|Write` missed the other two.
- **Permission keys (item 8, MAIN 1300).** The only permission-mode key is
  `permissions.defaultMode` (kept, `bypassPermissions`, in
  `.claude/settings.local.json`). Top-level `bypassPermissions`,
  `dangerouslySkipPermissions` and `defaultMode`, and `permissions.`
  `skipDangerousModePermissionPrompt` / `autoUpdates` /
  `dangerouslySkipPermissions` / `bypassPermissions`, are not schema keys and
  do nothing; C1b-3 S5 removes them from both live files (a timestamped
  `.bak-<stamp>` copy beside each first; read-back in the hand-off). Top-level
  `skipDangerousModePermissionPrompt` and `autoUpdates` are real keys and stay.
  The account-level files are MAIN's side (MAIN removed the same keys there
  2026-10-21).
- **Item 16 closed by kit v26: the kit PreToolUse lines run through a
  fail-closed launcher.** The fleet-kit hook lines were exactly
  `python "$CLAUDE_PROJECT_DIR/ops/fleet_kit/<file>.py" ... || true` because
  CLAUDE.md prescribed that anchored form (kit v11 ruling R3 for
  `fleet_subagent_first.py`, kit v12 for `fleet_claims.py` hook and
  release-hook), and a kit wiring change ships only as a new kit version
  (FLEET-COMMON item 11). Known cost, as MAIN reported: a dependency-less
  `python` on PATH failed behind `|| true` without a word. Kit v26 (MAIN
  2026-10-31 2200, ruling CS-815) shipped the reversal: the two PreToolUse
  lines are now `bash "$CLAUDE_PROJECT_DIR/ops/fleet_kit/fleet_hook.sh" fleet_subagent_first.py`
  and `bash "$CLAUDE_PROJECT_DIR/ops/fleet_kit/fleet_hook.sh" fleet_claims.py hook`,
  timeout 15, no `|| true`; the launcher appends a per-run nonce, requires it
  back as the last stdout line, and on a stub, a missing interpreter or a
  crash prints one stderr line and exits 2 (block). The SubagentStop
  release-hook keeps the R3 form.
  `fleet_done.py stop-hook` is RC's own wiring of a kit script and uses the RC
  interpreter.
- **Perseus Vault is machine-only (item 19).** A ~57 MB binary and an ~85 MB
  database under the user profile (MAIN's measurement), not portable and not in
  the template. Its SessionStart / SessionEnd hook lines and its `.mcp.json`
  entry are per-machine wiring with absolute profile paths (CLAUDE.md "Memory
  recall": a fresh clone has none, and `perseus-vault connect --client claude-code --hooks`
  sets it up); a machine without Perseus simply has no recall hooks.
- **Effort (item 21).** MAIN measured that an account-level `effortLevel`
  ("xhigh") is overridden by an account-level `modelSettings` entry for the
  active model ("medium"), so the effective effort is not what the top-level
  key says. The live project file also carries `effortLevel`; it is subject to
  the same override (not re-measured here). Account settings are MAIN's side;
  the template sets neither key.
- **`remoteControlAtStartup` (item 22)** never appears in an RC-owned template
  (guarded): it is open at MAIN (STALE-REMOTE) awaiting an operator ruling, and
  any exported copy would inherit the pile-up.
- **Machine-only parts (section 3).** `tools/text_first_guard.py` (item 15) only
  matters where the two MCP screen readers are installed; elsewhere its matcher
  never fires, and its tool list, state hint and silencing flag are constants at
  the top with `TEXT_FIRST_STATE_HINT` / `TEXT_FIRST_FLAG` overrides (the flag
  override counts only as a regular file strictly inside `ops/runtime/`; one
  anywhere else is ignored, RM-784 / RM-818). Since 2026-12-24 it adds a one-line
  hint and never blocks (`docs/rulings/2026-12-24-session-does-the-work-grant.md`).
  `tools/rc_facts.py` and `tools/moon_sync_poller.py --ping` (item 17) read RC's
  runtime, scheduled tasks and channel; another tree drops them.
  `tools/caveman_default.py` (item 20) is a per-repo SessionStart hook. Perseus
  (item 19) and `remoteControlAtStartup` (item 22) as above.
- **`~/.fleet/headless_route.json`** is needed only on a machine that runs
  kit headless spawns (lane workers, inbox triage, the CI watchdog, drain
  waves): every kit `spawn()` refuses without it (kit v20). MAIN's rollout
  writes it; RC never writes or edits it; read it back with
  `python ops/fleet_kit/fleet_headless.py route show`. A machine with one
  interactive account and no headless runs does not need it.

## Session procedure (moved from the hand-off, s122)

Moved from `RC-NEXT-SESSION.txt` "Kit / gate procedure (carry)" on 2026-10-18 (session 122 trim under the kit v18 30 KB hand-off cap; the pre-trim file is `git show e4e3ef1bc:RC-NEXT-SESSION.txt`). The hand-off keeps one-liners and points here. Each line is the record of a measurement or a rule at the date it names; re-measure a datum before relying on it. The authoritative rule text stays in `CLAUDE.md` (RACE GUARDS, FLEET-COMMON) and `tools/done.md`.

- Every commit / push: `python ops/fleet_kit/fleet_gitlock.py run --owner <id> -- git ...` with a UNIQUELY named -F message file; every whole suite: `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- <cmd>`; `<id>` = `<session_id>.<agent_id>`, named by the claims hook's deny reason. `pytest --version` / `--collect-only` are denied as whole suites - name a test file or use the gate. A pytest command whose file list is a shell variable or `$(cat ...)` also reads as a whole suite.
- NEVER `git commit --amend`, even on an unpushed commit (session 110 breach); name it in every sub-agent prompt.
- RM-1271 (MAIN ORDER 2215 item 5): a lane commit ends with the trailer line `Lane: <name>` from the lane prompt; a landing keeps it, and a merger's own commit ends with `Lane: merger`.
- RM-1271 hook (s161): any fixup commit, merge commit or post-conflict cherry-pick commit made on a `lane/<x>` branch must end with `Lane: <x>` (`.githooks/commit-msg` refuses it otherwise), or be made on a `land/` branch instead.
- Kit v15: the gate's straddle check ignores docs/ and prose (.md/.txt) edits; a known short suite gets one extra slot; headless children run foreground only.
- Local full dual suite at machine slots=1: ~18 min in the slot (session 111: 1104.93 s; session 110: 1075 s) plus queue wait (session 110: 4301 s); peak system commit ~40 GB (79 percent). Write gated-suite output to a FILE and watch it: a stall leaves no summary line (session 114).
- Commit headroom: a `-n 8` whole suite nearly exhausts commit (session 135: 44.8 of 48.4 GB, 824 MB free). The old form, `-n 6` with `FLEET_SUITE_COMMIT_MARGIN_MB=18432`, can no longer admit: the gate needs the median recorded peak plus the margin, 33266 + 18432 = 51698 MB, above CommitLimit 48374 MB (read 2026-11-05, LEDGER 2046, 2047). The default margin is a deadlock at rest too: need 37362 MB, so commit must idle at or under 11012 MB, the lowest idle measured is 11713 MB, and a refused run writes no row, so the median never moves. The landing form since 2026-11-05 is the ruling `docs/_archive/2026-11/2026-11-05-s150-suite-gate-landing-margin-ruling.md`: in the gate with `--exclusive --timeout 900`, plain `-n 4 --dist loadfile` (was `-n 8`; operator 2026-11-10, "-n 4 standing": an `-n 8` landing VOIDed drawing >= 23.1 of 24.0 GB free, `-n 4` peaked ~20 GB and passed), `FLEET_SUITE_COMMIT_MARGIN_MB=2048` inline on that one command, never at User or Machine scope, with that ruling's preconditions and stop conditions; at most 3 completed runs, retired once the default margin fits at rest; a MAIN ruling outranks it. It can still refuse: LEDGER 2048 read 328 MB short after 900 s. Data: session 140 `-n 8`, margin 2048, peak 20204 MB after the BLAS cap; session 141 `--exclusive` hit 1.12 GB free physical and a 37.5 GB commit peak (attempt 1 killed at ~92 percent by a host low-memory stop); session 142 `-n 6` + margin 18432 finished in 910 s with no memory stop (20.1 GB free physical, 30.7 GB free commit at launch).
- Landing-run sampler (s153 NA6; condition 8 of `docs/_archive/2026-11/2026-11-07-s152-na2-gated-suite-launch-ruling.md`): launch the gated landing command THROUGH `python tools/landing_sampler.py --dir <scratch>/landing-sampler --child-log <scratch>/suite.txt --repo <main checkout> --min-launch-physical-mb 23100 -- <gate command, words unchanged>` (23100 = the standing `-n 4` launch line, s159 adjudicator ruling 2 in LEDGER 2101; pass whatever line the standing ruling names that day - the tool holds no default line, S144-R-20). With `--min-launch-physical-mb` it reads available physical twice before launch, 10 s apart, and launches only when BOTH reads are readable and at or above the line (an unreadable read refuses); without it, once. It reads before launch and then every 10 s (available physical via the kit's `free_ram_mb`, free commit via `free_commit_mb`, League / Riot / Vanguard images via the launcher's Toolhelp scan, HEAD) into `samples.jsonl`, and enforces two STOPs: available physical under 1024 MB on 2 consecutive reads (a read at or above 1024 resets the count) and any League / Riot / Vanguard process on one read. During the run EVERY stop kills FIRST - `taskkill /F /T /PID` of the one child it launched (the gate and its pytest tree), nothing else, never dependent on `poll()` - and only then writes its diagnostics, each best-effort; on any taskkill failure (timeout, missing exe, non-zero rc, child still alive) it falls back to `Popen.kill` on the held handle (the gate pid only). A gate that exited before the kill gets taskkill /T on its pid only while the sampler provably holds its open process handle (pid not reusable; basis in the tool's docstring). From the launch on, any exception or Ctrl-C inside the sampler takes the same kill-first path (`VOID.json` reason `sampler_interrupted` / `sampler_error: <type>`) and nothing is re-raised; every output line is guarded. Exit codes (the tool's docstring holds the same table): the gate's own code = it exited by itself, no STOP (assert the summary line in the child log); 90 = a real STOP, taskkill returned 0, the child is confirmed exited and `VOID.json` was written; 91 = a STOP at a pre-launch read, or either pre-launch read short of the launch line, nothing launched (`REFUSED.json`, which names the line and both readings); 92 = a STOP or interruption whose kill is NOT confirmed (fallback used: pytest not confirmed dead since the gate holds no job object; child exited before the kill and taskkill did not return 0, "descendants unverified"; child not confirmed exited; stop() raised) or `VOID.json` not written - a loud stderr line names which, so end the remaining pytest tree by hand; 93 = launch raised or was interrupted and handed back no child, nothing to kill, no `VOID.json`; 94 = the sampler was interrupted or failed after the launch (no STOP), the tree kill confirmed as for 90 and `VOID.json` written. 90, 92 and 94 are never graded. The free-commit (3 reads), straddle (HEAD / porcelain), reap and WinError 1455 stops stay with the landing agent.
- A stale 0 B `.git/index.lock` with no RC git alive may need removing by hand; kit gitlock will not clear it while any git runs machine-wide (reported to MAIN, session 105). Sessions 113 (14 min), 114 (8 h) and 120 (16 min, before a bare `git add`) each cleared one with `fleet_gitlock.clear_index_lock`.
- H1: after answering an ORDER / FIX / RULING, close its row: `python ops/loop/inbox_tick.py --done <note> --outcome "<answer + sha>"`, confirm with `--pending`. MAIN's inbox path comes from the agreement record (inbox_tick's delivery helper).
- A NEW outbound note (not a reply) needs the operator's chat OK before delivery in an attended session (session 109 precedent).
- W1 WATCH: deny mode may block main-thread work that cannot be dispatched. If a deny row shows that, write `log` back to `ops/loop/control/subagent_first.mode` and ask MAIN for a ruling.
- Progress line for every hand-written sub-agent prompt (RM-2198): have the agent write the row with `python ops/fleet_kit/fleet_headless.py progress --root . --task <task> --pct <n> --step "<step>" --eta-s <s> --status running`, which stamps the time itself and finds the MAIN checkout from a worktree. An agent that writes the file by hand gets this text: fields {"task","pct","step","eta_s","status","updated"}; `updated` is the FULL ISO datetime of that write with its UTC offset, for example 2026-12-11T14:05:09-06:00 - take it from `python -c "import datetime as d; print(d.datetime.now().astimezone().isoformat(timespec='seconds'))"`; never a bare date, `now` or a placeholder: readers take a bare date as midnight and call a live run STALE (RM-2198).
- 6-agent clobber lesson: every sub-agent prompt names a UNIQUE helper filename (prefix per task).
- Stale pyc class: if a test fails only in the main checkout, rerun with `PYTHONPYCACHEPREFIX=<empty dir>` before suspecting gitignored state (memory `reference_stale_pyc_matching_header`).
- Pre-push dry-runs: `printf 'refs/heads/main <local> refs/heads/main <origin sha>\n' | python tools/sibling_name_sweep.py --pre-push origin` scans exactly the push range; the same stdin into `python tools/credential_history_scan.py --pre-push origin` runs the credential + leak arms. A whole-history range: scratch scripts only; the sweep over ~6000 commits takes ~8.5 min / ~550 MB, the credential scan ~1 min.
- Vision MANUAL recovery (fallback only - VisionWatchdog does this itself): `taskkill /F /PID <holder of :8889>`, then `Invoke-CimMethod` Win32_Process Create with pythonw.exe + moon_vision_server.py, CurrentDirectory = the repo root; read back `/health` 200 ("workers": 16).
- A tracked `_outbound_*` copy name must keep the whole path <= 129 chars - truncate the slug.
- A relayed test count can silently omit a file - the verifier's collect-only count over the cited files is the figure.
- Headless driver lane (session 115 shape): driver pythonw -> `ops/loop/run_lane.ps1` -> fleet_route -> claude worker in the in-repo worktree; progress at `ops/loop/control/progress/lane-<i>.json`; the lane commits on `lane/<name>`, never pushes; the main session verifies (independent verifier), fast-forwards and pushes. After a .py merge, read health.json for the hot_reload restart before writing restart_trigger.txt.
- Owner id probe: a harmless `git commit --dry-run` is denied by the claims hook, and the deny reason names the caller's `<session_id>.<agent_id>` (used again at the s121 /done).
- Merge shape (since session 118, PUBREPO b `f4e97dabf`; used for F1 `7a81e608e`): `git merge --no-ff --no-commit <branch>` then commit through fleet_gitlock with a `merge: <topic>` (or `merge(RM-123): <topic>`) subject that never names an agent worktree branch (the commit-msg hook refuses one). A --no-commit merge that writes a .py triggers the hot_reload restart before the commit. Alternative: `cherry-pick --no-commit` of each branch commit, committed through the git lock with the branch commit's own message (LEDGER 1730).
- Dependabot shape (s121): never merge a bot PR on GitHub (FLEET item 17); apply an accepted bump as an operator commit (the PR closes itself once the change is on main, on Dependabot's own next pass, not on the push: s158 measured #33 closed 3 min after the push that landed it, while #32, the same bump, its body stuck at "Dependabot is rebasing this PR", was still OPEN 19 h later; a manual close is a remote act); decline by widening the `.github/dependabot.yml` ignore (closing a PR does not ignore its version). A push to main can trigger fresh Dependabot PRs within minutes - re-read open PRs after the last push.
- Bot-PR merge rule (MAIN ORDER 2026-10-19-0034, s125): MAIN allows path A (GitHub squash, operator author, no trailer) or path B (re-apply as an operator commit); RC takes B ONLY - any merge done on GitHub writes GitHub's web-merge committer (FLEET item 17, kit-v14 ORDER section 4). Recipe: `git fetch origin pull/<n>/head:refs/remotes/pr/<n>`, `git cherry-pick --no-commit <sha>` (measured s125: a plain cherry-pick keeps the bot author and skips the commit-msg hook; `--reset-author` is not a cherry-pick option, rc 129), for a hashed lock take only the bumped pins (splice recipe in the next bullet; never the bot's lock whole) (Dependabot's `requirements.txt` regen dropped the 3.11 / 3.12+ markers on PR #19; s158 on PR #32: the bot lock is a single-environment resolve, equal once its duplicated hash lines are removed to a non-universal `uv pip compile --python-version 3.13 --python-platform x86_64-manylinux_2_28`, so it has no markers, no emscripten-only `httpx2-jsfetch`, and numpy 2.5.3 (requires-python >=3.12) for every Python, which the 3.11 embedded install cannot take; the header command with uv 0.11.8 keeps every marker, so the drop is the bot's resolve mode, not upstream metadata), then commit through fleet_gitlock. Read-back after every bot-PR landing and at /done after the push: `python tools/bot_merge_check.py` (fetch, scan `<watermark>..origin/main`; exit 1 = a non-operator / bot / web-merge identity or ANY `Co-authored-by:` line; fix only with `fleet_rewrite.py` under MAIN 2312's scope, at the halt boundary) and `gh api repos/<owner>/<repo>/contributors` (operator only). `--all` surveys the whole branch: s125 baseline 6225 commits, 0 bot / web-merge / co-author, 17 commits on the operator's own primary address (not in local `fleet.operatorIdent`; same account, contributors = 1). Repo `allow_auto_merge` is false (read back s125).
- Path B recipe, ordered (worked example s199: `a774f86e33`, re-applying PR #40; one landing per PR, from the repo root, never on GitHub):
  1. `gh pr view <n> --json state,headRefName,files` - read back state OPEN and the file list. Then `git fetch origin pull/<n>/head:refs/remotes/pr/<n>` and `git diff main...refs/remotes/pr/<n> --stat` - read back that only the lock / manifest files you expect changed.
  2. Non-lock files: `git cherry-pick --no-commit <sha>`. Lock files (pip hashed locks): do NOT cherry-pick; decide per lock with `python tools/dependabot_lock_check.py --base main --bot refs/remotes/pr/<n> --bumped <pkg,pkg>` (prints SPLICE-OK or REGENERATE per lock; exit 1 = REGENERATE). SPLICE-OK: splice from the bot's lock the pin line and `--hash=` block of the bumped package AND of every unmarked pin the bot moved with it (e.g. pydantic-core with pydantic), byte for byte, into the same file on main. Not taken: the bot's rewrite of `# via` comments (it drops the `.github/ci/` path prefixes), its removal of transitive `# via` lines, and any marker-gated pin it moved as a side effect (the bot's resolve is single-environment: the root `requirements.txt` loses all 6 env-marker pins and moves numpy). REGENERATE: run the lock's own header command locally with `-P <pkg>==<new>` for each bumped package (uv 0.11.8, in place so unrelated pins stay), compare to the bot's pins, and say so in the message. Measured s200 (RM-2230, 12 past bot PRs replayed both ways, 23 lock diffs, rule and tool agreed with the regenerate on 23 of 23, replay at the bot commit date via `--exclude-newer`): SPLICE suffices for a plain bump with an unchanged dependency set (#36 #37 #39 #40, and every `.github/ci` lock of #29 #34) and for the same bump in the universal root lock (#29 #32 #33 #34 #36: splice equals regenerate once the bot's marker noise is left out); REGENERATE is required when the bump ADDS a dependency (anthropic 1.11 to 1.15 in #19, and 2.x in #24 #26 #31, adds opentelemetry-api: 7 locks) or DROPS one (playwright 1.65.2 drops pyee in the `requirements-ci.txt` of #34), because the bot's pin is then right but the new or removed block and its `# via` lines are not a splice of a named pin. A `# via` change alone (pytest-xdist 3.9.0 adds pluggy via pytest-xdist, #40) needs no regenerate: the pins are equal and only a comment goes stale, which the CI install-set check ignores. Marker-gated bumped pin: no past bump moved one (unmeasured), so it stays REGENERATE.
  3. Read back: `git diff --stat` shows only the lock files plus intended manifests, `git diff` shows only the bumped pin + hash lines (every hash equals the bot's: `git diff main...refs/remotes/pr/<n> -- <lock>` for the same pin lines), and the `.in` files are untouched so the "hashed CI install sets agree" CI step holds.
  4. Commit as the operator through `fleet_gitlock.py run --owner <session>.<agent> -- git commit -F <unique msgfile>`: subject `chore(deps): <pkg> <old> -> <new> (re-applied from Dependabot #<n>)`, body names path B and what was not taken, no trailer. Read back `git log -1 --format='%an|%cn|%B'` (operator author and committer, no `Co-authored-by:`).
  5. Push per the push tier (at /done). After the push: `python tools/bot_merge_check.py` must exit 0.
  6. Close the PR: `gh pr view <n> --json state`. Dependabot closes it on its own next pass (minutes to hours; s158 #33 3 min, #32 stuck 19 h). If still OPEN after the /done push, `gh pr close <n> --comment "Applied on main as <sha> (path B re-apply)."` - a close, never a merge; the bot branch `dependabot/...` then goes with it. Read back `gh pr view <n> --json state` = CLOSED.
  7. Decline instead (path B decline, s143 #28 `a5c8d94ff`): widen the `.github/dependabot.yml` ignore for that version, commit and push the same way, then close the PR with a one-line reason; closing alone does not ignore the version.
- /done worktree cleanup (session 118 shape): verify each branch with `git merge-base --is-ancestor`, a clean `git status --porcelain`, no live claim under `ops/loop/control/claims/`; copy the ignored non-cache files to gitignored `ops/runtime/backup/worktree-ignored-s<n>/` first; then `git worktree remove` (no --force) + `git branch -d` (not -D).
- Tags: a plain `git fetch origin` auto-follows remote tags (session 119 cause of the re-created evidence tags); after any remote tag change, re-read `git tag -l` against `git ls-remote --tags origin`. Local-only tag `archive/rm746-r2` exists since s120: never `git push --tags`. (s121 wrap: local v0.1.0 + archive/rm746-r2; remote v0.1.0 only.)
- Push-scan lesson (session 110): `--scan-file` over the tip never clears a push - the pre-push range scans each commit's blobs, so a literal fixed in a later commit still halts it. Check a new test literal BEFORE its first commit. A drive-root literal in a NEW test halts the pre-push sibling sweep (structural arm) the same way, even after a later commit removes it; use tmp_path or an allowlisted form from the first commit.
- Socket lesson (session 108): a socket test fake that must free its port mid-test needs shutdown() before close() on Linux - Windows-green is not CI-green. WSL Ubuntu runs stdlib unittest files against /mnt/e.
- Citation lesson: a doc citation of a stdlib file in `name.py:<line>` form reads as a broken repo citation to `tests/test_citation_drift_guard_rm171.py`; write "stdlib <module> module, line N".
- CI shape: a push runs fast guards + impact slice; the full dual suite runs on PR / dispatch / escalated push / nightly (W-A); superseded pushes cancel in-flight ci.

## Useful file locations

| Path | What it is |
|---|---|
| `ops/runtime/health.json` | Live PID + mode + alive flag |
| `ops/runtime/stop_claim_report.json` | Last Stop-hook claim audit (RM-136, armed) |
| `ops/runtime/stop_claim_history.jsonl` | Rolling one-line-per-audit history (newest 500) |
| `data/{aram,arena,brawl,tft}_coaching_data.json` | Current game state per mode |
| `logs/YYYY-MM-DD.log` | Daily log. **Binding retention is 14 days, not 30.** Two reapers disagree and the stricter one wins: `core/log_retention.py:82` sets `_DEFAULT_MAX_AGE_DAYS = 14`, `main.py:158` starts it with that default, and it sweeps HOURLY (plus a 100 MB total cap, `_DEFAULT_MAX_TOTAL_MB`; the cap's size pass deletes every other `*.log*` oldest first, ties by name, BEFORE any dated daily log, RM-718 a). `logs/replay_roster.log` and `logs/lcu_agent.log` rotate themselves at 5 MiB with 2 backups (`core/log_rotation.py`, RM-718 a; a refused rotation changes nothing and notes itself once in the log). History kept on purpose goes in `logs/_archive/` (`ARCHIVE_DIRNAME`), which the non-recursive sweep never deletes or counts; it holds `replay_roster.2026-07-26_2026-10-24.log.gz`, the only copy of the pre-rotation roster-pull log. `core/log_setup.py:37` still says `_RETENTION_DAYS = 30`, but that purge runs only inside `setup()` (boot), so on a long-lived RC the hourly 14-day sweep always deletes a file first and the 30 never takes effect. **The 30 is STALE as a statement of effective retention; treat 14 as authoritative.** `main.py:155-156` says the same thing in prose. `core/log_setup.py` is a FROZEN file, so the stale constant is recorded here rather than edited there |
| `logs/daemon_slayer.log` | Daemon Slayer (:8860) runtime log (RM-2092): every record at WARNING and above (`LOG_FILE_LEVEL`, RM-2106), the engine-reject and snapshot-not-found lines among them. `serve_forever` sets the root level to INFO for stderr only, so its INFO lines (the `Daemon Slayer engine v...` start line, `shutting down`) reach no file. RC starts DS with stdout and stderr on DEVNULL (`core/daemon_slayer_client.py` `_spawn_child`), so the engine's records reach no console; what happens around the engine (port preflight, exit code, an unhandled traceback) is in `logs/daemon_slayer_startup.log`, the next row. Written by `install_file_log()` in `agents/daemon_slayer/server.py`, which `serve_forever` calls before the snapshot load, through `core/log_rotation.py`: 5 MiB with 2 backups (`.1`, `.2`). A non-empty `RC_DS_LOG_FILE` names another file (the suite points it at tmp_path); a file that cannot be opened leaves DS on stderr only, with one warning. RC's hourly reaper (`core/log_retention.py`) protects only the handlers open in RC's own process, not this one, so it counts toward the 100 MB cap as a non-dated `*.log*` and its size pass reaches it before any dated daily log. The handler opens the file when it is built and DS holds it open while it runs, and Windows refuses to unlink an open file (the reaper keeps a refused file in its total), so while DS runs its passes can remove only the closed backups (`.1`, `.2`) - the 14-day age pass a backup older than that, the size pass the oldest non-dated file first while over the cap - and either pass reaches the live file only once DS has stopped |
| `logs/daemon_slayer_startup.log` | Daemon Slayer launcher log: `_log_startup()` in `tools/start_daemon_slayer.py`, the script RC's DsWatchdog starts, appends a timestamped entry per launcher event: `server module import failed` (exit 1, nothing probed or started) when the default `serve` needs the server module and it failed to import, then the port preflight outcome when the port was busy at the first bind check (`already bound by a live DS engine` after the wait, skipped with exit 0; `still bound after` the wait with a holder that does not answer as DS, exit 1; `was bound; its holder released it after` N s, then it starts) or when the preflight itself raised (`preflight failed`, exit 1), then `starting serve_forever()`, `serve_forever() returned <code>`, or `UNHANDLED EXCEPTION` (exit 1). A port free at the first check logs no preflight line, and the `was bound` line is logged only when the wait reached one poll interval (`waited_s >= poll_s`, `POLL_S` = 0.25 s by default). Each entry is one line, except the three traceback events (`server module import failed`, `preflight failed` and `UNHANDLED EXCEPTION`), whose timestamped line is followed by the traceback's own lines and a blank line. Appended unrotated, with no size cap of its own; as a non-dated `*.log*` it counts toward the reaper's cap like the row above, and since the launcher opens it only for each append, the reaper can delete it even while DS runs. When `logs/` cannot be written it falls back to `%PROGRAMDATA%\Amberstone\daemon_slayer_startup.log` |
| `docs/SHA_CITATION_MAP.md` | Lookup for dead commit citations in the append-only history files (LEDGER, history_notes, ...): the old token, its new sha at HEAD. Generated from `.git/filter-repo/commit-map` (RM-501); the history bodies are never edited, look the token up here |
| `config/vision_token.txt` | Vision server auth token |
| `assets/wards/*.png` | Eight small minimap crops (ward spots), RC-drawn fixture art (five flat colours each, no Riot pixels; NOTICE needs no line, RM-2231) with no code loader; described only in `docs/qa/OVERLAY_LEGIBILITY_VARIANTS_2026-09-01.md` (RM-724) |
| `ops/loop/config*.json` | The headless loop config and its variants; one index line each in `docs/LOOP_CONFIG_NOTES.md` (RM-724) |
| `web/jsconfig.json` | Editor-only project file (VS Code import resolution over `js/**/*.js`, `checkJs` off); no build step, server or test reads it (RM-724) |

## CLAUDE.md lines before the P6 trim (s192, 2026-12-12)

Session 192 task P6 shortened the CLAUDE.md lines below (57137 to 52184 bytes of the 61440 budget). The pre-trim text is verbatim; the RC-rules / kit lines are in `docs/FLEET_KIT_ADOPTION.md` and the halt-boundary lines in `docs/SIBLING_SWEEP_AND_BOUNDARY.md`. CLAUDE.md keeps each rule and every guarded needle. The lines on machine use, tools, verification and session shape were brought up to date on 2026-12-24 (`docs/rulings/2026-12-24-session-does-the-work-grant.md`) and are no longer the pre-trim text.

Intro: Live League / TFT coaching dashboard. Reads Riot Live Client API, calls Claude Haiku for coaching and Sonnet for vision, writes JSON to `data/`, serves `:8888` HTTPS dashboard locally on Legion (1-PC, ADR-011). RC is tkinter-free (asyncio AppLoop; 3 residual .after() files, all frozen app-core). Daemon Slayer (`:8860`) computes real DPS math per champion.

Rules-only note: **This file is RULES ONLY.** The long form of every rule - history, incidents, measurements, reasoning, dated evidence - is `docs/claude-md-history.md` (verbatim pre-condense snapshot). Read it when a short line below is ambiguous; never edit the snapshot to fix a fact, fix the rule here.

Docs map:
- **Deep references:** `docs/DAEMON_SLAYER.md` (DS engine; ENGINE_VERSION + patch live in its banner and `/health`, not here) - `docs/AGENTS.md` - `BACKLOG.md` (aspirational).
- **DS seam route ownership (measured; guarded by `tests/test_claude_md_ds_route_attributions_rm336.py`):** `dps.py apply_rune_offense_grants` parsed by /dps + /hybrid + /rank-bruiser; `hybrid.py apply_ad_axis_ability_damage` parsed by /rank + /rank-bruiser, NOT /hybrid (credits PHYSICAL+TRUE; MIXED held; MAGIC permanently excluded); `ehp.py score_by=team_blended` parsed by /rank-tank only; `ult_rates.py apply_canonical_cast_rate_keys` - NO HTTP route parses it (RM-333). All DEFAULT-OFF.
- **DS Arena mirrors:** credit their OWN DDragon stat line (R161 doctrine B), but DDragon carries no proc MAGNITUDE for burst mirrors, so the row's own `note` is the authority - doctrine B is NOT a licence to zero a mirror out (RM-323).
- **ADRs:** `docs/adr/README.md` - check it before re-litigating a past choice.
- **Dated artifacts** live in `docs/_archive/` (excluded from ripgrep).

Topology:
- Legion is the ONLY box (1-PC, ADR-011): League + Vanguard + RC + supervisor + vision + dashboard + OBS. Since the 2026-10-31 launcher cutover (PACKAGING_PLAN section 5) NO task starts RC: rc-shell launched with `--profile dev` spawns `ops/launcher/service_host.py`, which runs the supervisor, the LCU agent, the Live Client relay, the hotkey listener and Phase 3 in one job object. No autostart; quitting the app stops all of it.
- LOOPBACK ONLY (operator order 2026-12-08, "remove tailscale as a thing"; ruling `docs/rulings/2026-12-08-remote-lcu-control.md`, ADR-005 superseded): every RC listener binds `127.0.0.1`, Host gates and cert SANs are loopback, no tailnet / LAN / phone access, no `RC_DASH_BIND` / `RC_DASH_CONTROL_NETS` / `TAILNET_NETS`. The Tailscale client stays installed; this is RC's posture only.
- Host names never enter a tracked file, a note or a log (scrubbed 2026-10-09, MAIN 2246 sec 3-4); gitignored `ops/local_hosts.json` is no longer read for a live name. Placeholders `rc-host`, `example-tailnet`, `100.64.0.x`, `192.0.2.x` (RFC 5737) stay, because the history and leak guards still use them.
- Peer machine row is history only (bridge decommissioned, ADR-012).
- Vision `127.0.0.1:8889` is a SEPARATE `pythonw moon_vision_server.py` process, not in RC: RC's `dashboard/_vision_watchdog.py` respawns it, so an RC restart does not reload it. Game host is config: `core/game_host.py` `RC_GAME_HOST` (default `127.0.0.1`) for Live Client `:2999` + LCU.

Cross-repo channel and byte pins:
- Spelling traps: a checkout path may hold a REAL SPACE where its GitHub name uses a hyphen (on purpose); always QUOTE such paths (`-File C:\Some Sibling\x.ps1` unquoted fails silently).
- A tracked copy of an outbound note, and any dated one-off report, goes to `docs/_archive/<yyyy-mm>/`; the `docs/` root holds living docs only, the repo root only entry points and standard files (MAIN 2246 sec 3).
- `ops/loop/slots.py` + `ops/loop/winmutex.py` are BYTE-IDENTICAL-BY-CONTRACT, pinned by `SHARED_SHA256` in `tests/test_loop_concurrency.py`. Re-pin is a JOINT act: never regenerate digests from local disk; copy the sibling's file BYTE-level, never `write_text`.
- Pin carriers: RC + Sibling-A + Sibling-B. Sibling-C is archived - never chase its digest. The newest participant vendors last.

Paths:
Machine paths are never written here (MAIN 2246 sec 3): `<repo>` = this checkout's root (`git rev-parse --show-toplevel`; code derives it from `Path(__file__)`, `$PSScriptRoot` or `%~dp0`).
- Project root: `<repo>\`

Hard rules:
- **Hook findings are version-specific and expire - re-measure, never inherit.** Before concluding a hook did not fire, rule out an invalid `settings.json` and an untrusted workspace; presence is not proof, only end-to-end is (stage a banned glyph, commit, assert HEAD unchanged). Memory `reference_git_hooks_authoritative_and_traps`.
- **No em-dashes or en-dashes, no smart quotes - ever.** 7-bit ASCII in all authored text incl. chat. Use ` - `. (Why: PS 5.1 ANSI-decodes no-BOM `.ps1`.) Em/en purge done (`tools/strip_em_dashes.py`; the `"-"` no-data sentinel is operator-approved); smart-quote retro-sweep NOT done (operator-gated). Not swept: `*.log*`, `docs/_archive/**`, `.jsonl`, binaries.

Third-party lift: license gate:
- A repo can contradict itself (LICENSE vs `package.json`): read both.
- Whoever cleared it may not own it (credited prior authors = multiple holders).
- A LICENSE can name NOBODY (unrendered template): read the copyright LINE. Also watch truncated licenses, commented-out manifest declarations, and `NOTICE` files naming adapted upstreams.
- BUSL-1.1 = DO-NOT-VENDOR.
- The WRAPPER does not clear the PAYLOAD: enumerate marks, icons, fonts, sample data and committed binaries. RC is Apache-2.0 and PUBLIC, so NC / SA assets cannot be absorbed. The trap is licence-family INDEPENDENT.
- GPL/copyleft stays DO-NOT-VENDOR regardless of verbal clearance. Always-legal path: re-implement from observed behaviour.

Memory recall (Perseus Vault):
- Recall through that tool, not raw `perseus_vault_recall` (returns bodies twice).
- Take a `key` from the listing and fetch that ONE entity when you need a body.
- It is a MIRROR, never the source of truth: never fix a fact only in the vault. Re-sync after changing CLAUDE.md / Claude memory / LEDGER / ROADMAP / BACKLOG: `python tools/perseus_sync.py`; coverage: `--verify`.
- `status: healthy` is NOT proof recall works; only `embedded == active` is.

Session workflow and hand-off:
- **Session-End Ritual** (`wrap` / `/done` / `end session`): procedure in `tools/done.md` (LEDGER entry in `docs/LEDGER.md`, never CLAUDE.md); independent steps in parallel. No banner, no review: the ONLY chat output is `Done ritual complete, safe to clear` (or `/done stopped: <reason>`).
- **The hand-off (FLEET-COMMON item 5) is `RC-NEXT-SESSION.txt` in the REPO ROOT, TRACKED; the write is UNCONDITIONAL**, overwritten whole each /done (never appended, dated or duplicated). `Desktop\RC-NEXT-SESSION.lnk` is only a shortcut - do NOT write to the Desktop. `NEXT_SESSION_PROMPT.md` is RETIRED - do not recreate it or file its absence.
- **Standing autonomy (operator 2026-12-05, widened 2026-12-19 and 2026-12-24):** records in `docs/rulings/`, queue `ops/loop/control/backlog.md` (local, gitignored); the hand-off `Mode:` line carries the queue; work it until the operator halts; the BOUNDARY list and frozen files still bind.
- Do NOT probe the retired Peer bridge at wrap.

Execution Efficiency and Session Default:
- **R1** Write tracked files with Edit / Write: `tools/stop_claim_gate.py` reads a shell-made write as an unbacked claim. If you did use the shell, back the claim with `git show <sha> -- <path>`.
- **R3** Computer use is open: screenshots, reading the screen, the clipboard, a browser, and mouse and keyboard control of desktop apps, whenever they help. Two limits: nothing that touches League / Riot / Vanguard (BOUNDARY in `CLAUDE.md`), and no desktop input at all while a game process runs (`assert_no_game` in `tools/desktop_e2e/rails.py`, ADR-019 rail a).
- **Tiers:** Tier-0 cosmetic = `py_compile` (no suite, no restart); Tier-1 one module = `py_compile` + touched test files + the guard files `python tools/census_pins_for.py --base HEAD` prints BEFORE the commit (stage new files first; for work already committed `--base <merge-base>`, because against HEAD it compares nothing) (that list is the minimum: add any guard you know applies; never pick guards by file name alone, never run the whole ratchet family in a slice; the merger repeats it on the merged tree with `--base origin/main`); Tier-2 schema / engine / scorer / item-effect / `ENGINE_VERSION` = full dual suite ONCE by merger via `fleet_suite_gate` `-n 4 --dist loadfile` + DS `:8860` restart; verifier = cited tests + `--collect-only` (table: `tools/done.md`). A whole suite runs only through the gate: never serial, never by a slice.
- **R5** Classify every change into a tier; run only that tier. **R6** Run a suite ONCE; re-run only if edited since or the pipe glitched.
- **R9** Multi-agent work is for work that splits; substance decides, not file count ("Session Default" in `CLAUDE.md`). **R11** A backend, version or doc change needs no screenshot.
- Hooks: PostToolUse `tools/pytest_guard.py` is py_compile-only and never runs a suite; PreToolUse `tools/text_first_guard.py` adds a one-line hint naming the state API and never blocks (`ops/runtime/allow_visual.flag` silences it).
- Session Default opener: Every session is **orchestrated + multi-agent + self-adjudicating + self-adversarial** (operator 2026-07-30; restated 2026-09-09: "sub-agent first to keep main session quiet and clear, always"). Choosing it needs no justification; departing from it does.
- One merger; disjoint slices decided up front; agents that write in parallel each get a worktree. Work that does not split goes to ONE agent.
- The producer never grades its own output: before a merge or "done", the read-only `verifier` checks each substantive claim against the tree and defaults to refuted (Tier-0 exempt). Two agents agreeing is not evidence.
- Spec first, checked against ground truth (grep file:line, live state, git) before any code. Intent and acceptance criteria come from the hand-off, the row or the directive; where those are silent, decide and record the choice and its assumptions in the commit.

Testing Discipline, Verification, Other conventions:
- **TDD first:** failing test, then fix, then the touched test files; the whole dual suite (`tests` + `agents/daemon_slayer/tests`) is the merger's ONE gated Tier-2 run. Every pytest runs from the repo root - never `pytest .`.
- **Suite speed (MAIN ORDER 2026-10-25 2045):** in-session loops = touched modules or `--lf`; whole suite once at merge / /done, `-n 4` locally (never `-n auto`; operator 2026-11-10, "-n 4 standing": overrides MAIN 2045's `-n 8` for RC until the operator or MAIN changes it).
- Do not restate suite counts anywhere; measure with `--collect-only -q` (doc counts are unguarded and go stale).
- Before a mutation / fault-injection round, digest every durable store it could reach and attribute any change to a named writer before grading; an unattributed change voids the round.
- Prefer assertions on computed quantities over data-fragile cross-item comparisons. Wrap class-accessed stubs with `@staticmethod`.
- Before writing a probe or test, grep and cite file:line for every method, field and data shape it uses.
- Verify external state live (API keys, account IDs, PIDs, "X is broken") before asserting it; never trust a stale doc or another agent's output.
- Tier-2: the merger's gated suite run is fresh, on the final merged tree, before "green" (output to a FILE; assert the summary line AND the exit code); `ls` every cited test file, report counts observed THIS run. Never carry a subagent's count, CI claim or file claim forward unprobed: the `verifier` subagent re-runs only the cited test files + `--collect-only`, never a whole suite. When the pipe wedges, ground truth = `git status` + Edit result + pytest to a file + a DONE sentinel.
- **Error handling:** never surface raw API errors (credit, 400, rate-limit, thinking-block) in any coach / dashboard panel; render a friendly degraded message and log the raw error to `logs/`.
- **Engine / build:** validate champion-specific fixes per champion; grep sibling cases (champions, modes, duplicate build paths) and test each, root-cause first. Narrow a proc/effect fold from the tightest set, with a test that unrelated proc types are excluded, before widening.
- **DS batch workflow:** next batch from ROADMAP, schema/engine change, tests green, bump engine version, commit + push, verify live, hand-off. Wait for the DS `:8860` restart to settle before launching a suite.
- **Windows:** Claude Desktop may be an MSIX install (`%LOCALAPPDATA%\Packages`). Background daemons use `pythonw.exe`; every console-subsystem child of a windowless parent needs `creationflags=CREATE_NO_WINDOW`. Keep runtime records under the repo root (AppData is MSIX-virtualised).

Runtime reference:
- **Dashboard:** `web_dashboard.py` at `:8888` HTTPS; endpoints `/`, `/api/state`, `/api/health/all`, `/api/input`, `/api/command`, `/api/ds-preview`, `/metrics`. Viewed at `https://127.0.0.1:8888/` (loopback only); design baseline 1920x1080 WITH Chrome chrome (~1920x920 viewport); `main` flex-grows (no layout pinned to 1280). Cert: `tools/regen_rc_cert.ps1`. Per-host Anthropic key names are NOT recited here.
- **Launch / scheduled tasks:** NO scheduled task (Topology; unregistered 2026-10-31); launcher state `ops/runtime/launcher_status.json`. Vision has NO task; `dashboard/server.py` self-heals `:8889`; DS `:8860` is a child of RC's DsWatchdog. Full list + restarts: `docs/OPERATIONS.md`.
- **Vision:** the separate vision process self-grabs frames (`vision_server/_frame.py`; `screen_agent.py` has no task); coaches read `:8889/latest-frame`. `_run_vision()` gates on `_fetch_game_data() is not None`. Tiered: OCR first, Sonnet for misses; calibrate `data/vision_regions.json`. Its Live Client relay (`vision_server/_relay.py`) self-heals when stale and `GAME_HOST` is local.
- **Mode detection:** `game_reader.py._process_game()` -> `core/game_snapshot.py`. ARAM Mayhem (`KIWI`) -> `MODE_ARAM`.
- **Current state:** health/PID `ops/runtime/health.json`; game `data/{aram,arena,brawl,tft}_coaching_data.json`; activity `logs/YYYY-MM-DD.log`; commands `docs/OPERATIONS.md`.

Active priorities and Settled (evidence prose only; every `Reverses if:` clause stays in CLAUDE.md):
- Active priorities intro: Per-item completion ledger relocated to `docs/LEDGER.md` (append-only, newest-first). NEVER append item-ledger entries here (CLAUDE.md is CI size-budgeted < 60KB); touch CLAUDE.md only for rule / frozen-list / Settled changes. Open work: `ROADMAP.md` + `BACKLOG.md`. Recent sessions: `WAKEUP_NOTES.md`. Deep archive (items 1-324): `docs/history_notes.md`.
- Shape: (RM-494, FLEET item 5): every line is the RECORD of a measurement at a date, not a live check - this block has itself carried three fences that were false when written (brawl-deadcode, "audit the tarball", the `KNOWN_EXCEPTIONS` fence). Each line therefore ends in `Reverses if:` naming the observation that re-opens it. Meeting a reversal condition re-opens the question for a measured re-check; it is NOT a licence to delete the fence, and a fence is never deleted for lacking a live defect.
- **Meraki is NOT the source for item PEN / LETHALITY / resist-reduction MAGNITUDES (DDragon `<stats>` only), and `aram_modifiers` is LOLMATH-sourced, not Meraki.** Item PASSIVE FORMULAS: Meraki items are frozen at content patch 25.15 (measured 2026-10-24, RM-808: Hubris, Dawncore, Mirage Blade, Turbo Chemtank stale), so live DDragon prose wins, CommunityDragon per-patch game data breaks ties, and Meraki is a fallback only where both are silent. Reverses if: DDragon stops carrying `<stats>` magnitudes, Meraki publishes a content patch at or past the DDragon patch, or a live-client comparison measures DDragon or CommunityDragon wrong where Meraki is right.
- **Research-list CLOSED negatives:** LCU client/codegen repos inferior; LCU endpoint catalog reference-only (verbal clearance only, no LICENSE - not permission for any other repo); no Arena/Cherry/Mayhem lobby-create payloads in the corpus; `.rofl` full parse out of scope (Layer-1 spike in BACKLOG); ML win-predictors / CV-minimap / voice / `riot-offline-mode` CLOSED; Pengu `league-client-mcp` = NO. Reverses if: a candidate's LICENSE changes (re-run the licence gate on that one) or the operator re-opens a named item.
- **Brawl is retired from champ-select, but `coaches/brawl_coach.py` is LIVE-REACHABLE** (URF / ARURF / ONEFORALL / GAMEMODEX / NEXUSBLITZ route to `MODE_BRAWL`, live Haiku call). Never delete it as dead code; its `GAME_MODES` is never read - do not make it a gate. Say "unexercised, not unreachable". LEDGER 1222. Reverses if: the router is measured at HEAD sending NONE of those modes to `MODE_BRAWL` (only then may removal be proposed).
- **The all-173 DS_SWEEP is CLOSED (173/173).** Do not re-open the roster or re-scan for uncovered champions; further growth needs a schema lift, not another pass. Probe traps: `POST /rank` is the CARRY scorer and ignores enemy shares (use `/rank-<archetype>`); `item_ids=[]` under-ranks amp items. Reverses if: Riot ships a champion beyond the 173 (sweep that one only) or a schema lift lands.
- **Pre-2026-07 ledger commit citations are ~50% unresolvable, EXPECTED; most are the PARTIAL 2026-06-21 filter-repo rewrite and RECOVERABLE.** The work landed: verify by merge hash / file / test, never by a slice hash. The 06-21 map is NOT retained: `.git/filter-repo/commit-map` is the 2026-11-01 map (`*.s180-rewrite` = s180's); look a hash up in both, then `docs/SHA_CITATION_MAP.md` (RM-501, from the 06-21 map). Repair tool `tools/rewrite_sha_citations.py` (RM-501: never applied to the append-only history files; the LEDGER repair is a merger-owned mapping list). Reverses if: RM-501's repair is applied to a file - then re-derive that file's unresolvable count and restate it.
- **Biggest pending non-engine item: the s220 Post Game Review reframe** (UI; operator-decided scope = single-match richer layout; the 0-100 score is an RC heuristic over enriched stats, no Claude/Riot dependency; staged S2-S5, each with the UI-audit ritual). Legion 1-PC consolidation is DONE (ADR-011). 101.qq.com duo-synergy is LIVE-WIRED (item 277; `RC_DUO_SYNERGY_LIVE=0` kill switch); its capture is TRACKED third-party data recorded in `NOTICE`. Reverses if: S5 ships (the item is no longer pending) or the operator re-scopes it.
- Third-party lift gate, Windows bullet and Docs-map ADR / dated-artifact bullets: full pre-trim text is in the blocks above.
- Session Default last bullet (pre-trim): Subagents that generate files (esp. tests) run ruff before reporting done.
- Third-party lift, licence-audit bullet (pre-trim): A licence audit and a behaviour audit are DIFFERENT audits; enumerate EVERY top-level directory for both. An empty grep is a claim about your pattern. Do NOT write "audit the tarball, not the repo" (refuted).
