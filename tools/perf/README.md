# tools/perf - REL-8 perf harness (ADR-021 D8)

Attach-only tooling for the release perf gate. Nothing here launches the app,
League, the Riot client, Vanguard or a game: every tool reads the process
table of whatever is already running (today the dev profile, later the
installed app).

- `budgets.json` - the ONE budgets file (schema 1). Initial budgets from
  ADR-021 D8 / PACKAGING_PLAN REL-8; `measured_baseline` stays `null` until
  the first real measurement is recorded beside them.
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
  `--ports` remains.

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

The release-QA workflow (REL-5 build, silent install / uninstall on a CI VM,
lifecycle states from REL-7), `tracemalloc` deltas from the services, demo
fixtures replaying a synthetic game loop, the cold-start / Quit-time /
installer-size measurements against `budgets.json`, the positive controls (a
leaking fixture fails the slope check, an orphaned child fails the Quit
check), and the first `measured_baseline`.
