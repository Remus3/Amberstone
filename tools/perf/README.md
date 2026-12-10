# tools/perf - REL-8 perf harness (ADR-021 D8)

Attach-only tooling for the release perf gate. Nothing here launches the app,
League, the Riot client, Vanguard or a game: every tool reads the process
table of whatever is already running (today the dev profile, later the
installed app).

- `budgets.json` - the ONE budgets file (schema 1). Initial budgets from
  ADR-021 D8 / PACKAGING_PLAN REL-8; `measured_baseline` holds the latest
  real measurement (s185 C55, 2026-12-09, local, agent session: a 35-minute
  window-open soak plus the first DORMANT run) beside them, and
  `baseline_history` keeps the earlier ones (C50). A missed budget is
  reported and filed, never loosened to fit.
- `sampler.py` - process-tree sampler. Per process per tick: pid, ppid, name,
  exe, private bytes, working set, handles, threads, GDI / USER objects
  (GetGuiResources), CPU percent of the whole machine, job membership
  (IsProcessInJob). JSONL, one row per tick, appended as read.
- `soak.py` - runs the sampler for `--duration`, or re-judges a samples file
  (`--from-jsonl`). After the warm-up it fits an OLS slope per process
  (private MB/h, handles/h, threads/h), flags monotonic handle / thread
  growth, checks the `--state dormant|active_idle` CPU / RAM budgets, and
  writes `samples.jsonl`, `summary.json` and a self-contained `report.html`
  (inline SVG, no network reference) to `<sidecar>\RC\Build\perf\<stamp>\`
  (or `--out-root`). Exit 0 pass, 1 breach, 2 inconclusive, 3 usage.
- `process_inventory.py` - one-shot snapshot of the selected tree (parent
  chain, job membership) plus every listener it holds. Exit 1 if a selected
  process listens on a non-loopback address; with `--expect-empty` (the
  after-Quit check) also if any selected process or any listener on
  `--ports` remains; with `--allow-names a,b` if a selected process has any
  other image name; with `--require-ports P` if nothing selected listens on P.
- `release_qa.py` (REL-8, s185 C46) - the release-QA workflow's assertions,
  every budget read from `budgets.json`: `wait-ready` (the app's
  `--qa-ready-file` JSON; window-up time under `cold_start_to_window_s_max`),
  `installer-size`, `check-install` (exe, uninstaller, HKCU uninstall entry,
  Start-menu shortcut present or absent, polled), `check-path` (user data
  kept or deleted), `quit` (runs `<exe> --quit`, then polls until nothing
  from the install dir runs and nothing listens on the ports, under
  `quit_to_zero_processes_s_max`). Exit 0 pass, 1 fail, 3 usage.
- `fake_game_loop.py` (REL-8) - a synthetic Live Client API on
  `127.0.0.1:2999` (HTTPS, self-signed per run; loopback only) replaying an
  always-running fictional game, so the soak runs the app against a game
  with no League, Riot client, Vanguard or live game anywhere.

## Release QA (`.github/workflows/release-qa.yml`)

Runs on a fresh `windows-latest` VM on `v*` tags and manual dispatch only,
never on this PC: build the unsigned installer, silent install (`/S /D=`),
assert the install, launch `--hidden --qa-ready-file=<f>`, inventory,
30-minute soak against `fake_game_loop.py`, `--quit`, silent uninstall (user
data kept), reinstall, uninstall with `/DELETEDATA` (user data gone), and
upload the soak report and inventories. The app hooks live in
`rc-shell/src/qa_hooks.js` (inert unless passed); `/DELETEDATA` is in
`rc-shell/installer/uninstaller.nsh`. The upgrade job (install N-1, then N)
waits for the first published release; the workflow header records why.

Positive controls (`tests/test_release_qa_rel8.py`, run locally in the
suite): a deliberately leaky process fails the soak and an idle one passes;
an orphaned child fails `--expect-empty` and passes once gone; a `0.0.0.0`
listener fails the loopback check and a `127.0.0.1` one passes.

Selectors (all three tools): `--pid N` (that process and its descendants;
`self` = the tool's own process), `--match a,b` (case-insensitive name
substring; a match brings its descendants), `--exe-dir D` (exe under D).

psutil comes from `requirements.txt` (already in the repo's Python); it is
imported lazily so a checkout without it can still import the modules. If a
separate environment is ever needed it goes ONLY under
`<sidecar>\RC\Tools\perf_venv`.

## Examples

Prefer `--pid <shell pid>`: the service host and every service it starts are
descendants of the shell. A bare `--match pythonw` also catches every other
pythonw on the machine (sibling trees' daemons), so use it only with care.

    python tools/perf/soak.py --pid <shell pid> --duration 1800 --interval 10
    python tools/perf/soak.py --pid <shell pid> --duration 1800 --state dormant
    python tools/perf/soak.py --from-jsonl <dir>\samples.jsonl --out-root <dir>
    python tools/perf/process_inventory.py --pid <shell pid> --ports 8888,8889,8860
    python tools/perf/process_inventory.py --exe-dir <install dir> --ports 8888,8889,8860 --expect-empty

A run shorter than `leak_warmup_s` + `leak_min_window_s` (10 + 5 min by
default) is `inconclusive` for slopes by design: a per-hour slope cannot be
read from a one-minute window. Use `--warmup` only for pipeline checks.

## RM-2132: does the residual growth appear in the app?

RM-2132 / hand-off P2 left about 17 percent of memory growth unexplained after
`8fe1e20c32`. It was measured in pytest workers running the snapshot-panel
suite, not in the app. To check whether the app's own processes show it:

1. Start the dev profile normally and leave it idle (no game needed).
2. `python tools/perf/soak.py --pid <shell pid> --duration 14400 --interval 10`
   (4 h; the 10-minute warm-up is excluded from the slopes).
3. Read `summary.json`: every app process's `private_mb_per_h` and
   `monotonic_handles` / `monotonic_threads`. A slope within 1 MB/h and no
   monotonic growth in every app process means the residual is suite-only
   (pytest worker state, fixtures, imports), not an app leak.
4. If a process breaches, `report.html` names it; attribute it there
   (for a Python service, a `tracemalloc` top-delta capture is the next step,
   which REL-8 proper adds to the services).

## Still owed by REL-8 proper

A first green run of the release-QA workflow (it cannot run until main is
pushed), the upgrade job, DORMANT / ACTIVE driving on the VM, `tracemalloc`
deltas from the services, and leak slopes within budget. C55 measured: the
C50 renderer handle leak and service-host growth are gone (RM-2174); shell
main, main.py and the renderer still grow faster than 1 MB/h (RM-2180);
DORMANT CPU passes but DORMANT RAM is 267 MB against 150 (RM-2181); the
4 h soak is RM-2173.

s186 (RM-2181): a DORMANT start no longer touches the default session (its
first touch starts a renderer with no window) and the Riot Client watcher's
tasklist runs with no console host. Dev DORMANT 5 min: 248.1 -> 190.7 MB
working set. The DORMANT RAM budget was re-set 150 -> 215 MB under ADR-021
D8 Reverses-if: a bare Electron 45 app is 169 MB working set on this PC, so
150 was unreachable. The measurement and the ruling sit in `budgets.json`
`budget_resets`; the first packaged and CI VM DORMANT runs re-check it.

## Driving DORMANT locally

DORMANT needs both the `--dormant` flag and the saved "Launch when Riot
Client opens" pref (`{"lifecycle": {"launchWithRiot": true}}` in
`<userData>/rc-shell-state.json`). Use a walk userData
(`--user-data-dir=<walk folder>`), never a real profile, and pass the same
`--user-data-dir` to the `--quit` launch (the single-instance lock is keyed
on userData, so `release_qa.py quit`'s bare `--quit` cannot reach it). The
pref registers a login item (`HKCU\...\Run`, value `com.amberstone.shell`):
afterwards set the pref back to false and launch once so the app's own
login-item API removes it, then check the Run key.
