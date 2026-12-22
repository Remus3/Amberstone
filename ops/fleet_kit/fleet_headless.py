# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 the operator - the kit's owner and sole copyright holder. See NOTICE.
"""Fleet kit - the ONLY path that starts a headless `claude` in any repo here.

Vendored byte-for-byte into every repo at ops/fleet_kit/ and pinned by
MANIFEST.json. Do NOT edit a vendored copy: report the defect to MAIN, which
ships a new kit version to every repo at once.

What it enforces (FLEET-COMMON item 10):
- the second-account proxy, read from the user variable CLAUDE_HEADLESS_BASE_URL
  (registry first, so deleting the variable stops even a long-lived process),
- fail closed: unset / non-loopback / unpinned / unreachable -> Refused, never a
  fallback; any --fallback-model or auto-fallback flag is refused at the door,
- at most RUNS_CAP runs started per rolling WINDOW_S per tree (v26: a higher
  cap, at most RUNS_CAP_MAX, only from the machine config), counted under a
  lock; an unreadable budget file refuses (fail closed) and is never reset
  except by the recorded, interactive `budget reset`,
- never spawn on this repo's own notes, or on notes marked TERMINAL / no-reply
  (marker LINES and whole name tokens only; ORDER / FIX / RULING never damped),
- lean flags (strict MCP + project settings, or --bare - refused when the caller
  says its floors live in hooks), sonnet unless the work writes code, effort low
  for acknowledgements,
- no visible console window, the claude executable never taken from the working
  directory, and a timeout kills the whole process tree,
- one usage line per run, and the live status file the lane widget reads, never
  left reading "running" after the run ends however it ends.

v4 adds OPTIONAL keyword parameters to spawn() (v3 behaviour when omitted):
cwd, stdin, return_stderr, persist / session_id / resume, model, effort,
setting_sources, floors_in_hooks, pin, log_path (streamed stream-json log),
halt_file; plus write_progress() for ops/loop/control/progress/<task>.json.

v5 adds sibling kit files (this file's API is unchanged by them):
fleet_watch.py (watcher primitive), fleet_secrets.py (secret references) and
tokens.json + tokens.css (shared dashboard design tokens).

v6 adds fleet_lanes.py (per-repo lanes, one worktree each, under the 3-slot
machine governor) and OPTIONAL spawn(governor=...): None (default) takes no
slot, exactly as v5; "queued" or "interactive" holds one governor slot for the
run, waiting in the fair queue (status "backoff" while it waits) and refusing
on governor_timeout. One slot per executor call: never also hold slots.hold()
around a governed spawn. Ruling: inbox acknowledgements stay outside the slots.

v7 adds fleet_checklist.py (FLEET-COMMON item 13, the session checklist) and
an OPTIONAL write_progress(..., checklist=[{id, task, state, eta_s}]) field;
without it the progress file is byte-for-byte the v6 shape.

v8 adds fleet_inbox.py (FLEET-COMMON item 14, inbox cost discipline: triage on
sonnet/low, mechanical acks, an outbound cap, a hop limit, the build-vs-inbox
cost split) and an OPTIONAL spawn(kind=build|inbox|triage). The usage line
gains "kind": the explicit value, else inferred by run_kind() (a channel-note
name is inbox, an empty note unattributed, any other label build).
Kind "inbox" is a run that DOES the work a note orders (an ORDER / FIX /
RULING lane); "triage" is the cheap classification look; "build" is the rest.

v10 (backward compatible; every new parameter is optional):
- a block-quoted line (`> TERMINAL`) is never a marker: quoting a note is not
  marking this one (RSC 1540 gap 1);
- the usage line carries "is_error" and "subtype" from the claude result, and
  spawn's return adds "receipt", the full result event (RSC gap 2, LW 1258 A);
- the run budget lock is an OS byte-range lock on a file that is never
  unlinked, so a dead holder frees it at once (RSC gap 3);
- halt_file halts on ANY entry at the path, a dangling symlink included
  (RSC gap 4);
- a POSIX timeout kills the child's whole process group (RC 1915);
- _run passes a literal creationflags= to Popen (LW 1258 B), and launch() is
  its public name (RC 2220 d);
- spawn(stdin_data=...) keeps the prompt in argv and feeds stdin_data on
  stdin (RC 2220 e); a custom run= that accepts on_start gets it, and the
  usage line records "child_marked" (RSC 0523 item 6);
- an OSError before the run starts is a Refused, never a raw escape;
- _atomic_write retries a briefly locked target and never orphans its tmp
  (RSC 0523 item 2);
- status task names are the MAIN 0915 basic set only (TASKS; CS 1234);
- a command-line entry: `python fleet_headless.py spawn ...` (CS 0224).

v11:
- the command line gains ONE pass-through, `--permission-mode MODE`, its
  value limited to the CLI's own modes (PERMISSION_MODES), mapped to
  extra=("--permission-mode", MODE) and screened by check_door like any
  extra (ruling R2). There is no generic --extra on the command line;
- a governor SlotTimeout is reported as a fixed kit message built from
  numbers, never str(exc) (CS 1623 item 6).

v12 (race guards, FLEET-COMMON 16; ruling 2026-10-08 lane-progress-location):
- main_checkout(path): the tree's MAIN working tree for path, resolved
  file-only from a linked worktree's .git file (identical to
  fleet_lanes.main_tree, kept import-free of it);
- write_progress() always writes to main_checkout(root)/ops/loop/control/
  progress/<task>.json, so a caller passing its worktree cwd lands in the main
  checkout; the returned doc carries "path" (the file written; not on disk);
- sibling kit files fleet_gitlock.py, fleet_claims.py, fleet_suite_gate.py and
  fleet_test_guard.py (this file's other API is unchanged by them).

v13 (KIT-13 defects; GH-HYGIENE ruling 2026-10-08):
- write_progress() is atomic per call AND per task: every write goes to its
  own temp file (<task>.json.<pid>.<thread>.<random>.tmp, never shared by two
  writers, even two threads of one process), is moved over <task>.json with
  os.replace, then READ BACK; a lost or torn write is retried, and a write
  that cannot be confirmed raises instead of passing silently;
- `python fleet_headless.py progress --root R --task T --pct P --step S
  --eta-s E --status running|done|failed` writes one progress file from the
  command line, so an agent never needs a helper script of its own (two
  agents sharing one helper script lost intermediate writes);
- sibling kit files fleet_identity.py (FLEET-COMMON 17) and
  fleet_rewrite.py (the operator-gated history rewrite helper).

v14 (KIT-14; every change backward compatible):
- state "blocked" (STATES, PROGRESS_STATES, tokens.json states): a start that
  cannot run for an OUTSIDE reason - today an unreachable proxy - writes
  state "blocked" with a "reason" field to inbox_status.json instead of
  "refused" (SS 0025). It still raises Refused (subclass Blocked) and still
  logs the same message text, so substring matchers keep working;
- distinct refusal codes: every Refused carries .code - "refused",
  "blocked", "proxy-unreachable", "budget-unreadable", "budget-lock-unopenable",
  "budget-lock-busy", "budget-write-failed", "budget-spent" (RSC 1925);
- write_progress(..., reason=None) and `progress --status blocked --reason R`;
- conformance() also requires each FLEET-COMMON marker ALONE on its own line
  (SS 2239 c: a splice with the bare BEGIN string welds the first heading onto
  the marker line while the block hash still passes).

v15 (KIT-15; every change backward compatible):
- child_env() sets CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 (BG_OFF_ENV): a
  `-p` child that dispatched a background sub-agent and ended its turn
  exited and killed the sub-agent mid-work (LW 1020 item 7, seen twice).
  With background tasks off in the child, every sub-agent and command it
  starts runs in the foreground and finishes inside the turn. The rule for
  a child prompt is the same: foreground only.
- A non-UTF-8 .git link file no longer crashes main_checkout (and
  fleet_claims._gitdir_of, fleet_identity._main_checkout,
  fleet_lanes.main_tree): UnicodeError is caught beside OSError and the
  existing fallback answers (RC 1925 a).
- fleet_suite_gate.resolve_exe: a bare suite command whose PATH hit is a
  .cmd/.bat shim (npm) runs by that full path on Windows (EW 1955).

v18 = the KIT-16 batch (built as "v16"; the FIX versions v16 and v17 took
those numbers, so every "v16 (KIT-16)" note in the kit ships in v18)
(Fleet Insights 2026-10-09 R1, KIT-15 adjudication c9836ae):
- kind "order" (KINDS): a run doing the work of a MAIN ORDER / FIX / RULING
  note. run_kind() maps such a note to "order" when no kind is given AND
  when the caller passes kind="inbox" (the v8-v15 lanes logged ORDER work as
  inbox, so the inbox share counted build work as chatter); "build" and
  "triage" given explicitly stay as given. The class is read with
  note_class() (name, else the `# From XX - CLASS` title in head=);
- spawn() refuses an EMPTY or blank note label before anything starts
  (Refused code "empty-note"; status file "refused" with the reason): a
  usage row with no label cannot be attributed (179.65 USD unattributed in
  the 2026-10-09 report). usage_line() still writes "kind" on every row;
- every usage row carries "slot": the caller's lane / slot id
  (spawn(slot_id=...), CLI --slot), else the governor slot's name, else
  null. "governor_slot" is kept unchanged beside it;
- sibling kit changes: fleet_done.py (hand-off size warning, `archive`),
  fleet_test_guard.budget(), fleet_suite_gate (PATH-only resolve_exe, a
  path-free pytest refused when no testpaths config), fleet_gitlock
  (merge / reset / revert lock-only), tokens.json chart = the validated
  tree palette.
- stale progress rows (ruling docs/rulings/2026-10-10-stale-progress-rows.md):
  write_progress() records the row's OWNER {"pid", "start"} - an explicit
  owner=, else env FLEET_PROGRESS_OWNER (a pid; "none" = no owner), else the
  nearest ancestor process named claude / claude.exe (the agent session whose
  tool call wrote the row), else no owner field. owner_alive() answers
  True / False / None (pid gone, or reused: start time differs -> False);
  progress_abandoned(doc) is True for a running/blocked row whose owner is
  dead, or that has been silent over ABANDON_S (2 h). close_progress() turns a
  still-running row into "failed" (pct, step, checklist kept, a "reason"
  added); close_owned_progress() does it for every row a given pid owns.
  spawn() closes, in a finally, every row the child process owned and the
  optional progress_task= row (CLI --progress-task); fleet_lanes.run_lane
  closes progress/lane-<i>.json when the block ends. `progress --owner PID`
  on the command line (0 = no owner).
- also in v18: fleet_suite_gate commit-aware admission + peak_commit_mb
  (RM737-GATE), lane thresholds 130 / 200 s (KIT-15-REPICK), bare words
  resolved on the CHILD's PATH (CS 1840); fleet_inbox ledger lock (RSC 1852
  a); fleet_claims quoted-redirect parser (V18-PARSER) and the bare commit /
  push denial scoped to guarded repos (CLAIMS-SCOPE).
- strict attribution (Fleet Insights 2026-10-16 item 2): spawn() refuses a
  missing / None kind (Refused code "no-kind") as it refuses an empty note
  label, before anything starts; CLI `spawn --kind` is required. run_kind()
  no longer guesses a spawn's kind - it still classifies legacy usage rows
  (kind absent) and re-attributes inbox -> order for ORDER / FIX / RULING.

v19 = STATUS BOARD (FLEET-COMMON 18, operator order 2026-10-18, one-off
train + nightly waiver docs/rulings/2026-10-18-kit-v19-waiver.md):
- fleet_board.py joins the kit: renders the per-tree claude.ai board feed
  (status.json) from the item-13 checklist; `calls` prints the two tool
  calls an interactive session makes to push it; headless never pushes.
- STOP SENTINELS (CS FIX 2026-10-18-1213 item 1): spawn() refuses, code
  "halted", before anything starts, while a path the TARGET tree declares in
  ops/stop_sentinels.json {"paths": [...]} exists; an unreadable file or a
  path outside the tree refuses too (fail closed). No file = no sentinels,
  no default names. The inbox status file's own "halted" is not a trigger
  (spawn writes it itself; it would never clear).
- fleet_identity pre-push: a NEW ref is scanned against the remote's real
  ls-remote advertisement, not local tracking refs (CS 1213 item 2).

v19.1 = EXPLICIT HEADLESS ROUTE (operator order 2026-10-18 "v19.1" B; ruling
MAIN docs/rulings/2026-10-18-headless-route.md; same one-off waiver as v19):
- spawn() reads ~/.fleet/headless_route.json FRESH on every spawn, first in its
  checks: {"version": 1, "mode": "split"} = exactly the v19 proxy path;
  {"version": 1, "mode": "single", "config_dir": <abs dir holding the account
  credentials file>} = the child runs on that account directly (CLAUDE_CONFIG_DIR
  set, no base URL, no probe; --bare refuses, code "route-bare"). Missing =
  Refused "route-missing", anything else wrong = "route-invalid". No default, no
  fallback, no automatic mode change.
- CLAUDE_HEADLESS_BASE_URL stays REQUIRED (check_url) in BOTH modes: deleting it
  is still the one machine-wide kill switch.
- the usage line gains "route" and "kit_patch"; the status file "route".
- CLI: `route show` (mode only, never the path; exit 1 when not valid) and
  `route set split` / `route set single --config-dir DIR` (validated first,
  atomic ASCII + LF write; invalid input leaves the file untouched).
- KIT_PATCH = 1: the manifest version stays 19 (the waiver and rollout key on
  it); the release reads v19.1.

v20 (v19.1 folded in; train waiver docs/rulings/2026-10-18-kit-v20-waiver.md;
KIT_PATCH = 0, no "v19 patch 1" manifest is ever queued):
- ACCT-FALLBACK (ruling docs/rulings/2026-10-18-acct-fallback.md, FLEET-COMMON
  10 new text): the route file may carry {"fallback": {"armed": true, "mode":
  <the other mode>[, "config_dir": ...]}}; it is validated like a primary and an
  invalid block refuses the whole route. Missing or disarmed = no fallback.
  Written only by `route set ... --fallback split|single` / `--no-fallback`.
  ONE trigger: a failed run's own message that classify_limit() reads as the
  7-day window with a parsed reset inside 7 days. The run ends "limit" (no
  in-run retry); ~/.fleet/headless_fallback.json {"since","until","from","to"}
  moves the NEXT spawns to the fallback until "until". A limit on the fallback
  halts (Refused "fallback-halted", status "limit") until the earlier reset;
  never a third route. Proxy / auth / network failures, a 5-hour limit, an
  unknown window and any percentage never trigger. No quota percentage is read.
  Any `route set` or deleting the state ends it. Start / halt / end write one
  line to ~/.fleet/headless_fallback.jsonl; usage lines carry "fallback" and
  "limit", the status file "fallback": true (statusline FALLBK, tokens state
  "fallback"). The rollout writes no fallback block.
- CHECKLIST-ETA-CLOCK: write_progress(..., started=) (see fleet_checklist.py).

v20.1 (operator order 2026-10-18, ruling
docs/rulings/2026-10-18-kit-v20-1-outbound-cap.md): fleet_inbox.OUTBOUND_CAP
6 -> 12 per tree per local day (FLEET-COMMON 14c); ORDER / FIX / RULING stay
exempt. KIT_PATCH = 1: the manifest version stays 20; the release reads v20.1.

v21 (kit train; built on branch kit-v21): KIT-ETA-REMAIN (fleet_checklist
run_clock, statusline runClock: `started h:mm - <pct>% ~<rem> of <total>
Remain [h:mm]`), KIT-GATE-WHO and GATE-SLOTS-2 (fleet_suite_gate), the
FLEET-COMMON 13a / 16c text. KIT-CS-FIX (CS FIX 2026-10-21-0420, CS-1231):
_run starts the child SUSPENDED inside a Windows job object (kill-on-close,
breakaway allowed only when a child asks for it) and resumes it, so a timeout
kills the whole tree, an orphaned grandchild included; it holds NO pipes
(captured stdout / stderr and input are spooled through temp files), so an
escaped descendant can never block the return; a timeout returns after at
most timeout + kill + PIPE_GRACE seconds. spawn's two bare Refused re-raise
sites are distinct (CS 2356 item 5).

v22 (daily kit train, ruling MAIN docs/rulings/2026-10-25-kit-train-daily.md;
cumulative: a tree on v20.1 adopts v21 and v22 at once):
- KIT-V22-SIDECAR: child_env(code=) sets CLAUDE_CODE_TMPDIR to
  <sidecar root>/<CODE>/Temp/claude when that sidecar exists (the usage
  line records it as "tmpdir") (fleet_lanes v22 default
  root SIDECAR_DEFAULT when FLEET_SIDECAR_ROOT is named nowhere); a parent value
  wins; missing sidecar = unchanged.
- KIT-V22-BARE: a bare spawn on the single route is no longer refused
  ("route-bare"): it runs the lean non-bare form (strict MCP + project
  settings, the rules file appended), usage line "bare": false plus
  "bare_degraded": true. Split is unchanged.
- KIT-V22-REAP: fleet_done.py reap (see that file).
- CS-1345: fleet_identity pre-push excludes already-published commits from an
  existing-branch range too.

v23 (daily kit train; cumulative: a tree on v20.1 adopts v21, v22 and v23
at once): KIT-V23-BOARD-LOCAL (operator order 2026-10-25): the status board
is local only - fleet_board.py renders status.json and board.html under
ops/loop/control/board/ and prints no Artifact / ArtifactData call;
FLEET-COMMON 18 rewritten; fleet_test_guard IGNORE adds board.html.

v24 (daily kit train; cumulative: a tree on v20.1 adopts v21-v24 at once):
- KIT-LANES-RACE: _lanes() loads fleet_lanes under a module lock and
  publishes it in sys.modules only after exec_module finished, so a
  concurrent caller never reads a half-loaded module.
- KIT-SIDECAR-PATH: fleet_lanes.SIDECAR_DEFAULT is built from parts; no kit
  line spells the default sidecar root drive-rooted.
- KIT-CLAIMS-CWD: fleet_claims resolves a shell command's relative targets
  against its effective cwd (a leading cd segment), never the project root.
- KIT-VW-CHART: tokens.json chart slot 9 = VW.
- FLEET-COMMON 19: no width-dependent layout in chat.

v25 LANE-CAP: machine lane config ~/.fleet/lanes.json (fleet_lanes.py).

v26 (daily kit train; cumulative: a tree on v24 or v25 adopts v26 at once):
- KIT-VW-RUNCAP (ruling 2026-10-31): the run cap is per tree - 120 per rolling
  24 h unless MAIN set `runs_cap` {CODE: 1..500} in ~/.fleet/lanes.json
  (fleet_lanes.runs_cap; a bad value = 120, logged). A cap hit refuses
  (status refused, reason "run cap", next free time) and writes one
  `cap-hit` line to the machine ledger beside the route file. `budget reset
  --code C --reason "<operator words>"` is the recorded reset: interactive
  only (refused when the child markers child_env sets are present:
  FLEET_SUBAGENT_FIRST=off or background tasks off), archives the in-window starts to
  headless_budget.reset-<date>.json and writes a `cap-reset` ledger line.
  Never automatic. `budget show --code C` prints count / cap / next free.
- RM-798: the usage line and the run budget live in the MAIN checkout even
  for a spawn from a linked worktree (main_checkout(root)).
- KIT-ROUTE-ACCOUNTS (ruling 2026-10-31; the first-account item closed): the route
  is an ordered list of 1 to ACCOUNTS_MAX (3) accounts. Route file version 2
  {"version": 2, "accounts": [entry, ...], "fallback": {"armed": bool}},
  entry = {"via": "proxy"} (the variable as set) | {"via": "proxy", "pin":
  <uuid>} (the variable's origin + /tc-acct/<uuid>) | {"via": "config",
  "config_dir": <abs dir>}. A v1 file reads as a list (split = proxy, single =
  config, a v1 fallback block = entry 2). Runs use entry 1; armed, a parsed
  7-day limit marks the entry in use exhausted and the next spawns use the
  next listed entry not exhausted, back to an entry only at its reset, halting
  ("fallback-halted") when all are exhausted; never on a proxy, auth or
  network failure, a 5-hour limit or a percentage. Any bad entry (used or
  not) refuses; the variable is required for every route. `route set
  --account proxy[:<uuid>] [--account config:<dir>] ... [--fallback |
  --no-fallback]` writes version 1 whenever v1 can say it. Usage line adds
  "entry" and "pinned"; `route show` names positions and via only (and
  "bare": "degraded" when entry 1 is config). No pin or dir is ever printed.
- Progress checklist ids up to 48 chars (VW FIX 0612; = fleet_checklist).
- New kit file fleet_hook.sh (ruling CS-815): the deny hooks run through a
  nonce-checking launcher and fail closed on a stub or missing interpreter.

v27 (daily kit train 2026-11-01; cumulative: a tree on v24-v26 adopts v27 at once):
- KIT-HEADLESS-STDERR: a run that ends rc != 0 logs error = the last 20
  non-empty lines of its stderr (at most 4000 chars), else "rc N"; a timeout
  stays "timeout"; limit classification is unchanged.
- KIT-USAGE-UNPRICED: every usage line carries "priced" (cost_usd is a
  number); a timed-out run logs cost_usd null, priced false.
- KIT-USAGE-SESSIONID: the usage line carries the child's session_id.
- Kit file changes elsewhere: fleet_lanes daily_usd_ceiling, fleet_inbox
  pending-ORDER marker, fleet_suite_gate tree_median_hold, fleet_rewrite
  --range, fleet_hook.sh fast path, fleet_claims lazy subprocess import.

v30 (daily kit train; cumulative over v28 and the unshipped v29 candidate):
- RUNCAP-500 (operator 2026-11-01): RunBudget(path) with no cap resolves the
  machine cap: a path ending in BUDGET_REL names its tree root, the one
  <CODE>-NEXT-SESSION.txt there names the code, fleet_lanes.runs_cap(code) is
  the cap. Anything else (other path, no or several hand-offs, a config
  problem) = RUNS_CAP, 120. An explicit cap wins, never above RUNS_CAP_MAX.
  RUNS_CAP stays the constant default: a gate that needs the live number reads
  budget.cap, never RUNS_CAP. An unreadable file still refuses (fail closed).
- MAIN-4: kinds "report" and "probe" (KINDS), for a report run and a settings
  or canary probe, so they stop reading as build spend.
- LANE-MODEL: spawn with no model takes the lane's default from fleet_lanes
  (key lane_model in ~/.fleet/lanes.json; slot_id or a lane-* note names the
  lane); an explicit model still wins; no key = pick_model as before.
- CARRY-8: a cap hit also writes a pause row (fleet_lanes.note_pause).
- RSC-3 (ruling 2026-11-01-fleet-insights-conflicts): a run with log_path that
  times out logs the tokens its stream showed, partial true; cost_usd stays
  null and priced false. Measured: the stream's output_tokens are stale per
  message, so the count is a floor. A run without log_path has no stream.
- ROUTE-FALLBACK-NOMOVE (ruling docs/rulings/2026-11-08-route-fallback-proxy-
  limit.md): a second recognizer for the SAME one trigger. A pinned proxy
  entry's failed run whose text carries PROXY_PIN_UNAVAILABLE (the proxy's own
  429) opens proxy_probe(): armed route of 2+ entries, a /tc-acct/<pin> URL,
  loopback status endpoint (2 s, no redirect, HTTP 200 JSON), the proxy state
  file at most 150 s old, the pin matched to exactly one row by uuid forms
  only, that row's 7-day bucket >= 1.0 with status "rejected" and a reset in
  (now, now + 7 d + 1 h], and one live status row agreeing (not disabled, not
  "error", same reset ms). Then cls {"window": "7d", "until", "source":
  "proxy-status"} goes to the unchanged _limit_after_run(). Usage line
  "limit_source": "proxy-status" on a trigger; on a miss "limit": "unknown"
  and "limit_probe": <reason> (PROBE_REASONS). The exhaust ledger line says
  "source": "proxy-status". No pin, uuid or name is ever written anywhere.
- KIT-CHECKLIST-CAPS (ruling docs/rulings/2026-11-08-kit-checklist-caps.md
  (a)): _checklist_rows clips task and state with clip(), a byte-identical
  copy of fleet_checklist.clip (marked "...", ASCII ?); past CHECKLIST_MAX
  the progress doc gains "checklist_more": {"count", "ids": first 10}.
- ROUTE-WRITE-LOG (RC RM-2074): every route-file write attempt, refused ones
  included, appends one line to ~/.fleet/headless_route_writes.jsonl (beside
  the route file; ROUTE_WRITE_LOG): {"ts", "verb" (`route set --account`,
  `route set split|single`), "armed", "outcome" ok|refused|failed, "code",
  "error", "old_sha256", "new_sha256" (of the file bytes; null when absent or
  not written), "writer": {"pid", "ppid", "argv0" (base name), "caller"
  (module:function outside this file), "session" (CLAUDE_SESSION_ID or
  CLAUDE_CODE_SESSION_ID when set)}}. No pin, path or account id is written;
  a log failure never fails or changes the write.
- ROUTE-CONFIG-DIR: child_env() drops the parent's CLAUDE_CONFIG_DIR on a
  proxy route (the pin decides the account, never the calling session's
  config dir) and sets it to the route's dir on a named-config-dir route.

v31 (ruling docs/rulings/2026-11-14-s76-model-effort.md D4):
- FI-A3 (Fleet Insights 2026-11-13 FLEET rec 4, RC rec 2): a failed run
  (rc not 0, not a timeout) gets "cause", one of CAUSES (usage-limit / auth /
  proxy / tool-crash / other), read by classify_cause() from the child's
  stderr and its result text; a 5-hour or 7-day limit classify_limit()
  confirmed is usage-limit. "error" now reads "<cause>; rc <n>" plus, when
  there is one, "; <detail>" (the v27 stderr tail, else the first line of
  the result text), so the cause comes first and rc stays the second field.
- MF-4 (ruling D5): agent_pin_warnings(root) and `fleet_headless.py agents
  [--root R]` WARN (exit 0, never a conformance problem) for each
  .claude/agents/*.md without a `model:` alias or an `effort:` key. MAIN's
  drift prints the same lines; the adoption ANSWER quotes them.
- KIT-USAGE-RESET-MS lives in fleet_lanes.usage_pct (reset_s()).

v32 (operator order 2026-11-16):
- KIT-BOARD-OPT-IN: FLEET-COMMON 18 and fleet_board.py - the status board
  renders only in a tree whose ops/status_board.json holds "opt_in": true;
  elsewhere render / calls is a silent no-op (rc 0, no output, no files).
- KIT-ID-GUARD (survey 2026-11-16): FLEET-COMMON 17 server side -
  fleet_identity.py ci-check and the vendored workflow fleet_identity_guard.yml
  (a required check); Dependabot PRs are re-applied locally, never merged.

v35 (ROLLOUT-MEM-ADMIT + LW FIX 2042; MAIN ruling 2026-12-03-rollout-mem-admit):
- KITROLL-RESPONDER-RACE: spawn refuses (code "rollout-claim") an inbox /
  triage / order run on a note tonight's kit rollout has claimed for this
  tree (machine dir %LOCALAPPDATA%\\fleet\\rollout\\claims\\<CODE>.json, never in
  a tree; fleet_inbox.rollout_claim_live). The adoption run (build) is exempt.
- fleet_suite_gate: deadline-aware wait (--deadline / FLEET_SUITE_DEADLINE),
  a durations row for every refusal, need / free / reserved and per-holder
  need vs now in the wait line, free_commit_mb on every row.
- fleet_inbox (GT-CLASSIFY-DEFECT): hop() reads `HOP: <n>` anywhere on a line.

v36 (KIT-QUIET-WINDOW, ruling 2026-12-04-w49-ss-quiet-window; Fleet Insights W49):
- spawn refuses (code "quiet-window") a NEW kind build run while
  ~/.fleet/quiet_window.json {"owner","start","end","reason"} is active
  (quiet_window / check_quiet_window): owner on lanes.json
  quiet_window_owners, at most 3 h, ending by 03:55 local, start at most 24 h
  ahead, at most 3 armed nights per owner per 7 days. Fail open: a bad or
  expired file is no window (logged once). Exempt: other kinds, a FIX note,
  the kit rollout adoption, the owner tree. Refusals: quiet_window_log.jsonl,
  pause row reason quiet, status refused.
- fleet_statusline: BUSYnn at 8 or more live Claude sessions (tokens state busy).

v39 (daily kit train; cumulative over v38):
- KIT-LW-VERIFY-COMMIT: public verify_kit_commit(main_root, commit, files):
  True only when commit is HEAD or an ancestor of MAIN's HEAD and every named
  file is byte-identical to MAIN's <kit dir>/<name> at that commit (files: a
  {name: sha256} map or local file paths). Replaces trees' use of the
  private _git. Fail closed.
- Other kit files: fleet_gitlock unowned-staged kind + sample, fleet_claims
  git config core.hooksPath deny, fleet_checklist `render`, fleet_suite_gate
  exclusive hold budget, fleet_identity tag check, tokens.json GT/TOW slots.

v40 (daily kit train; cumulative over v39; no change in this file but the
version): fleet_identity name-before-address order and nested tags (AL FIX
2026-12-20-1034), fleet_checklist needs-operator row state, fleet_claims
`run --help` passes and a literal --owner message. spawn() already returns
"receipt" (the full result event, since v10) and the usage line's
"session_id" (v33): the structured result LW asked for.

Pure stdlib. No machine path, account id or repo name appears in this file.
"""

import contextlib
import datetime as _dt
import hashlib
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

KIT_VERSION = 40
KIT_PATCH = 0
TMPDIR_ENV = "CLAUDE_CODE_TMPDIR"  # v22: headless child temp root (sidecar)
SCRATCH_ENV = "FLEET_SCRATCH"  # v33 E-ROOT-KIT K2: a headless run's scratch dir (sidecar)
VAR = "CLAUDE_HEADLESS_BASE_URL"
RUNS_CAP = 120
RUNS_CAP_MAX = 500  # v26: ceiling of a machine-config runs_cap entry
WINDOW_S = 86400
STATUS_REL = Path("ops/loop/control/inbox_status.json")
BUDGET_REL = Path("ops/loop/control/headless_budget.json")
USAGE_REL = Path("ops/loop/control/headless_usage.jsonl")
PROGRESS_REL = Path("ops/loop/control/progress")
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
PLACEHOLDER_KEY = "fleet-proxy-placeholder"
STRIP_EXACT = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"}
STRIP_PREFIX = ("CLAUDE_CODE_USE_",)
KEEP_EXACT = {"CLAUDE_CODE_USE_POWERSHELL_TOOL"}
BG_OFF_ENV = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"
ACK_MARKERS = ("INFORMATION", "ACK", "TERMINAL", "CORRECTION-ACCEPTED",
               "POLL-ANSWER", "RECEIVED", "NO-REPLY", "NOREPLY")
NEVER_DAMP = ("ORDER", "FIX", "RULING")
STATES = ("idle", "running", "limit", "halted", "backoff", "refused", "blocked")
PROGRESS_STATES = ("running", "done", "failed", "blocked")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
SOURCES = ("user", "project", "local")
DEFAULT_SOURCES = "project,local"
ARGV_PROMPT_MAX = 30000
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
_SENDER = re.compile(r"(?:^|[-_])(?i:from)-([A-Z]+)-")
_TITLE = re.compile(r"^#+\s*(?i:from)\s+([A-Z]+)\b(?:\s*-\s*([A-Z]+))?")
_CLASS = re.compile(r"(?:^|[-_])(?i:from)-[A-Z]+-([A-Za-z]+)")
_MARK = r"(?:TERMINAL|NO[-_ ]?REPLY)"
_MARKER_LINE = re.compile(r"^(?:CLASS\s+)?" + _MARK + r"(?:\s*[-.,:;/]?\s*" + _MARK +
                          r")*\s*[.!]?$")
_MODEL = re.compile(r"^(?:opus|sonnet|haiku|claude-[a-z0-9][a-z0-9.-]*)(?:\[1m\])?$")
_TOKEN_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_TASK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CHECK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")  # v26: 48 = fleet_checklist.ID_MAX
CHECKLIST_MAX = 20
TASK_MAX = 120  # = fleet_checklist.TASK_MAX (v30 A1)
STATE_MAX = 40  # = fleet_checklist.STATE_MAX
CHECKLIST_MORE_IDS = 10
ABANDON_S = 7200  # v16: a running row silent this long is abandoned
OWNER_ENV = "FLEET_PROGRESS_OWNER"
OWNER_NAMES = ("claude.exe", "claude")
_START_SLACK_S = 2.0
ATOMIC_TRIES = 8
KINDS = ("build", "inbox", "triage", "order", "report", "probe")  # v30 MAIN-4
# MAIN 0915 section 1: the BASIC status task names, the operator's words.
TASKS = ("Idle", "Checking Inbox", "Waiting for Slot", "Running Session",
         "Delivering Notes", "Committing", "Backing Off", "Halted", "Turn Limit Reached")
REFUSED_TASK = "Idle"  # a refused start runs nothing; state "refused" says why
_NOTE_SENDER = re.compile(r"(?:^|[-_])(?i:from)-[A-Z]+-")
_EPOCH = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone(_dt.timedelta(0)))


SLOT_TIMEOUT_CODE = "slot-timeout"  # v21 KIT-ROLLOUT-DEFER: a governor SlotTimeout


class Refused(Exception):
    """A spawn the kit will not start. str() is the logged reason; .code is a
    stable machine-readable class (v14, RSC 1925)."""
    code = "refused"

    def __init__(self, *args, code=None):
        super().__init__(*args)
        if code:
            self.code = code


class Blocked(Refused):
    """v14: a start an OUTSIDE condition stops (proxy down). The status file
    says "blocked", not "refused"; still fail closed, never a fallback."""
    code = "blocked"


class BudgetUnreadable(Refused):
    """The budget file exists but cannot be read or parsed: fail closed."""
    code = "budget-unreadable"


# ---------------------------------------------------------------- proxy URL

def _registry_value():
    """(found, value). found=False only when the user store cannot be opened."""
    try:
        import winreg
    except ImportError:
        return False, None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            try:
                value, _ = winreg.QueryValueEx(key, VAR)
                return True, str(value)
            except FileNotFoundError:
                return True, None
    except OSError:
        return False, None


def base_url(registry=_registry_value, environ=None):
    """The pinned proxy URL, or None. A readable registry WITHOUT the value wins
    over a stale inherited environment copy: that is the fleet kill switch."""
    found, value = registry()
    if found:
        return value or None
    env = os.environ if environ is None else environ
    return env.get(VAR) or None


def _parse_pin(pin):
    if isinstance(pin, (tuple, list)) and len(pin) == 2:
        host, port = str(pin[0]), pin[1]
    else:
        host, _, port = str(pin).rpartition(":")
    host = host.strip("[]")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise Refused("proxy pin has no valid port") from None
    if host not in LOOPBACK or not 0 < port < 65536:
        raise Refused("proxy pin is not a loopback host:port")
    return host, port


def entry_url(entry, url, host, port):
    """v26: the base URL a proxy entry runs on - the variable exactly as set
    for an unpinned entry, else http://<host>:<port>/tc-acct/<uuid> from the
    variable's (already checked) origin."""
    if entry and entry.get("pin"):
        h = f"[{host}]" if ":" in host else host
        return f"http://{h}:{port}{PIN_PATH}{entry['pin']}"
    return url


def check_url(url, pin=None):
    """Raise Refused unless url is plain http to a loopback host:port - and,
    when pin ("host:port" or (host, port)) is given, to exactly that one."""
    if not url:
        raise Refused(VAR + " is unset")
    if any(c in url for c in "@\\ \t\r\n"):
        raise Refused("proxy URL has a forbidden character")
    parts = urlsplit(url)
    if parts.scheme != "http":
        raise Refused("proxy URL is not plain http")
    if parts.hostname not in LOOPBACK:
        raise Refused("proxy URL host is not loopback")
    try:
        port = parts.port
    except ValueError:
        raise Refused("proxy URL port is invalid") from None
    if not port:
        raise Refused("proxy URL has no port")
    if pin is not None and (parts.hostname, port) != _parse_pin(pin):
        raise Refused("proxy URL is not the pinned host:port")
    return parts.hostname, port


def probe(host, port, timeout=2.0, connect=socket.create_connection):
    try:
        connect((host, port), timeout=timeout).close()
    except OSError as exc:
        raise Blocked(f"proxy unreachable: {exc.__class__.__name__}",
                      code="proxy-unreachable") from None


_PY_DIR = str(Path(sys.executable).parent) if sys.executable else ""  # tests patch it
_PSF = "pythonsoftwarefoundation."


def _norm_dir(p):
    return os.path.normcase(str(p).rstrip("\\/") or str(p))


def _python_first(env, pydir=None):
    """v30 (KIT-LW-PROPOSALS-1105 b): PATH with the kit interpreter's dir (and
    its Scripts) first, Python Manager package entries dropped; PATH untouched
    when the interpreter dir is unknown or missing."""
    pydir = _PY_DIR if pydir is None else pydir
    if not pydir or not Path(pydir).is_dir():
        return
    key = next((k for k in env if k.upper() == "PATH"), None)
    if key is None:  # no PATH handed on: nothing to put first, nothing created
        return
    head = [str(pydir)]
    scripts = Path(pydir) / "Scripts"
    if Path(pydir).name.lower() != "scripts" and scripts.is_dir():
        head.append(str(scripts))
    seen = {_norm_dir(h) for h in head}
    rest = []
    for entry in str(env.get(key) or "").split(os.pathsep):
        if not entry or _norm_dir(entry) in seen:
            continue
        if _PSF in entry.lower() and _norm_dir(entry) != _norm_dir(pydir):  # LW 2104
            continue
        seen.add(_norm_dir(entry))
        rest.append(entry)
    env[key] = os.pathsep.join(head + rest)


def child_env(url, bare=False, parent=None, route=None, code=None, python_first=True):
    """The child's environment: provider switches and credentials removed, the
    proxy URL set. CLAUDE_CODE_USE_POWERSHELL_TOOL is a tool switch, not a
    provider switch, and is kept. --bare reads no OAuth, so it gets a
    placeholder key that the proxy replaces with the pinned account.
    v22 (KIT-V22-SIDECAR): with code given and no CLAUDE_CODE_TMPDIR in the
    parent, the child's temp root is <sidecar root>/<CODE>/Temp/claude when
    <sidecar root>/<CODE> exists (fleet_lanes.sidecar_dir); otherwise nothing
    is set (the v21 behaviour, never a failure).
    v30 (KIT-LW-PROPOSALS-1105 b, LW 2104): the kit's interpreter dir first,
    Python Manager package entries dropped (python_first=False leaves PATH as
    the parent's).
    v30 ROUTE-CONFIG-DIR: a proxy route never inherits the parent's
    CLAUDE_CONFIG_DIR (the calling session's account would break the pin); a
    named-config-dir route sets it explicitly to the route's dir."""
    env = dict(os.environ if parent is None else parent)
    for k in list(env):
        if k in KEEP_EXACT:
            continue
        if k in STRIP_EXACT or k.startswith(STRIP_PREFIX) or (
                k.startswith("ANTHROPIC_") and k.endswith("BASE_URL")):
            del env[k]
    if route and route.get("mode") == "single":
        # v19.1 single route: the named main-account config dir, no proxy (every
        # base URL was stripped above).
        env["CLAUDE_CONFIG_DIR"] = route["config_dir"]
    else:
        env.pop("CLAUDE_CONFIG_DIR", None)  # v30 ROUTE-CONFIG-DIR
        env["ANTHROPIC_BASE_URL"] = url
    # v10: SUBAGENT-FIRST guards an operator's interactive main thread; a
    # headless run has no agent_id and no operator, so it is always exempt.
    env["FLEET_SUBAGENT_FIRST"] = "off"
    # KIT-15 (LW 1020 item 7): a -p child exits when its turn ends, killing any
    # background sub-agent it left running; the child runs foreground only.
    env[BG_OFF_ENV] = "1"
    if bare:
        env["ANTHROPIC_API_KEY"] = PLACEHOLDER_KEY
    if code and not env.get(TMPDIR_ENV):
        tmp = None
        with contextlib.suppress(Exception):  # a sidecar problem never blocks a run
            tmp = _lanes().sidecar_dir(code, "Temp")
            if tmp is not None:
                tmp = tmp / "claude"
                tmp.mkdir(parents=True, exist_ok=True)
        if tmp is not None and tmp.is_dir():
            env[TMPDIR_ENV] = str(tmp)
    if code:
        # v33 E-ROOT-KIT K2: TEMP / TMP at <sidecar>/<CODE>/Temp and FLEET_SCRATCH
        # at <sidecar>/<CODE>/Scratch, so a headless run's scratch never lands
        # at a drive root; no sidecar for the code = nothing set (never a failure).
        for kind, names in (("Temp", ("TEMP", "TMP")), ("Scratch", (SCRATCH_ENV,))):
            d = None
            with contextlib.suppress(Exception):
                d = _lanes().sidecar_dir(code, kind)
                if d is not None:
                    d.mkdir(parents=True, exist_ok=True)
            if d is not None and d.is_dir():
                for n in names:
                    env[n] = str(d)
    if python_first:
        _python_first(env)
    return env


# ---------------------------------------------------------------- route (v19.1)
# Ruling docs/rulings/2026-10-18-headless-route.md (MAIN). An EXPLICIT route file,
# read fresh on every spawn; missing or invalid refuses before anything starts. No
# default, no fallback, no automatic mode change. The kit is its only writer.

ROUTE_VERSION = 1
ROUTE_VERSIONS = (1, 2)  # v26 KIT-ROUTE-ACCOUNTS: 2 = an ordered accounts list
ACCOUNTS_MAX = 3  # ruling 2026-10-31 decision 2: a ruled number, never a config value
_PIN_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
                     r"-[0-9a-fA-F]{12}$")
PIN_PATH = "/tc-acct/"
ROUTE_MODES = ("split", "single")
ROUTE_CREDENTIALS = ".credentials.json"
_ROUTE_KEYS = {"split": {"version", "mode"}, "single": {"version", "mode", "config_dir"}}


# V191-ALIAS: the ONE test-only redirect. fleet_test_guard sets it per test so
# every load of this file, under any module name, reads a tmp route. Honoured
# only while pytest runs a test (PYTEST_CURRENT_TEST); production ignores it.
TEST_ROUTE_ENV = "FLEET_TEST_HEADLESS_ROUTE"


def route_path():
    """~/.fleet/headless_route.json - fixed; nothing (CLI, env, config) moves it
    outside a pytest test (see TEST_ROUTE_ENV)."""
    t = os.environ.get(TEST_ROUTE_ENV)
    if t and os.environ.get("PYTEST_CURRENT_TEST"):
        return Path(t)
    return Path.home() / ".fleet" / "headless_route.json"


def _route_invalid(why):
    return Refused("headless route invalid: " + why, code="route-invalid")


def check_route(doc):
    """v26 (ruling 2026-10-31 KIT-ROUTE-ACCOUNTS): a parsed route document ->
    {"version", "accounts": [entry, ...], "armed", "mode", ["config_dir"]},
    else Refused route-invalid. entry = {"via": "proxy"} | {"via": "proxy",
    "pin": <uuid>} | {"via": "config", "config_dir": <abs dir>}. A v1 file is
    read as a list: split = one proxy entry, single = one config entry, a v1
    fallback block = a second entry, armed as written. "mode" / "config_dir"
    describe entry 1 (v19.1 readers). Every entry is validated, used or not;
    no message names a pin or a path."""
    if not isinstance(doc, dict):
        raise _route_invalid("not an object")
    v = doc.get("version")
    if type(v) is not int or v not in ROUTE_VERSIONS:
        raise _route_invalid("version must be 1 or 2")
    if v == 1:
        accounts, armed = _v1_accounts(doc)
    else:
        if set(doc) - {"fallback"} != {"version", "accounts"}:
            raise _route_invalid("keys must be exactly accounts, version (+ optional fallback)")
        armed = False
        if "fallback" in doc:
            fb = doc["fallback"]
            if not isinstance(fb, dict) or set(fb) != {"armed"} or \
                    type(fb.get("armed")) is not bool:
                raise _route_invalid('fallback must be exactly {"armed": true|false}')
            armed = fb["armed"]
        raw = doc["accounts"]
        if not isinstance(raw, list) or not 1 <= len(raw) <= ACCOUNTS_MAX:
            raise _route_invalid(f"accounts must list 1 to {ACCOUNTS_MAX} entries")
        accounts = [_check_entry(e, i) for i, e in enumerate(raw, 1)]
    seen = set()
    for e in accounts:
        key = ("proxy", e.get("pin")) if e["via"] == "proxy" else (
            "config", os.path.normcase(os.path.normpath(e["config_dir"])))
        if key in seen:
            raise _route_invalid("two entries name the same account")
        seen.add(key)
    return _route_doc(v, accounts, armed)


def _route_doc(version, accounts, armed):
    first = accounts[0]
    out = {"version": version, "accounts": accounts, "armed": bool(armed),
           "mode": _mode_of(first)}
    if first["via"] == "config":
        out["config_dir"] = first["config_dir"]
    return out


def _mode_of(entry):
    return "split" if entry["via"] == "proxy" else "single"


def _v1_accounts(doc):
    mode = doc.get("mode")
    if mode not in ROUTE_MODES:
        raise _route_invalid("mode must be split or single")
    if set(doc) - {"fallback"} != _ROUTE_KEYS[mode]:
        raise _route_invalid("keys must be exactly " + ", ".join(sorted(_ROUTE_KEYS[mode]))
                             + " (+ optional fallback)")
    accounts = [_check_primary(doc, mode)]
    armed = False
    if "fallback" in doc:
        fb = _check_fallback(doc["fallback"], mode)
        accounts.append(fb)
        armed = doc["fallback"]["armed"]
    return accounts, armed


def _check_entry(e, i):
    if not isinstance(e, dict):
        raise _route_invalid(f"entry {i} is not an object")
    via = e.get("via")
    if via == "proxy":
        if set(e) == {"via"}:
            return {"via": "proxy"}
        if set(e) != {"via", "pin"}:
            raise _route_invalid(f"entry {i} keys must be via (+ pin)")
        if not isinstance(e["pin"], str) or not _PIN_RE.match(e["pin"]):
            raise _route_invalid(f"entry {i} pin must be an account uuid")
        return {"via": "proxy", "pin": e["pin"].lower()}
    if via == "config":
        if set(e) != {"via", "config_dir"}:
            raise _route_invalid(f"entry {i} keys must be exactly config_dir, via")
        try:
            got = _check_primary({"config_dir": e["config_dir"]}, "single")
        except Refused as exc:
            raise _route_invalid(f"entry {i} " + str(exc).split(": ", 1)[-1]) from None
        return {"via": "config", "config_dir": got["config_dir"]}
    raise _route_invalid(f"entry {i} via must be proxy or config")


def _check_fallback(fb, primary_mode):
    """The v1 fallback block, validated in full whether armed or not; an
    invalid block refuses the whole route. -> the second entry."""
    if not isinstance(fb, dict):
        raise _route_invalid("fallback must be an object")
    if type(fb.get("armed")) is not bool:
        raise _route_invalid("fallback.armed must be true or false")
    m = fb.get("mode")
    if m not in ROUTE_MODES:
        raise _route_invalid("fallback.mode must be split or single")
    if m == primary_mode:
        raise _route_invalid("fallback.mode must be the other route")
    want = {"armed"} | (_ROUTE_KEYS[m] - {"version"})
    if set(fb) != want:
        raise _route_invalid("fallback keys must be exactly " + ", ".join(sorted(want)))
    target = dict(fb, version=1)
    del target["armed"]
    try:
        return _check_primary(target, m)
    except Refused as exc:
        raise _route_invalid("fallback " + str(exc).split(": ", 1)[-1]) from None


def _check_primary(doc, mode):
    """One v1 mode as an entry (static checks only; nothing secret is read)."""
    if mode == "split":
        return {"via": "proxy"}
    cd = doc.get("config_dir")
    if not isinstance(cd, str) or not cd or any(ord(c) > 127 or ord(c) < 32 for c in cd):
        raise _route_invalid("config_dir must be a non-empty ASCII path")
    if not Path(cd).is_absolute():
        raise _route_invalid("config_dir must be absolute")
    if not Path(cd).is_dir():
        raise _route_invalid("config_dir is not an existing directory")
    if not (Path(cd) / ROUTE_CREDENTIALS).is_file():
        raise _route_invalid("config_dir holds no account credentials file")
    return {"via": "config", "config_dir": cd}


def read_route(path=None):
    """The route, read fresh. Missing -> Refused route-missing; anything else
    wrong -> Refused route-invalid."""
    p = route_path() if path is None else Path(path)
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        raise Refused("headless route file missing - run `fleet_headless.py route set`",
                      code="route-missing") from None
    except OSError as exc:
        raise _route_invalid(f"unreadable ({exc.__class__.__name__})") from None
    if any(b > 127 for b in raw) or b"\r" in raw:
        raise _route_invalid("not ASCII + LF")
    try:
        doc = json.loads(raw.decode("ascii"))
    except ValueError:
        raise _route_invalid("not JSON") from None
    return check_route(doc)


def parse_account(spec):
    """`--account` value -> entry: proxy | proxy:<uuid> | config:<abs dir>."""
    s = str(spec or "")
    if s == "proxy":
        return {"via": "proxy"}
    if s.startswith("proxy:"):
        return {"via": "proxy", "pin": s[len("proxy:"):]}
    if s.startswith("config:"):
        return {"via": "config", "config_dir": s[len("config:"):]}
    raise _route_invalid("--account must be proxy, proxy:<uuid> or config:<dir>")


def route_doc_for(accounts, armed):
    """The file document for a list: VERSION 1 whenever v1 can say it (one
    entry, or two of different via with no pin), else version 2 (ruling 7b)."""
    accounts = list(accounts)
    pins = any(e.get("pin") for e in accounts)
    if not pins and len(accounts) == 1:
        e = accounts[0]
        doc = {"version": 1, "mode": _mode_of(e)}
        if e["via"] == "config":
            doc["config_dir"] = e["config_dir"]
        return doc
    if not pins and len(accounts) == 2 and accounts[0]["via"] != accounts[1]["via"]:
        doc = route_doc_for(accounts[:1], False)
        fb = {"armed": bool(armed), "mode": _mode_of(accounts[1])}
        if accounts[1]["via"] == "config":
            fb["config_dir"] = accounts[1]["config_dir"]
        doc["fallback"] = fb
        return doc
    doc = {"version": 2, "accounts": [dict(e) for e in accounts]}
    if armed:
        doc["fallback"] = {"armed": True}
    return doc


ROUTE_WRITE_LOG = "headless_route_writes.jsonl"
_ROUTE_SESSION_ENVS = ("CLAUDE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")


def route_write_log_path(route_file=None):
    """v30 ROUTE-WRITE-LOG: one JSON line per route write attempt, beside the
    route file."""
    return Path(route_path() if route_file is None else route_file).with_name(ROUTE_WRITE_LOG)


def _sha_of(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _route_writer():
    """Who is writing: pid, ppid, argv[0] base name, the first caller outside
    this file (module:function) and the Claude session id when set."""
    caller = None
    here = os.path.normcase(str(Path(__file__).resolve()))
    f = sys._getframe(1)
    while f is not None:
        fn = f.f_code.co_filename
        if os.path.normcase(str(Path(fn).resolve())) != here:
            caller = Path(fn).stem + ":" + f.f_code.co_name
            break
        f = f.f_back
    argv0 = sys.argv[0] if sys.argv and sys.argv[0] else None
    w = {"pid": os.getpid(), "ppid": os.getppid() if hasattr(os, "getppid") else None,
         "argv0": Path(argv0).name if argv0 else None, "caller": caller}
    for k in _ROUTE_SESSION_ENVS:
        if os.environ.get(k):
            w["session"] = os.environ[k][:80]
            break
    return w


def _log_route_write(route_file, verb, armed, outcome, old_sha, new_sha=None, exc=None):
    """Append one ROUTE-WRITE-LOG line; never raises. An exception passed in
    is marked logged so an outer handler does not log it twice."""
    line = {"ts": _iso(_now()), "verb": verb, "armed": bool(armed), "outcome": outcome,
            "old_sha256": old_sha, "new_sha256": new_sha, "writer": _route_writer()}
    if exc is not None:
        line["code"] = getattr(exc, "code", None) or exc.__class__.__name__
        line["error"] = "".join(c if 32 <= ord(c) < 127 else "?" for c in str(exc))[:200]
        with contextlib.suppress(Exception):
            exc.route_write_logged = True
    with contextlib.suppress(Exception):
        p = route_write_log_path(route_file)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="ascii", newline="\n") as fh:
            fh.write(json.dumps(line, sort_keys=True) + "\n")


def log_route_refusal(verb, exc, armed=False, path=None):
    """Log a route write refused before it reached write_accounts (CLI argument
    checks); a no-op when that refusal was already logged."""
    if getattr(exc, "route_write_logged", False):
        return
    p = route_path() if path is None else Path(path)
    _log_route_write(p, verb, armed, "refused", _sha_of(p), exc=exc)


def write_accounts(accounts, armed=False, path=None, verb="route set --account"):
    """v26 `route set --account ...`: validate FIRST, then an atomic ASCII + LF
    write (v1 when expressible). An invalid request raises Refused and leaves
    the file untouched. Any route set ends an active fallback at once.
    v30 ROUTE-WRITE-LOG: every attempt, refused or failed included, is logged."""
    p = route_path() if path is None else Path(path)
    old = _sha_of(p)
    try:
        doc = route_doc_for(accounts, armed)
        check_route(doc)
    except (Refused, TypeError, KeyError, AttributeError, ValueError) as exc:
        _log_route_write(p, verb, armed, "refused", old, exc=exc)
        raise
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(p, json.dumps(doc, sort_keys=True) + "\n", verify=True)
    except BaseException as exc:
        _log_route_write(p, verb, armed, "failed", old, _sha_of(p), exc=exc)
        raise
    _log_route_write(p, verb, armed, "ok", old, _sha_of(p))
    if os.path.lexists(fallback_state_path(p)):
        _end_fallback("route set", p)
    return read_route(p)


def write_route(mode, config_dir=None, path=None, fallback=None, fallback_config_dir=None):
    """v19.1 / v20 `route set split|single`: the same validated v1 write.
    v30 ROUTE-WRITE-LOG: a refusal here is logged too."""
    verb = "route set " + (mode if mode in ROUTE_MODES else "?")
    try:
        accounts = _route_accounts(mode, config_dir, fallback, fallback_config_dir)
    except Refused as exc:
        log_route_refusal(verb, exc, armed=fallback is not None, path=path)
        raise
    return write_accounts(accounts, armed=fallback is not None, path=path, verb=verb)


def _route_accounts(mode, config_dir, fallback, fallback_config_dir):
    if mode not in ROUTE_MODES:
        raise _route_invalid("mode must be split or single")
    if mode == "split" and config_dir is not None:
        raise _route_invalid("split takes no config_dir")
    accounts = [{"via": "proxy"} if mode == "split"
                else {"via": "config", "config_dir": config_dir}]
    if fallback is not None:
        if fallback not in ROUTE_MODES:
            raise _route_invalid("fallback.mode must be split or single")
        if fallback == mode:
            raise _route_invalid("fallback.mode must be the other route")
        if fallback == "split" and fallback_config_dir is not None:
            raise _route_invalid("a split fallback takes no config_dir")
        accounts.append({"via": "proxy"} if fallback == "split"
                        else {"via": "config", "config_dir": fallback_config_dir})
    elif fallback_config_dir is not None:
        raise _route_invalid("fallback config_dir without a fallback")
    for e in accounts:
        if e["via"] == "config" and not isinstance(e["config_dir"], str):
            raise _route_invalid("config_dir must be a non-empty ASCII path")
    return accounts


def describe_accounts(accounts):
    """`1 proxy, 2 config` - positions and via only, never a pin or a dir."""
    return ", ".join(f"{i} {e['via']}" for i, e in enumerate(accounts, 1))


def route_show(path=None):
    """{"mode", "valid", "reason", ...} - positions and via only, never a pin
    or a path. v26: "version", "accounts" (`1 proxy, 2 config`), "armed",
    "entry" (the one the next spawn uses), "exhausted" [{entry, until}];
    "bare": "degraded" when entry 1 is a config entry. The v20 keys stay:
    "fallback" (entry 2's mode), "fallback_active", "fallback_until"."""
    try:
        r = read_route(path)
    except Refused as exc:
        return {"mode": None, "valid": False, "reason": str(exc)[:200], "code": exc.code}
    doc = {"mode": r["mode"], "valid": True, "reason": None}
    if r["mode"] == "single":
        doc["bare"] = "degraded"
    if r["version"] == 2 or len(r["accounts"]) > 1:
        doc["version"] = r["version"]
        doc["accounts"] = describe_accounts(r["accounts"])
        doc["armed"] = r["armed"]
    if r["armed"] and len(r["accounts"]) > 1:
        doc["fallback"] = _mode_of(r["accounts"][1])
        doc["fallback_active"], doc["fallback_until"] = False, None
        try:
            st = _read_fallback_state(fallback_state_path(path))
        except Refused:
            st = None
        now = _now()
        live = [x for x in (st or []) if x["until"] > now and x["entry"] <= len(r["accounts"])]
        doc["exhausted"] = [{"entry": x["entry"], "until": _iso(x["until"])} for x in live]
        used = _first_free(len(r["accounts"]), live)
        doc["entry"] = used
        if used != 1 and live:
            doc["fallback_active"] = True
            doc["fallback_until"] = _iso(min(x["until"] for x in live if x["entry"] < (used or 99)))
    return doc


# ---------------------------------------------------------------- fallback (v20, v26)
# Rulings MAIN docs/rulings/2026-10-18-acct-fallback.md and (v26, along the
# list) 2026-10-31-kit-route-accounts.md. ARMED only by the route file; the ONE
# trigger is a confirmed 7-day usage-limit refusal of the entry in use with a
# parsed reset; the run that hit it ends ("limit", no in-run retry) and the
# NEXT spawns use the next listed entry not exhausted; an entry is returned to
# only at its own reset; all exhausted = halt until the earliest reset; never
# past the end of the list. No usage percentage is read anywhere. Every
# exhaust, return, halt and end writes one ledger line (positions only).

FALLBACK_STATE = "headless_fallback.json"
FALLBACK_LEDGER = "headless_fallback.jsonl"
_STATE_KEYS = {"since", "until", "from", "to"}
LIMIT_LINE_MAX = 240
WEEK_S = 7 * 86400
_now = time.time  # the one clock of the fallback code; tests patch it
_LIMIT_HIT = re.compile(
    r"\blimit\s+(?:(?:has|have)\s+been\s+|was\s+|is\s+)?(?:reached|hit|exceeded)\b"
    r"|\b(?:reached|hit|exceeded)\s+(?:your|the)\s+(?:[\w-]+\s+){0,2}limit\b", re.IGNORECASE)
_WIN_7D = re.compile(r"\b(?:weekly|7-day|seven-day|7 day)\b", re.IGNORECASE)
_WIN_5H = re.compile(r"\b(?:5-hour|five-hour|5 hour|session)\b", re.IGNORECASE)
_WIN_MODEL = re.compile(r"\b(?:opus|sonnet|haiku)\b", re.IGNORECASE)
_NOT_LIMIT = re.compile(r"proxy|invalid_grant|unauthori[sz]ed|authenticat|\b40[134]\b"
                        r"|unknown pin|econn|network|timed? ?out", re.IGNORECASE)
_EPOCH_RESET = re.compile(r"\|\s*(\d{10})\b")
_ISO_RESET = re.compile(r"\b(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?"
                        r"(?:Z|[+-]\d{2}:?\d{2})?)")
_HUMAN_RESET = re.compile(
    r"\bresets?\s+(?:on\s+)?(?:(?P<mon>[A-Za-z]{3,9})\.?\s+(?P<day>\d{1,2})"
    r"(?:st|nd|rd|th)?,?\s+(?:at\s+)?)?(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>[ap]m)\b"
    r"(?:\s*\((?P<tz>[^)]{1,40})\))?", re.IGNORECASE)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def fallback_state_path(route_file=None):
    """The kit-owned state file beside the route file (no path or account id
    inside it)."""
    return Path(route_path() if route_file is None else route_file).with_name(FALLBACK_STATE)


def fallback_ledger_path(route_file=None):
    """One JSON line per fallback start / halt / end, beside the route file."""
    return Path(route_path() if route_file is None else route_file).with_name(FALLBACK_LEDGER)


def _ledger(event, route_file=None, **fields):
    line = dict({"ts": _iso(_now()), "event": event}, **fields)
    p = fallback_ledger_path(route_file)
    with contextlib.suppress(OSError):
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="ascii", newline="\n") as fh:
            fh.write(json.dumps(line, sort_keys=True) + "\n")


def _epoch_of(value):
    d = _dt.datetime.fromisoformat(value)
    if d.tzinfo is None:
        d = d.astimezone()
    return d.timestamp()


def _read_fallback_state(path=None):
    """v26: the exhausted entries [{"entry", "since", "until"}] (epoch times),
    None when absent; an unreadable or malformed file refuses (route-invalid,
    fail closed). A v20 file {"from", "to", "since", "until"[, "halt_until"]}
    is read as entry 1 exhausted until "until" (and entry 2 until
    "halt_until")."""
    p = fallback_state_path() if path is None else Path(path)
    if not os.path.lexists(p):
        return None
    try:
        doc = json.loads(p.read_text(encoding="ascii"))
        bad = not isinstance(doc, dict)
        if bad:
            raise ValueError("doc")
        if set(doc) == {"exhausted"}:
            rows = doc["exhausted"]
            if not isinstance(rows, list):
                raise ValueError("rows")
            out = []
            for x in rows:
                if not isinstance(x, dict) or set(x) != {"entry", "since", "until"} or \
                        type(x["entry"]) is not int or not 1 <= x["entry"] <= ACCOUNTS_MAX:
                    raise ValueError("row")
                out.append({"entry": x["entry"], "since": _epoch_of(x["since"]),
                            "until": _epoch_of(x["until"])})
            return out
        if not _STATE_KEYS <= set(doc) <= _STATE_KEYS | {"halt_until"}:
            raise ValueError("keys")
        if doc["from"] not in ROUTE_MODES or doc["to"] not in ROUTE_MODES:
            raise ValueError("modes")
        since = _epoch_of(doc["since"])
        out = [{"entry": 1, "since": since, "until": _epoch_of(doc["until"])}]
        if "halt_until" in doc:
            out.append({"entry": 2, "since": since, "until": _epoch_of(doc["halt_until"])})
        return out
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        raise _route_invalid("fallback state unreadable - `route set` or delete it") from None


def _write_fallback_state(rows, route_file=None):
    rows = sorted(rows, key=lambda r: r["entry"])
    doc = {"exhausted": [{"entry": x["entry"], "since": _iso(x["since"]),
                          "until": _iso(x["until"])} for x in rows]}
    _atomic_write(fallback_state_path(route_file), json.dumps(doc, sort_keys=True) + "\n",
                  verify=True)


def _end_fallback(reason, route_file=None):
    p = fallback_state_path(route_file)
    with contextlib.suppress(OSError, Refused):
        if _read_fallback_state(p) is not None:
            _ledger("end", route_file, reason=reason)
    with contextlib.suppress(FileNotFoundError):
        p.unlink()


def _first_free(n, rows):
    """The first entry position 1..n not exhausted in rows, else None."""
    gone = {x["entry"] for x in rows or ()}
    return next((i for i in range(1, n + 1) if i not in gone), None)


def entry_view(route, index):
    """The run-time view of one entry: {"mode", "via", "entry", ["pin"],
    ["config_dir"]} - "mode" split for proxy, single for config."""
    e = route["accounts"][index - 1]
    out = {"mode": _mode_of(e), "via": e["via"], "entry": index}
    if e.get("pin"):
        out["pin"] = e["pin"]
    if e["via"] == "config":
        out["config_dir"] = e["config_dir"]
    return out


def exhaust_entry(route, index, until, route_file=None, source=None):
    """Mark entry `index` exhausted until `until` (epoch): one `exhaust`
    ledger line, and one `halt` line when no entry is left. source (v30):
    "proxy-status" when the proxy probe confirmed it; else no key."""
    rows = [x for x in (_read_fallback_state(fallback_state_path(route_file)) or [])
            if x["entry"] != index]
    rows.append({"entry": index, "since": _now(), "until": float(until)})
    _write_fallback_state(rows, route_file)
    extra = {"source": source} if source else {}
    _ledger("exhaust", route_file, entry=index, until=_iso(until), **extra)
    if _first_free(len(route["accounts"]), rows) is None:
        _ledger("halt", route_file, until=_iso(min(x["until"] for x in rows)))
    return rows


def start_fallback(route, until, route_file=None):
    """v20 name: entry 1 exhausted until `until` - the next spawns move on."""
    if not route.get("armed") or len(route.get("accounts") or ()) < 2:
        raise Refused("no armed fallback in the route", code="route-invalid")
    return exhaust_entry(route, 1, until, route_file)


def as_accounts(route):
    """A route dict in the v26 shape. A v19.1/v20-shaped dict ({"mode",
    ["config_dir"], ["fallback": {"mode", ...}]}, e.g. from a test or an older
    caller's route_source) is mapped the same way a v1 file is read."""
    if "accounts" in route:
        return route
    acc = [{"via": "proxy"} if route["mode"] == "split"
           else {"via": "config", "config_dir": route["config_dir"]}]
    fb = route.get("fallback")
    if fb:
        acc.append({"via": "proxy"} if fb["mode"] == "split"
                   else {"via": "config", "config_dir": fb["config_dir"]})
    return _route_doc(1, acc, bool(fb))


def effective_route(route, route_file=None):
    """(entry view to run on, falling_back), the state read fresh. Disarmed:
    always entry 1 (a leftover state ends). Armed: the first entry, in list
    order, not exhausted; an entry whose reset passed is returned to (one
    `return` line); every entry exhausted refuses "fallback-halted" until the
    earliest reset. Never past the end of the list."""
    route = as_accounts(route)
    p = fallback_state_path(route_file)
    n = len(route["accounts"])
    if not os.path.lexists(p):
        return entry_view(route, 1), False
    if not route.get("armed") or n < 2:
        _end_fallback("disarmed", route_file)
        return entry_view(route, 1), False
    rows = _read_fallback_state(p)
    if any(x["entry"] > n for x in rows):
        _end_fallback("route changed", route_file)
        return entry_view(route, 1), False
    now = _now()
    live = [x for x in rows if x["until"] > now]
    for x in rows:
        if x not in live:
            _ledger("return", route_file, entry=x["entry"])
    if not live:
        _end_fallback("reset", route_file)
        return entry_view(route, 1), False
    if len(live) != len(rows):
        _write_fallback_state(live, route_file)
    use = _first_free(n, live)
    if use is None:
        raise Refused("usage limit on every listed account - halted until "
                      + str(_iso(min(x["until"] for x in live))), code="fallback-halted")
    return entry_view(route, use), use != 1


def _zone(name):
    """None = local time; False = a zone the kit cannot resolve (no reset)."""
    if name is None:
        return None
    n = name.strip()
    if n.upper() in ("UTC", "GMT", "Z"):
        return _dt.UTC
    try:
        import zoneinfo
        return zoneinfo.ZoneInfo(n)
    except (ImportError, KeyError, ValueError, OSError):  # unknown zone / no tz database
        return False


def _parse_reset(line, now):
    m = _EPOCH_RESET.search(line)
    if m:
        return float(m.group(1))
    m = _ISO_RESET.search(line)
    if m:
        try:
            return _epoch_of(m.group(1))
        except ValueError:
            return None
    m = _HUMAN_RESET.search(line)
    if not m:
        return None
    tz = _zone(m.group("tz"))
    if tz is False:
        return None
    h, mi = int(m.group("h")), int(m.group("m") or 0)
    if not 1 <= h <= 12 or mi > 59:
        return None
    h = h % 12 + (12 if m.group("ap").lower() == "pm" else 0)
    base = (_dt.datetime.fromtimestamp(now, tz) if tz
            else _dt.datetime.fromtimestamp(now).astimezone())
    if m.group("mon"):
        mon = m.group("mon")[:3].lower()
        if mon not in _MONTHS:
            return None
        for year in (base.year, base.year + 1):
            try:
                cand = base.replace(year=year, month=_MONTHS.index(mon) + 1,
                                    day=int(m.group("day")), hour=h, minute=mi, second=0,
                                    microsecond=0)
            except ValueError:
                return None
            if cand.timestamp() > now - 86400:
                return cand.timestamp()
        return None
    cand = base.replace(hour=h, minute=mi, second=0, microsecond=0)
    if cand.timestamp() <= now:
        cand = cand + _dt.timedelta(days=1)
    return cand.timestamp()


def classify_limit(text, now=None):
    """A failed run's own message -> None (no usage-limit refusal seen) or
    {"window": "7d" | "5h" | None, "until": epoch | None}. window None = a
    limit whose window the kit cannot tell (never a trigger). Only a short line
    saying a limit was REACHED counts - a percentage or a warning never does; a
    line naming a proxy / auth / network cause, or a model-scoped weekly limit
    (Opus ...), is window None; "until" is kept only inside (now, now + 7 d]."""
    now = _now() if now is None else now
    found = None
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or len(line) > LIMIT_LINE_MAX or not _LIMIT_HIT.search(line):
            continue
        w7, w5 = bool(_WIN_7D.search(line)), bool(_WIN_5H.search(line))
        window = "7d" if w7 and not w5 else "5h" if w5 and not w7 else None
        if _NOT_LIMIT.search(line) or (window == "7d" and _WIN_MODEL.search(line)):
            window = None
        until = _parse_reset(line, now)
        if until is not None and not now < until <= now + WEEK_S + 3600:
            until = None
        c = {"window": window, "until": until}
        if found is None or (c["window"] == "7d" and found["window"] != "7d"):
            found = c
    return found


def _limit_after_run(route, falling_back, cls, route_file=None, entry=None):
    """After a run whose own message classify_limit() read as a limit: only an
    ARMED route with more than one entry, a 7-day window and a parsed reset
    marks the entry in use exhausted until that reset (v26: along the list;
    the next spawn moves to the next listed entry, or halts at the end). A
    5-hour, unknown-window or reset-less limit keeps the entry."""
    if not route or not route.get("armed") or len(route.get("accounts") or ()) < 2:
        return
    if cls.get("window") == "7d" and cls.get("until"):
        exhaust_entry(route, entry or (2 if falling_back else 1), cls["until"], route_file,
                      source=cls.get("source"))


# ---------------------------------------------------------------- proxy probe (v30)
# Ruling docs/rulings/2026-11-08-route-fallback-proxy-limit.md C1-C11. A pinned
# proxy entry never shows the child the upstream 7-day message: the proxy
# answers its own 429 below. Only that exact text opens this probe, and only
# the proxy's own quota record, cross-checked live, can confirm the 7-day
# refusal. Every miss is a named reason and no move. Nothing read here (pin,
# uuids, names) is ever written, logged or raised.

PROXY_PIN_UNAVAILABLE = ("Pinned account is unavailable (rate-limited, errored, "
                         "or already tried)")
PROXY_STATUS_PATH = "/teamclaude/status"
PROXY_STATUS_TIMEOUT = 2.0
PROXY_STATUS_MAX_BYTES = 4 * 1024 * 1024
PROXY_STATE_MAX_AGE = 150  # s; the proxy saves every 60 s
PROBE_REASONS = ("not-armed", "unpinned", "not-loopback", "status-unreachable",
                 "status-bad", "state-missing", "state-stale", "state-bad",
                 "pin-unmatched", "pin-ambiguous", "not-exhausted",
                 "reset-out-of-range", "live-mismatch")


def proxy_text_seen(text):
    """C2: the proxy's exact pinned-unavailable text (case-sensitive) on a
    line no longer than LIMIT_LINE_MAX."""
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if line and len(line) <= LIMIT_LINE_MAX and PROXY_PIN_UNAVAILABLE in line:
            return True
    return False


def proxy_state_path():
    """C4: the proxy's state file, by its own rule: TEAMCLAUDE_CONFIG, else
    $XDG_CONFIG_HOME/teamclaude.json, else ~/.config/teamclaude.json; ".json"
    becomes ".state.json", any other name gains ".state"."""
    cfg = os.environ.get("TEAMCLAUDE_CONFIG")
    if not cfg:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        cfg = str(Path(base) / "teamclaude.json")
    return Path(cfg[:-len(".json")] + ".state.json" if cfg.endswith(".json")
                else cfg + ".state")


def _proxy_fetch(host, port, timeout=PROXY_STATUS_TIMEOUT):
    """C3: one GET of the status endpoint; (http status, body bytes). No
    redirect is followed (http.client never follows one). Tests patch this."""
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", PROXY_STATUS_PATH, headers={"Accept": "application/json"})
        resp = conn.getresponse()
        return resp.status, resp.read(PROXY_STATUS_MAX_BYTES + 1)
    finally:
        conn.close()


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _url_pin(url):
    """C1: the pin of an effective base URL path /tc-acct/<pin>, else None."""
    try:
        path = urlsplit(str(url or "")).path
    except ValueError:
        return None
    if not path.startswith(PIN_PATH):
        return None
    pin = unquote(path[len(PIN_PATH):]).strip("/")
    return pin or None


def _match_pin(pin, rows):
    """C5: (row, None) for exactly one row, else (None, reason). Uuid forms
    only, case-folded, in the proxy's order acct/org, acct, org."""
    want = pin.casefold()

    def qualified(r):
        a, o = r.get("accountUuid"), r.get("orgUuid")
        return f"{a}/{o}" if isinstance(a, str) and a and isinstance(o, str) and o else None

    for form in (qualified, lambda r: r.get("accountUuid"), lambda r: r.get("orgUuid")):
        hits = [r for r in rows
                if isinstance(form(r), str) and form(r) and form(r).casefold() == want]
        if len(hits) > 1:
            return None, "pin-ambiguous"
        if hits:
            return hits[0], None
    return None, "pin-unmatched"


def _rejected_7d(q, now=None):
    """C6 on one quota dict: None when exhausted, else the miss reason."""
    if not isinstance(q, dict):
        return "not-exhausted"
    u7 = q.get("unified7d")
    if not (_num(u7) and u7 >= 1.0 and q.get("unifiedStatus") == "rejected"):
        return "not-exhausted"
    reset = q.get("unified7dReset")
    if not _num(reset):
        return "reset-out-of-range"
    if now is not None and not now < reset / 1000 <= now + WEEK_S + 3600:
        return "reset-out-of-range"
    return None


def proxy_probe(route, entry, url, now=None):
    """C1-C8: (cls, None) on a confirmed proxy-masked 7-day refusal, cls =
    {"window": "7d", "until": epoch, "source": "proxy-status"}; else (None,
    reason in PROBE_REASONS). Called only after C2 (proxy_text_seen) held.
    Every I/O failure is a reason, never an exception or a message."""
    now = _now() if now is None else now
    if not route or not route.get("armed") or len(route.get("accounts") or ()) < 2:
        return None, "not-armed"
    if not isinstance(entry, dict) or entry.get("via") != "proxy":
        return None, "unpinned"
    pin = _url_pin(url)
    if not pin:
        return None, "unpinned"
    try:
        parts = urlsplit(str(url))
        host, port = parts.hostname, parts.port
    except ValueError:
        return None, "not-loopback"
    if host not in LOOPBACK or not port:
        return None, "not-loopback"
    try:
        code, body = _proxy_fetch(host, port, PROXY_STATUS_TIMEOUT)
    except Exception:  # noqa: BLE001 - any failure to reach it is one reason
        return None, "status-unreachable"
    try:
        if code != 200 or len(body) > PROXY_STATUS_MAX_BYTES:
            return None, "status-bad"
        live = json.loads(body.decode("utf-8"))
        accounts = live.get("accounts") if isinstance(live, dict) else None
        if not isinstance(accounts, list):
            return None, "status-bad"
    except Exception:  # noqa: BLE001
        return None, "status-bad"
    sp = proxy_state_path()
    try:
        st = sp.stat()
    except OSError:
        return None, "state-missing"
    if now - st.st_mtime > PROXY_STATE_MAX_AGE:
        return None, "state-stale"
    try:
        doc = json.loads(sp.read_text(encoding="utf-8"))
    except OSError:
        return None, "state-missing"
    except Exception:  # noqa: BLE001
        return None, "state-bad"
    rows = doc.get("quota") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return None, "state-bad"
    row, why = _match_pin(pin, rows)
    if row is None:
        return None, why
    q = row.get("quota")
    why = _rejected_7d(q, now)
    if why:
        return None, why
    reset = q["unified7dReset"]
    for acc in accounts:
        if not isinstance(acc, dict) or acc.get("disabled") is not False:
            continue
        if acc.get("status") == "error":
            continue
        lq = acc.get("quota")
        if _rejected_7d(lq) is None and lq.get("unified7dReset") == reset:
            return {"window": "7d", "until": reset / 1000, "source": "proxy-status"}, None
    return None, "live-mismatch"


# ---------------------------------------------------------------- note rules

def _base(name):
    return Path(str(name or "")).name


def _tokens(text):
    return [t for t in re.split(r"[^A-Z0-9]+", text.upper()) if t]


def _has_marker(tokens, marker):
    joined = "-" + "-".join(tokens) + "-"
    return "-" + marker + "-" in joined


def _title(head):
    for line in (head or "").splitlines():
        if line.strip():
            return _TITLE.match(line.strip())
    return None


def note_sender(name, head=""):
    """Sender code from the name (`...-from-XX-...` or `from-XX-...`), else from
    the title line (`# From XX - ...`), else None."""
    m = _SENDER.search(_base(name))
    if m:
        return m.group(1)
    t = _title(head)
    return t.group(1) if t else None


def note_class(name, head=""):
    """The word after the sender (ORDER, FIX, ANSWER, ...), upper-cased, or None."""
    m = _CLASS.search(_base(name))
    if m:
        return m.group(1).upper()
    t = _title(head)
    return t.group(2).upper() if t and t.group(2) else None


def _never_damped(name, head):
    cls = note_class(name, head)
    t = _title(head)
    title_cls = t.group(2).upper() if t and t.group(2) else None
    return cls in NEVER_DAMP or title_cls in NEVER_DAMP


def _marked_terminal(name, head):
    tokens = _tokens(_base(name))
    if "TERMINAL" in tokens or "NOREPLY" in tokens or _has_marker(tokens, "NO-REPLY"):
        return True
    for line in (head or "").splitlines():
        if line.lstrip().startswith(">"):
            continue  # a quoted marker belongs to the quoted note, not this one
        text = line.strip().lstrip("#*- \t").rstrip("* \t").upper()
        if text and _MARKER_LINE.match(text):
            return True
    return False


def should_skip(name, own_code, head=""):
    """'self', 'terminal' or None. head = the note's first few hundred chars.
    Terminal means a whole TERMINAL / NOREPLY / NO-REPLY token in the name or a
    line that is only such a marker; a body sentence that mentions the rule is
    not a marker. ORDER, FIX and RULING notes are never damped."""
    if note_sender(name, head) == own_code:
        return "self"
    if _never_damped(name, head):
        return None
    return "terminal" if _marked_terminal(name, head) else None


def pick_effort(name, effort=None):
    """Explicit effort (low|medium|high) wins; else low for acknowledgement
    tokens (whole tokens only - TRACK and BACKOFF are not ACK), medium otherwise,
    and never low for ORDER / FIX / RULING."""
    if effort is not None:
        if effort not in EFFORTS:
            raise Refused(f"effort {effort!r} not in {EFFORTS}")
        return effort
    if note_class(name) in NEVER_DAMP:
        return "medium"
    tokens = _tokens(_base(name))
    return "low" if any(_has_marker(tokens, m) for m in ACK_MARKERS) else "medium"


def pick_model(writes_code, model=None):
    """Explicit model alias or exact id wins; else opus for code, sonnet otherwise."""
    if model is not None:
        if not isinstance(model, str) or not _MODEL.match(model):
            raise Refused(f"model {model!r} is not an alias or a claude-* id")
        return model
    return "opus" if writes_code else "sonnet"


# ---------------------------------------------------------------- argv

def _norm(path):
    return os.path.normcase(os.path.realpath(path))


def _find_on_path(name, environ=None, cwd=None):
    """Like shutil.which, but never answers from the working directory: empty,
    relative and cwd-equal PATH entries are skipped."""
    env = os.environ if environ is None else environ
    here = _norm(cwd or Path.cwd())
    exts = [""]
    if sys.platform == "win32":
        exts = [e for e in env.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
    for entry in env.get("PATH", "").split(os.pathsep):
        d = entry.strip().strip('"')
        if not d or not Path(d).is_absolute() or _norm(d) == here:
            continue
        for ext in exts:
            p = Path(d) / (name + ext)
            if p.is_file() and (sys.platform == "win32" or os.access(p, os.X_OK)):
                return str(p)
    return None


def claude_exe(which=None, environ=None, cwd=None):
    """The real claude executable, never one in the working directory. The npm
    shim claude.CMD would run under cmd.exe; prefer the binary it wraps so no
    console host is involved."""
    path = which("claude") if which else _find_on_path("claude", environ, cwd)
    if not path:
        raise Refused("claude not found on PATH (working directory excluded)")
    if not Path(path).is_absolute() or _norm(Path(path).parent) == _norm(cwd or Path.cwd()):
        raise Refused("claude resolved from the working directory")
    if path.lower().endswith(".cmd"):
        real = (Path(path).parent / "node_modules" / "@anthropic-ai" /
                "claude-code" / "bin" / "claude.exe")
        if real.exists():
            return str(real)
    return path


def _check_sources(sources):
    parts = [s.strip() for s in str(sources or "").split(",")]
    if not parts or any(p not in SOURCES for p in parts) or len(set(parts)) != len(parts):
        raise Refused(f"setting sources {sources!r} not a subset of {SOURCES}")
    return ",".join(parts)


def _flag(arg):
    return str(arg).split("=", 1)[0].lower()


def build_argv(exe, prompt, model, effort, bare=False, rules_file=None,
               extra=(), stdin=False, persist=False, setting_sources=DEFAULT_SOURCES,
               output_format="json", session_id=None, resume=None):
    argv = [exe, "-p"]
    if not stdin:
        argv.append(prompt)
    argv += ["--output-format", output_format]
    if output_format == "stream-json":
        argv.append("--verbose")
    resuming = any(_flag(a) in ("--session-id", "--resume", "--continue") for a in extra)
    if not (persist or session_id or resume or resuming):
        argv.append("--no-session-persistence")
    for flag, value in (("--session-id", session_id), ("--resume", resume)):
        if value is not None:
            if not _TOKEN_ID.match(str(value)):
                raise Refused(f"{flag} value is not a plain id")
            argv += [flag, str(value)]
    argv += ["--model", model, "--effort", effort]
    if bare:
        argv.append("--bare")
        if rules_file:
            argv += ["--append-system-prompt-file", str(rules_file)]
    else:
        argv += ["--strict-mcp-config", "--setting-sources", _check_sources(setting_sources)]
    return argv + list(extra)


def check_door(bare=False, extra=(), floors_in_hooks=False):
    """Refuse what must never reach the CLI: any fallback flag, ever; --bare
    smuggled through extra (use bare=); --bare when floors live in hooks."""
    flags = [_flag(a) for a in extra]
    if any("fallback" in f for f in flags):
        raise Refused("fallback flags are refused - fail closed, no fallback ever")
    if "--bare" in flags:
        raise Refused("--bare goes through bare=, not extra")
    if bare and floors_in_hooks:
        raise Refused("--bare refused: this tree's floors live in hooks, which --bare skips")


# ---------------------------------------------------------------- drive permissions

DRIVE_ALLOW_TOOLS = ("Read", "Grep", "Glob", "Edit", "Write", "MultiEdit", "TodoWrite",
                     "ToolSearch")
_DRIVE_PATH = re.compile(r"^(?:([A-Za-z]):[\\/]|/([A-Za-z])(?:/|$))(.*)$", re.DOTALL)


def _unique(items):
    out = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def python_spellings(exe):
    """v30 (DRIVE-ALLOW-LIST, ruling 2026-11-08-sweep2-candidates item 3): every
    spelling of one interpreter path a drive's shell may write as its first
    word. A drive-letter path in any form (backslash, forward or msys /c/...)
    gives [backslash form, forward form, msys /x/... form] - the drive
    letter as given for the first two (upper-cased from the msys form), lower-
    case in the msys form; a POSIX path gives [exe]. Pure string work."""
    exe = str(exe)
    m = _DRIVE_PATH.match(exe)
    if not m:
        return [exe]
    drive = m.group(1) or m.group(2).upper()
    rest = m.group(3).replace("\\", "/")
    return _unique([f"{drive}:\\" + rest.replace("/", "\\"), f"{drive}:/{rest}",
                    f"/{drive.lower()}/{rest}"])


def drive_permissions(python_exe, allow_tools=DRIVE_ALLOW_TOOLS, allow_cmds=(), deny_cmds=(),
                      deny_words=(), bare_names=("python", "python3", "py"),
                      shells=("Bash", "PowerShell")):
    """v30 (DRIVE-ALLOW-LIST): the acceptEdits extra arguments of a drive from
    ONE interpreter path: ("--permission-mode", "acceptEdits", "--allowedTools",
    <list>, "--disallowedTools", <list>). Bash's interpreter first words are the
    forward and msys spellings plus bare_names; PowerShell's the backslash and
    forward spellings plus bare_names. Allow: allow_tools, then per shell
    Shell(<first>:*) and Shell(<cmd>:*) per allow_cmds entry. Deny: per shell
    Shell(<cmd>:*) per deny_cmds entry, and per deny word w Shell(<first> *w*)
    for every first word plus the full-path catch-all Shell(*w*). Order stable,
    duplicates dropped; a non-ASCII entry or one with a comma raises ValueError."""
    sp = python_spellings(python_exe)
    win = len(sp) == 3

    def firsts(shell):
        forms = ([sp[1], sp[2]] if shell == "Bash" else [sp[0], sp[1]]) if win else list(sp)
        return _unique([*forms, *bare_names])

    allow, deny = list(allow_tools), []
    for shell in shells:
        allow += [f"{shell}({f}:*)" for f in firsts(shell)]
        allow += [f"{shell}({c}:*)" for c in allow_cmds]
    for shell in shells:
        deny += [f"{shell}({c}:*)" for c in deny_cmds]
        for w in deny_words:
            deny += [f"{shell}({f} *{w}*)" for f in firsts(shell)]
            deny.append(f"{shell}(*{w}*)")
    allow, deny = _unique(allow), _unique(deny)
    for entry in allow + deny:
        if "," in entry:
            raise ValueError(f"permission entry {entry!r} contains a comma")
        if not entry.isascii():
            raise ValueError(f"permission entry {entry!r} is not ASCII")
    return ("--permission-mode", "acceptEdits", "--allowedTools", ",".join(allow),
            "--disallowedTools", ",".join(deny))


# ---------------------------------------------------------------- budget

def _try_os_lock(fd):
    """Non-blocking exclusive lock on byte 0 of fd. True = held."""
    try:
        if sys.platform == "win32":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _os_unlock(fd):
    with contextlib.suppress(OSError):
        if sys.platform == "win32":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)


HANDOFF_SUFFIX = "-NEXT-SESSION.txt"


def _budget_root(path):
    """v30: the tree root of a budget file at <root>/BUDGET_REL, else None."""
    path, rel = Path(path), BUDGET_REL.parts
    return path.parents[len(rel) - 1] if path.parts[-len(rel):] == rel else None


def _budget_tree_code(path):
    """v30: the tree code of a budget file at <root>/BUDGET_REL, from the one
    <CODE>-NEXT-SESSION.txt at that root; None for any other path or count."""
    root = _budget_root(path)
    if root is None:
        return None
    names = [p.name for p in root.iterdir() if p.name.endswith(HANDOFF_SUFFIX)]
    return names[0][:-len(HANDOFF_SUFFIX)] if len(names) == 1 else None


def _machine_cap(path):
    """v30 RUNCAP-500: the machine cap for a bare RunBudget(path), else
    RUNS_CAP. Never raises, never above RUNS_CAP_MAX."""
    with contextlib.suppress(Exception):  # a config problem keeps the default
        code = _budget_tree_code(path)
        if code:
            cap = int(_lanes().runs_cap(code))
            if 1 <= cap <= RUNS_CAP_MAX:
                return cap
    return RUNS_CAP


class RunBudget:
    """Runs started per rolling window, persisted as epoch seconds. A missing
    file is zero runs; a file that exists but cannot be read or parsed REFUSES
    every start until a person repairs or removes it (fail closed). Starts are
    counted under an exclusive lock file next to the budget file.
    v30: cap None = the machine cap (_machine_cap); an explicit cap wins, at
    most RUNS_CAP_MAX."""

    def __init__(self, path, cap=None, window=WINDOW_S, clock=time.time,
                 lock_wait=10.0, lock_stale=120.0):
        if cap is None:
            cap = _machine_cap(path)
        elif isinstance(cap, (int, float)) and cap > RUNS_CAP_MAX:
            cap = RUNS_CAP_MAX
        self.path, self.cap, self.window, self.clock = Path(path), cap, window, clock
        self.lock_wait, self.lock_stale = lock_wait, lock_stale

    def _load(self):
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise BudgetUnreadable(f"budget file unreadable: {exc.__class__.__name__}") from None
        try:
            starts = json.loads(text)["starts"]
        except (ValueError, KeyError, TypeError):
            raise BudgetUnreadable("budget file corrupt - repair or remove it") from None
        if not isinstance(starts, list):
            raise BudgetUnreadable("budget file corrupt - repair or remove it")
        floor = self.clock() - self.window
        return sorted(s for s in starts if isinstance(s, (int, float))
                      and not isinstance(s, bool) and s > floor)

    def readable(self):
        try:
            self._load()
        except BudgetUnreadable:
            return False
        return True

    def used(self):
        try:
            return len(self._load())
        except BudgetUnreadable:
            return self.cap

    def can_start(self):
        try:
            return len(self._load()) < self.cap
        except BudgetUnreadable:
            return False

    def frees_at(self):
        """Epoch when the count next drops, or None when nothing is counted."""
        try:
            starts = self._load()
        except BudgetUnreadable:
            return None
        return starts[0] + self.window if starts else None

    @contextlib.contextmanager
    def _lock(self):
        """v10: an OS byte-range lock on <budget>.lock, a file that is never
        unlinked. The OS frees the lock when its holder's handle closes, so a
        dead holder frees it at once; no stale timer, no unlink race (RSC 1540
        gap 3). lock_stale is kept for the signature and is unused."""
        lock = self.path.with_name(self.path.name + ".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.lock_wait
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_RDWR)
        except OSError as exc:
            raise Refused(f"budget lock unopenable: {exc.__class__.__name__}",
                          code="budget-lock-unopenable") from None
        try:
            while not _try_os_lock(fd):
                if time.monotonic() >= deadline:
                    raise Refused("budget lock busy", code="budget-lock-busy")
                time.sleep(0.05)
            try:
                yield
            finally:
                _os_unlock(fd)
        finally:
            os.close(fd)

    def start(self):
        """Count one start under the lock. True = counted; False = cap reached.
        Raises Refused (BudgetUnreadable, or lock busy) - fail closed."""
        with self._lock():
            starts = self._load()
            if len(starts) >= self.cap:
                return False
            _atomic_write(self.path, json.dumps({"starts": [*starts, self.clock()]}))
            return True

    def try_start(self):
        try:
            return self.start()
        except Refused:
            return False

    def record(self):
        """v3 name: count a start unconditionally (still under the lock, and
        still refusing on an unreadable file)."""
        with self._lock():
            starts = [*self._load(), self.clock()]
            _atomic_write(self.path, json.dumps({"starts": starts}))


# ---------------------------------------------------------------- status/usage

def _tmp_name(path):
    """A temp name no other writer (process or thread) can share (v13)."""
    import threading
    return path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}."
                          f"{os.urandom(4).hex()}.tmp")


def _atomic_write(path, text, verify=False):
    """temp + os.replace; with verify=True the target is read back and the
    write retried until it holds `text` (v13, progress files)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    want = text.encode("ascii")
    for _round in range(ATOMIC_TRIES if verify else 1):
        tmp = _tmp_name(path)
        try:
            tmp.write_text(text, encoding="ascii", newline="\n")
            for attempt in range(ATOMIC_TRIES):
                try:
                    tmp.replace(path)
                    break
                except PermissionError:  # Windows: a reader holds the target briefly
                    if attempt == ATOMIC_TRIES - 1:
                        raise
                    time.sleep(0.05 * (attempt + 1))
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()
        if not verify:
            return
        try:
            if path.read_bytes() == want:
                return
        except OSError:
            pass
        time.sleep(0.05)
    raise OSError(f"progress write to {path.name} could not be confirmed")


def _iso(epoch):
    if not epoch or epoch <= 0:
        return None
    try:
        return _dt.datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        return (_EPOCH + _dt.timedelta(seconds=epoch)).isoformat(timespec="seconds")


def write_status(root, code, state, task, task_started, budget, task_eta_s=None,
                 next_tick=None, clock=time.time, reason=None, route=None, fallback=False,
                 entry=None):
    """Schema 1 of ops/loop/control/inbox_status.json (MAIN 0915 section 1).
    state is one of STATES. v14: an optional "reason" (one line, at most 80
    chars) says why a run is blocked or refused; absent otherwise."""
    doc = {
        "schema": 1, "kit": KIT_VERSION, "code": code,
        "updated": _iso(clock()), "state": state, "task": task[:24],
        "task_started": _iso(task_started), "task_eta_s": task_eta_s,
        "next_tick": _iso(next_tick), "runs_in_window": budget.used(),
        "runs_cap": budget.cap, "window_s": budget.window,
        "cap_frees_at": _iso(budget.frees_at()),
    }
    if reason:
        doc["reason"] = " ".join(str(reason).split())[:80]
    if route in ROUTE_MODES:
        doc["route"] = route
    if fallback:  # v20: the ACCT-FALLBACK marker, only while falling back
        doc["fallback"] = True
    if type(entry) is int and 1 <= entry <= ACCOUNTS_MAX:  # v26: position only
        doc["entry"] = entry
    _atomic_write(Path(root) / STATUS_REL, json.dumps(doc, indent=1))
    return doc


def _status_quietly(root, code, state, task, budget, started=None, reason=None, route=None,
                    fallback=False, entry=None):
    with contextlib.suppress(OSError):
        write_status(root, code, state, task, started, budget, reason=reason, route=route,
                     fallback=fallback, entry=entry)


def _refused_status(root, code, budget, exc):
    """v14: "blocked" for an outside cause (Blocked), else "refused"."""
    state = "blocked" if isinstance(exc, Blocked) else "refused"
    if getattr(exc, "code", None) == "fallback-halted":  # v20: a limit, both routes
        _status_quietly(root, code, "limit", "Turn Limit Reached", budget, reason=str(exc))
        return
    _status_quietly(root, code, state, REFUSED_TASK, budget, reason=str(exc))


def clip(text, limit=TASK_MAX):
    """One marked text rule (KIT-CHECKLIST-CAPS A1, the fleet_board._clip form):
    whitespace collapsed to single spaces, ASCII with ? for anything else, and
    past limit cut to exactly limit chars ending "..."."""
    text = " ".join(str(text or "").split())
    text = text.encode("ascii", "replace").decode("ascii")
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _checklist_rows(checklist):
    """FLEET-COMMON item 13 d: the remaining tasks as [{id, task, state, eta_s}]."""
    bad = not isinstance(checklist, (list, tuple))
    if bad:
        raise ValueError("checklist must be a list of {id, task, state, eta_s}")
    rows = []
    for r in checklist[:CHECKLIST_MAX]:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) \
                or not _CHECK_ID.match(r["id"]) or not isinstance(r.get("task"), str) \
                or not r["task"].strip():
            raise ValueError(f"bad checklist row {r!r}")
        state, eta = r.get("state"), r.get("eta_s")
        if state is not None and not isinstance(state, str):
            raise ValueError(f"bad checklist state {state!r}")
        row = {"id": r["id"], "task": clip(r["task"]),
               "state": None if state is None else clip(state, STATE_MAX),
               "eta_s": None if eta is None else max(0, int(eta))}
        # v20 (CHECKLIST-ETA-CLOCK): optional pct and started (epoch seconds).
        if isinstance(r.get("pct"), (int, float)) and not isinstance(r["pct"], bool):
            row["pct"] = max(0, min(100, int(r["pct"])))
        if isinstance(r.get("started"), (int, float)) and not isinstance(r["started"], bool) \
                and r["started"] > 0:
            row["started"] = float(r["started"])
        rows.append(row)
    return rows


def _checklist_more(checklist):
    """v30 KIT-CHECKLIST-CAPS A2: past CHECKLIST_MAX, {"count": N, "ids": the
    first CHECKLIST_MORE_IDS valid ids past the cap}; None at or under it."""
    over = list(checklist[CHECKLIST_MAX:])
    if not over:
        return None
    ids = [r["id"] for r in over if isinstance(r, dict) and isinstance(r.get("id"), str)
           and _CHECK_ID.match(r["id"])]
    return {"count": len(over), "ids": ids[:CHECKLIST_MORE_IDS]}


def _started_iso(value):
    """v20: a "started" value (epoch seconds or ISO text) as _iso text, or None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return _iso(value)
    try:
        return _iso(_dt.datetime.fromisoformat(str(value).strip()).timestamp())
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def main_checkout(path):
    """The MAIN working tree for path, even when path is a linked worktree: its
    .git is then a FILE `gitdir: <main>/.git/worktrees/<name>` (absolute, or
    relative to path). Anything else answers path itself. File-only."""
    path = Path(path).resolve()
    dotgit = path / ".git"
    try:
        raw = dotgit.read_text(encoding="utf-8").strip() if dotgit.is_file() else ""
    except (OSError, UnicodeError):  # v15 (RC 1925 a): non-UTF-8 link file
        raw = ""
    if raw.startswith("gitdir:"):
        gitdir = Path(raw.split(":", 1)[1].strip())
        gitdir = (gitdir if gitdir.is_absolute() else path / gitdir).resolve()
        if gitdir.parent.name == "worktrees":
            return gitdir.parents[2]
    return path


def write_progress(root, task, pct, step, eta_s, status, clock=time.time, checklist=None,
                   reason=None, owner=None, started=None):
    """FLEET-COMMON item 12: ops/loop/control/progress/<task>.json with
    {task, pct, step, eta_s, status: running|done|failed, updated}, plus
    "checklist" (item 13 d, remaining tasks) when one is passed. v12: in the
    MAIN checkout of root even when root is a linked worktree; the returned
    doc adds "path", the file written (the file itself does not carry it).
    v16: "owner" {"pid", "start"} - owner= a pid (0 = none), else
    default_owner(); omitted when there is none.
    v20 (CHECKLIST-ETA-CLOCK): "started" (ISO, like "updated") - started=
    epoch or ISO; else carried from the file's last write unless that run
    ended (done/failed) and this one is running again; else now. Readers
    treat it as optional: older files lack it."""
    if not isinstance(task, str) or not _TASK.match(task):
        raise ValueError(f"task name {task!r} must be a plain file stem")
    if status not in PROGRESS_STATES:
        raise ValueError(f"status {status!r} not in {PROGRESS_STATES}")
    doc = {"task": task, "pct": max(0, min(100, int(pct))), "step": str(step)[:200],
           "eta_s": None if eta_s is None else max(0, int(eta_s)),
           "status": status, "updated": _iso(clock())}
    if checklist is not None:
        doc["checklist"] = _checklist_rows(checklist)
        more = _checklist_more(checklist)
        if more:
            doc["checklist_more"] = more
    if reason:
        doc["reason"] = " ".join(str(reason).split())[:120]
    who = default_owner() if owner is None else (_owner_doc(owner) if int(owner) > 0 else None)
    if who:
        doc["owner"] = who
    path = main_checkout(root) / PROGRESS_REL / (task + ".json")
    begun = _started_iso(started)
    if begun is None:
        try:
            prev = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            prev = None
        if isinstance(prev, dict) and not (status == "running"
                                           and prev.get("status") in ("done", "failed")):
            begun = _started_iso(prev.get("started"))
    doc["started"] = begun or doc["updated"]
    _atomic_write(path, json.dumps(doc), verify=True)
    return dict(doc, path=str(path))


# ---------------------------------------------------------------- owners (v16)

def _win_procs():
    """{pid: (ppid, exe name lower)} from a toolhelp snapshot; {} on failure."""
    import ctypes
    from ctypes import wintypes

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return {}
    out = {}
    try:
        pe = PE()
        pe.dwSize = ctypes.sizeof(PE)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            out[pe.th32ProcessID] = (pe.th32ParentProcessID, pe.szExeFile.lower())
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return out


def _posix_parent(pid):
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
        name = raw[raw.index("(") + 1:raw.rindex(")")]
        return int(raw[raw.rindex(")") + 2:].split()[1]), name.lower()
    except (OSError, ValueError, IndexError):
        return None


def proc_start(pid):
    """Creation time of pid (epoch seconds), or None when unknown."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            ft = [wintypes.FILETIME() for _ in range(4)]
            if not k32.GetProcessTimes(h, *[ctypes.byref(f) for f in ft]):
                return None
            ticks = (ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime
            return round(ticks / 1e7 - 11644473600.0, 3)
        finally:
            k32.CloseHandle(h)
    try:
        boot = None
        for line in Path("/proc/stat").read_text().splitlines():
            if line.startswith("btime "):
                boot = int(line.split()[1])
        raw = Path(f"/proc/{pid}/stat").read_text()
        ticks = int(raw[raw.rindex(")") + 2:].split()[19])
        return None if boot is None else round(boot + ticks / os.sysconf("SC_CLK_TCK"), 3)
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def owner_alive(owner):
    """True / False / None (unknown) for a progress row's owner
    {"pid", "start"}. A pid whose creation time differs from "start" by more
    than _START_SLACK_S was reused: False."""
    if not isinstance(owner, dict):
        return None
    pid = owner.get("pid")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            err = ctypes.get_last_error()
            return False if err == 87 else None  # ERROR_INVALID_PARAMETER: no such pid
        try:
            code = wintypes.DWORD()
            if k32.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != 259:
                return False  # exited (STILL_ACTIVE is 259)
        finally:
            k32.CloseHandle(h)
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            pass
    want, have = owner.get("start"), proc_start(pid)
    if isinstance(want, (int, float)) and not isinstance(want, bool) and have is not None:
        return abs(have - want) <= _START_SLACK_S
    return True


def _owner_doc(pid):
    return {"pid": int(pid), "start": proc_start(pid)}


def default_owner(env=None, procs=None, me=None):
    """The owner write_progress records when none is passed: env
    FLEET_PROGRESS_OWNER (a pid, or "none"), else the nearest ancestor named
    in OWNER_NAMES, else None."""
    env = os.environ if env is None else env
    raw = (env.get(OWNER_ENV) or "").strip()
    if raw.lower() in ("none", "0", "off"):
        return None
    if raw.isdigit():
        return _owner_doc(int(raw))
    me = os.getpid() if me is None else me
    if procs is None:
        procs = _win_procs() if sys.platform == "win32" else None
    seen, pid = set(), me
    for _ in range(32):
        if procs is not None:
            if pid not in procs:
                return None
            ppid, _name = procs[pid]
        else:
            got = _posix_parent(pid)
            if not got:
                return None
            ppid = got[0]
        if not ppid or ppid in seen or ppid == pid:
            return None
        seen.add(pid)
        name = procs[ppid][1] if procs is not None and ppid in procs else \
            ((_posix_parent(ppid) or (0, ""))[1] if procs is None else "")
        if name in OWNER_NAMES:
            return _owner_doc(ppid)
        pid = ppid
    return None


def _age_s(doc, now):
    when = doc.get("updated") if isinstance(doc, dict) else None
    try:
        then = _dt.datetime.fromisoformat(when).timestamp()
    except (TypeError, ValueError):
        return None
    return now - then


def progress_abandoned(doc, now=None, alive=owner_alive):
    """v16: a running/blocked row whose owner is dead, or that has been
    silent over ABANDON_S, belongs to no live run."""
    if not isinstance(doc, dict) or doc.get("status") not in ("running", "blocked"):
        return False
    if alive(doc.get("owner")) is False:
        return True
    age = _age_s(doc, time.time() if now is None else now)
    return age is not None and age > ABANDON_S


def _read_progress(path):
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def close_progress(root, task, reason="run ended without a final status", clock=time.time):
    """v16: when progress/<task>.json still says running (or blocked), write
    it as failed, keeping pct, step, eta and checklist and adding reason.
    Returns the doc written, or None (no file, or already final)."""
    if not isinstance(task, str) or not _TASK.match(task):
        return None
    path = main_checkout(root) / PROGRESS_REL / (task + ".json")
    doc = _read_progress(path)
    if not doc or doc.get("status") not in ("running", "blocked"):
        return None
    doc.update(status="failed", updated=_iso(clock()),
               reason=" ".join(str(reason).split())[:120])
    _atomic_write(path, json.dumps(doc), verify=True)
    return doc


def close_owned_progress(root, pid, reason="owner process ended without a final status",
                         clock=time.time):
    """v16: close_progress() for every row in root's progress folder whose
    owner pid is pid. Returns the task names closed."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return []
    folder = main_checkout(root) / PROGRESS_REL
    try:
        names = sorted(f for f in folder.iterdir() if f.suffix == ".json")
    except OSError:
        return []
    closed = []
    for f in names:
        doc = _read_progress(f)
        owner = doc.get("owner") if doc else None
        if isinstance(owner, dict) and owner.get("pid") == pid and \
                close_progress(root, f.stem, reason, clock):
            closed.append(f.stem)
    return closed


def run_kind(note, kind=None, head=""):
    """build | inbox | triage | order | report | probe as given; else inbox for
    a channel-note name, unattributed for an empty note, build for any other label (v8).
    v16: a note whose class (note_class: name, else the title in head) is
    ORDER / FIX / RULING is "order" when kind is None or "inbox"."""
    if kind is not None and kind not in KINDS:
        raise Refused(f"kind {kind!r} not in {KINDS}")
    if kind in (None, "inbox") and note_class(note, head) in NEVER_DAMP:
        return "order"
    if kind is not None:
        return kind
    base = _base(note)
    if not base:
        return "unattributed"
    return "inbox" if _NOTE_SENDER.search(base) else "build"


def _cost(r):
    """v27: the result's total_cost_usd as a number, else None."""
    c = r.get("total_cost_usd")
    return c if isinstance(c, (int, float)) and not isinstance(c, bool) else None


STDERR_TAIL_LINES = 20  # v27 KIT-HEADLESS-STDERR
STDERR_TAIL_CHARS = 4000


def stderr_tail(text, lines=STDERR_TAIL_LINES, cap=STDERR_TAIL_CHARS):
    """v27 KIT-HEADLESS-STDERR: the last `lines` non-empty lines of a failed
    child's stderr, ASCII-escaped by the ledger's JSON, at most `cap` chars
    (the end kept). None when there is nothing."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if not isinstance(text, str):
        return None
    rows = [x.rstrip() for x in text.splitlines() if x.strip()]
    tail = "\n".join(rows[-lines:])
    return tail[-cap:] or None


CAUSES = ("usage-limit", "auth", "proxy", "tool-crash", "other")  # v31 FI-A3
_CAUSE_AUTH = re.compile(r"invalid_grant|unauthori[sz]ed|authenticat|\b40[13]\b|oauth"
                         r"|api[ _-]?key|credential|not logged in|please (?:run )?/?login"
                         r"|token (?:has )?(?:expired|revoked)|permission_error", re.IGNORECASE)
_CAUSE_PROXY = re.compile(r"proxy|pinned account|unknown pin|econn(?:refused|reset)|enotfound"
                          r"|etimedout|socket hang up|connection (?:refused|reset|error)"
                          r"|network|getaddrinfo|\b50[234]\b|bad gateway|certificate",
                          re.IGNORECASE)
_CAUSE_LIMIT = re.compile(r"usage limit|rate[ _-]?limit|\b429\b|quota"
                          r"|limit (?:has been |was |is )?(?:reached|hit|exceeded)"
                          r"|(?:reached|hit|exceeded) (?:your|the) (?:[\w-]+ ){0,2}limit",
                          re.IGNORECASE)
_CAUSE_CRASH = re.compile(r"traceback|exception|\bpanic\b|fatal|unhandled|segmentation"
                          r"|out of memory|stack overflow|access violation|crash"
                          r"|^\s*error:|\bkilled\b|\baborted\b", re.IGNORECASE | re.MULTILINE)


def classify_cause(text, limit=None):
    """v31 FI-A3: a failed run's stderr plus result text -> one of CAUSES.
    `limit` is classify_limit()'s reading: a 5h or 7d window is usage-limit.
    Order: auth, proxy, usage-limit, tool-crash, other (an auth or proxy line
    that also says "limit" is never read as a usage limit, as in v20)."""
    if isinstance(limit, dict) and limit.get("window") in ("5h", "7d"):
        return "usage-limit"
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    text = str(text or "")
    for name, rx in (("auth", _CAUSE_AUTH), ("proxy", _CAUSE_PROXY),
                     ("usage-limit", _CAUSE_LIMIT), ("tool-crash", _CAUSE_CRASH)):
        if rx.search(text):
            return name
    return "other"


def cause_error(cause, rc, stderr=None, result_text=None):
    """v31 FI-A3: the usage row's error for a failed run: "<cause>; rc <n>"
    and "; <detail>" when there is one (the v27 stderr tail, else the first
    non-empty line of the result text, ASCII, at most 200 chars)."""
    detail = stderr_tail(stderr)
    if not detail and isinstance(result_text, str):
        first = next((x.strip() for x in result_text.splitlines() if x.strip()), "")
        detail = "".join(c if 32 <= ord(c) < 127 else "?" for c in first)[:200] or None
    head = f"{cause}; rc {rc}"
    return f"{head}; {detail}" if detail else head


def usage_line(result, code, note, model, effort, bare, rc, duration_s, error=None,
               kind=None, slot=None, route=None, fallback=False, unit=None):
    r = result if isinstance(result, dict) else {}
    u = r.get("usage") if isinstance(r.get("usage"), dict) else {}
    sid = r.get("session_id")
    return {
        "ts": _iso(time.time()), "kit": KIT_VERSION, "code": code, "note": note,
        "model": model, "effort": effort, "bare": bare, "rc": rc,
        "duration_s": round(duration_s, 1),
        "input_tokens": u.get("input_tokens"),
        "cache_creation": u.get("cache_creation_input_tokens"),
        "cache_read": u.get("cache_read_input_tokens"),
        "output_tokens": u.get("output_tokens"),
        # v27 KIT-USAGE-UNPRICED: a timed-out run has no price (null, priced false).
        "cost_usd": None if error == "timeout" else _cost(r),
        "priced": error != "timeout" and _cost(r) is not None,
        # v27 KIT-USAGE-SESSIONID: the child's session id from its result.
        "session_id": sid[:64] if isinstance(sid, str) and sid else None,
        "num_turns": r.get("num_turns"),
        "is_error": r.get("is_error") if isinstance(r.get("is_error"), bool) else None,
        "subtype": r.get("subtype") if isinstance(r.get("subtype"), str) else None,
        "error": error,
        "kind": run_kind(note, kind),
        "slot": str(slot) if slot not in (None, "") else None,
        "route": route if route in ROUTE_MODES else None,
        "kit_patch": KIT_PATCH,
        "fallback": bool(fallback),
        "limit": None,
        "unit": str(unit)[:64] if unit not in (None, "") else None,
    }


# ---------------------------------------------------------------- provenance

def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _git(top, *args, git=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    exe = git or _find_on_path("git")
    if not exe:
        raise OSError("git not found on PATH (working directory excluded)")
    return subprocess.run([exe, "--no-replace-objects", "-C", str(top), *args],
                          capture_output=True, check=True, timeout=60, env=env,
                          creationflags=_NO_WINDOW).stdout


def verify_main(note_path, main_outbox, rel=None, git=None):
    """True only when MAIN's COMMITTED copy of this note is byte-identical:
    the HEAD blob at <outbox>/<rel> (replace refs ignored) hashes to the note's
    SHA-256 and MAIN's index names the same object. A working-tree copy alone
    proves nothing (assume-unchanged, skip-worktree, restored mtimes). rel is
    the path inside the outbox (default: the note's file name; a bundle file is
    "<bundle dir>/<file>"). Any git error = False (fail closed)."""
    note = Path(note_path)
    rel = Path(rel) if rel else Path(note.name)
    if not note.is_file() or rel.is_absolute() or ".." in rel.parts:
        return False
    try:
        top = Path(_git(main_outbox, "rev-parse", "--show-toplevel", git=git)
                   .decode("utf-8").strip())
        path = (Path(main_outbox).resolve() / rel).relative_to(top.resolve()).as_posix()
        blob = _git(top, "cat-file", "blob", "HEAD:" + path, git=git)
        head_oid = _git(top, "rev-parse", "--verify", "HEAD:" + path, git=git).split()
        staged = _git(top, "ls-files", "-s", "--", path, git=git).split()
        want = sha256_file(note)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    if len(head_oid) != 1 or len(staged) < 2 or staged[1] != head_oid[0]:
        return False
    return hashlib.sha256(blob).hexdigest() == want


KIT_DIR_REL = "fleet-kit"


def verify_kit_commit(main_root, commit, files, kit_dir=KIT_DIR_REL, git=None):
    """v39 KIT-LW-VERIFY-COMMIT: True only when `commit` is MAIN's HEAD or an
    ancestor of it and every file in `files` is byte-identical to MAIN's
    <kit_dir>/<name> at `commit`. files: a {name: sha256 hex} map, or an
    iterable of local file paths (name = file name, hash of its bytes). An
    empty set, a name with a path part, or any git or read error = False
    (fail closed). Git runs with replace refs off and no console window."""
    try:
        if isinstance(files, dict):
            want = {str(k): str(v).lower() for k, v in files.items()}
        else:
            want = {Path(f).name: sha256_file(Path(f)) for f in files}
        if not want or not re.fullmatch(r"[0-9a-fA-F]{7,64}", str(commit or "")):
            return False
        if any(not n or "/" in n or "\\" in n or n in (".", "..") for n in want):
            return False
        top = Path(_git(main_root, "rev-parse", "--show-toplevel", git=git)
                   .decode("utf-8").strip())
        _git(top, "merge-base", "--is-ancestor", str(commit), "HEAD", git=git)
        for name, sha in want.items():
            blob = _git(top, "cat-file", "blob", f"{commit}:{kit_dir}/{name}", git=git)
            if hashlib.sha256(blob).hexdigest() != sha:
                return False
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return False
    return True


# ---------------------------------------------------------------- conformance

KIT_REL = Path("ops/fleet_kit")
BEGIN, END = "<!-- FLEET-COMMON BEGIN -->\n", "<!-- FLEET-COMMON END -->"


AGENTS_REL = Path(".claude") / "agents"  # v31 MF-4
AGENT_MODEL_ALIASES = ("opus", "sonnet", "haiku", "fable", "inherit")
AGENT_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def _frontmatter(text):
    """{key: value} of a leading `---` YAML block (top-level `key: value`
    lines only), or None when the file has none."""
    lines = text.lstrip(chr(0xFEFF)).splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    keys = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return keys
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if m:
            keys[m.group(1)] = m.group(2).strip().strip("'\"")
    return None


def agent_pin_warnings(root):
    """v31 MF-4 (ruling 2026-11-14-s76-model-effort D5): one line per
    .claude/agents/*.md that does not pin its model and effort - a missing
    `model:` or `effort:` key, a model that is not an alias (opus / sonnet /
    haiku / fable / inherit; a dated id breaks when it retires), or an effort
    outside AGENT_EFFORTS. WARNINGS ONLY: never a conformance problem, never
    fails a suite or an adoption. Claude Code docs (sub-agents page, read
    2026-11-14) list both `model` and `effort` as subagent frontmatter."""
    d = Path(root) / AGENTS_REL
    out = []
    try:
        files = sorted(p for p in d.glob("*.md") if p.is_file())
    except OSError:
        return out
    for p in files:
        rel = (AGENTS_REL / p.name).as_posix()
        try:
            fm = _frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            out.append(f"warn MF-4: {rel} unreadable")
            continue
        fm = fm or {}
        model, effort = fm.get("model"), fm.get("effort")
        if not model:
            out.append(f"warn MF-4: {rel} has no model: key")
        elif model.lower() not in AGENT_MODEL_ALIASES:
            out.append(f"warn MF-4: {rel} model {model[:40]} is not an alias")
        if not effort:
            out.append(f"warn MF-4: {rel} has no effort: key")
        elif effort.lower() not in AGENT_EFFORTS:
            out.append(f"warn MF-4: {rel} effort {effort[:20]} is not one of "
                       + "/".join(AGENT_EFFORTS))
    return out


def conformance(root):
    """Problems with this repo's copy of the kit; [] = conforms. Every repo runs
    `assert conformance(repo_root) == []` in its own suite, so a local edit to a
    kit file, or to the FLEET-COMMON block in CLAUDE.md, fails that repo's CI.
    (Editing a file AND the manifest together passes here; MAIN's drift sweep
    compares the manifest against MAIN's and catches that.)"""
    root = Path(root)
    kit = root / KIT_REL
    try:
        man = json.loads((kit / "MANIFEST.json").read_text(encoding="ascii"))
    except (OSError, ValueError):
        return ["kit manifest missing or unreadable"]
    problems = []
    if man.get("version") != KIT_VERSION:
        problems.append(f"manifest v{man.get('version')} != kit v{KIT_VERSION}")
    for name, want in sorted(man.get("files", {}).items()):
        f = kit / name
        if not f.is_file() or sha256_file(f) != want:
            problems.append(f"kit file missing or edited: {name}")
    try:
        text = (root / "CLAUDE.md").read_bytes().decode("ascii")
    except (OSError, UnicodeDecodeError):
        return [*problems, "CLAUDE.md missing or not ASCII"]
    i, j = text.find(BEGIN), text.find(END)
    if "\r\n" in text:
        problems.append("CLAUDE.md is CRLF; the fleet rule is LF")
    elif i < 0 or j < i:
        problems.append("CLAUDE.md lacks the FLEET-COMMON markers")
    elif hashlib.sha256(text[i + len(BEGIN):j].encode("ascii")).hexdigest() != \
            man.get("common_block_sha256"):
        problems.append("CLAUDE.md FLEET-COMMON block edited")
    else:
        lines = text.split("\n")
        for word, mark in (("BEGIN", BEGIN.rstrip("\n")), ("END", END)):
            hits = [ln for ln in lines if mark in ln]
            if len(hits) != 1 or hits[0] != mark:
                problems.append(f"CLAUDE.md FLEET-COMMON {word} marker is not alone on one line")
    return problems


# ---------------------------------------------------------------- spawn

# v21 (CS-1231): seconds a timed-out run waits for its killed direct child.
PIPE_GRACE = 30.0
_JOB_KILL_ON_CLOSE = 0x2000
_JOB_BREAKAWAY_OK = 0x0800
_CREATE_SUSPENDED = 0x00000004


class _WinJob:
    """v21 (CS FIX 2026-10-21-0420): a Windows job object holding the child's
    whole tree. Membership is inherited at creation and survives the parent's
    exit, so an orphaned grandchild (re-parented, missed by taskkill /T) is
    still in the job. Kill-on-close: if this process dies first, the OS ends
    the tree. A child that asks for breakaway may leave (BREAKAWAY_OK); none is
    forced out. close(kill=False) clears kill-on-close first, so a run that
    ended normally leaves its descendants as before. create() returns None
    when any call fails; the caller then falls back to taskkill only."""

    def __init__(self, k32, handle, info):
        self._k32, self.handle, self._info = k32, handle, info

    @classmethod
    def create(cls):
        if sys.platform != "win32":
            return None
        try:
            import ctypes
            from ctypes import wintypes

            class _Basic(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                            ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD),
                            ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t),
                            ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class _Io(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class _Ext(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", _Io),
                            ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
            k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                                    ctypes.c_void_p, wintypes.DWORD)
            k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
            k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
            k32.CloseHandle.argtypes = (wintypes.HANDLE,)
            handle = k32.CreateJobObjectW(None, None)
            if not handle:
                return None
            job = cls(k32, handle, _Ext())
            if not job._limits(_JOB_KILL_ON_CLOSE | _JOB_BREAKAWAY_OK):
                job.close(kill=False)
                return None
            return job
        except (OSError, AttributeError, ValueError):
            return None

    def _limits(self, flags):
        import ctypes
        self._info.BasicLimitInformation.LimitFlags = flags
        return bool(self._k32.SetInformationJobObject(
            self.handle, 9, ctypes.byref(self._info), ctypes.sizeof(self._info)))

    def adopt(self, ph):
        """Assign the SUSPENDED child (its Popen process handle) to the job,
        then resume it. Returns True when it is in the job. A failed resume
        raises OSError (the caller kills the child): a child left suspended
        would hang the run. Never called with a pid: only the handle of the
        process this _run created, so no other process can enter the job."""
        import ctypes
        inside = bool(self._k32.AssignProcessToJobObject(self.handle, int(ph)))
        nt = ctypes.WinDLL("ntdll")
        nt.NtResumeProcess.argtypes = (ctypes.c_void_p,)
        if nt.NtResumeProcess(ctypes.c_void_p(int(ph))) != 0:
            raise OSError("NtResumeProcess failed")
        return inside

    def kill(self):
        with contextlib.suppress(OSError):
            self._k32.TerminateJobObject(self.handle, 1)

    def close(self, kill):
        if not self.handle:
            return
        with contextlib.suppress(OSError):
            if kill:
                self.kill()
            else:
                self._limits(_JOB_BREAKAWAY_OK)  # survivors of a normal end stay
            self._k32.CloseHandle(self.handle)
        self.handle = None


def _kill_tree(proc, grace=5.0, job=None):
    """Kill the child and everything it started. Windows: v21 (CS-1231) the
    run's job object first (it reaches an orphaned grandchild that taskkill /T
    misses), then taskkill /T /F as before.
    POSIX (v10, RC 1915): the child leads its own session (launch() starts it
    with start_new_session=True), so SIGTERM its process group, wait `grace`
    seconds, then SIGKILL the group. proc.kill() stays the last resort."""
    if job is not None:
        job.kill()
    if sys.platform == "win32":
        sysroot = os.environ.get("SYSTEMROOT")
        tk = str(Path(sysroot) / "System32" / "taskkill.exe") if sysroot else \
            _find_on_path("taskkill")
        if tk:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run([tk, "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                               check=False, timeout=30, creationflags=_NO_WINDOW)
    else:
        import signal
        with contextlib.suppress(OSError):
            pgid = os.getpgid(proc.pid)
            if pgid == proc.pid:  # only a group the child leads, never ours
                with contextlib.suppress(OSError):
                    os.killpg(pgid, signal.SIGTERM)
                with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                    proc.wait(timeout=grace)
                with contextlib.suppress(OSError):
                    os.killpg(pgid, signal.SIGKILL)
    with contextlib.suppress(OSError):
        proc.kill()


def _decode(data, text, encoding, errors):
    if data is None or not text:
        return data
    import locale
    out = data.decode(encoding or locale.getpreferredencoding(False), errors or "strict")
    return out.replace("\r\n", "\n").replace("\r", "\n")


def _run(argv, input=None, timeout=None, capture_output=False, stdin=None, on_start=None,
         creationflags=_NO_WINDOW, **kw):
    """subprocess.run, except stdin defaults to DEVNULL, no console window opens
    (a literal creationflags= at Popen, v10) and a timeout kills the whole
    process tree (claude's own children included) before re-raising.
    on_start(pid) is called once the child exists (v6: the governor slot).
    v21 (CS-1231): no pipe is ever held - a PIPE for stdout / stderr and any
    input go through temp files, read once the child ends - so a descendant
    that outlives the child cannot block the return; on Windows the child runs
    in a job object (see _WinJob). A timeout re-raises after at most timeout +
    the kill + PIPE_GRACE seconds; any other exception also kills the tree
    before it propagates."""
    text = bool(kw.pop("text", None)) | bool(kw.pop("universal_newlines", None))
    encoding, errors = kw.pop("encoding", None), kw.pop("errors", None)
    text = text or bool(encoding or errors)
    if capture_output:
        kw["stdout"] = kw["stderr"] = subprocess.PIPE
    if sys.platform != "win32":
        kw.setdefault("start_new_session", True)
    with contextlib.ExitStack() as files:
        spools = {}
        for name in ("stdout", "stderr"):
            if kw.get(name) is subprocess.PIPE:
                kw[name] = spools[name] = files.enter_context(tempfile.TemporaryFile())
        if input is not None:
            fin = files.enter_context(tempfile.TemporaryFile())
            if isinstance(input, str):
                import locale
                input = input.encode(encoding or locale.getpreferredencoding(False),
                                     errors or "strict")
            fin.write(input)
            fin.flush()
            fin.seek(0)
            stdin = fin
        elif stdin is None or stdin is subprocess.PIPE:
            stdin = subprocess.DEVNULL
        job = _WinJob.create()
        suspend = _CREATE_SUSPENDED if job is not None else 0
        try:
            proc = subprocess.Popen(argv, stdin=stdin,
                                    creationflags=creationflags | suspend, **kw)
        except BaseException:
            if job is not None:
                job.close(kill=False)
            raise
        clean = False
        ph = getattr(proc, "_handle", None)  # only a real Popen has one
        if job is not None and ph is None:
            job.close(kill=False)  # a stand-in Popen (tests): no job, nothing to resume
            job = None
        try:
            if job is not None:
                try:
                    job.adopt(ph)
                except OSError:
                    _kill_tree(proc, job=job)
                    raise
            if on_start is not None:
                with contextlib.suppress(Exception):
                    on_start(proc.pid)
            try:
                # No pipes are open, so communicate() is wait(); a stand-in
                # Popen may still hand back its own (out, err).
                got = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_tree(proc, job=job)
                with contextlib.suppress(subprocess.TimeoutExpired, OSError, ValueError):
                    proc.communicate(timeout=PIPE_GRACE)
                raise
            except BaseException:
                _kill_tree(proc, job=job)
                raise
            clean = True
        finally:
            if job is not None:
                job.close(kill=not clean)
        out, err = got if isinstance(got, tuple) and len(got) == 2 else (None, None)
        if "stdout" in spools and out is None:
            spools["stdout"].seek(0)
            out = _decode(spools["stdout"].read(), text, encoding, errors)
        if "stderr" in spools and err is None:
            spools["stderr"].seek(0)
            err = _decode(spools["stderr"].read(), text, encoding, errors)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


launch = _run  # v10 public name (RC 2220 d); same object, same behaviour


def _accepts_on_start(fn):
    import inspect
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == "on_start" or p.kind is p.VAR_KEYWORD for p in params)


def _json_or_none(text):
    try:
        return json.loads(text) if text else None
    except (ValueError, TypeError):
        return None


def _result_from_log(log_path):
    """The last {"type": "result"} event of a stream-json log, or None."""
    found = None
    with contextlib.suppress(OSError), Path(log_path).open(encoding="utf-8",
                                                          errors="replace") as fh:
        for line in fh:
            ev = _json_or_none(line.strip())
            if isinstance(ev, dict) and ev.get("type") == "result":
                found = ev
    return found


def _partial_usage(log_path):
    """v30 RSC-3: the usage of a stream-json log with no result event: per
    message id the last usage seen, summed. None when the log shows none."""
    msgs: dict = {}
    with contextlib.suppress(OSError), Path(log_path).open(encoding="utf-8",
                                                          errors="replace") as fh:
        for line in fh:
            ev = _json_or_none(line.strip())
            is_msg = isinstance(ev, dict) and ev.get("type") == "assistant"
            msg = ev.get("message") if is_msg else None
            usage = msg.get("usage") if isinstance(msg, dict) else None
            if isinstance(usage, dict):
                msgs[msg.get("id") or len(msgs)] = usage
    if not msgs:
        return None
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens",
            "cache_read_input_tokens")
    return {k: sum(u[k] for u in msgs.values() if isinstance(u.get(k), int)) for k in keys}


_LANES_LOCK = threading.Lock()


def _lanes():
    """The sibling kit module fleet_lanes.py, loaded by path (ops/fleet_kit is
    not a package in every tree)."""
    name = f"fleet_kit_lanes_v{KIT_VERSION}"
    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    # v24 (KIT-LANES-RACE): one loader at a time, and the module is published
    # in sys.modules only AFTER exec_module finished, so a concurrent caller
    # (kit_rollout's per-tree threads) never sees a half-loaded module; a
    # failed load publishes nothing.
    with _LANES_LOCK:
        mod = sys.modules.get(name)
        if mod is not None:
            return mod
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("fleet_lanes.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[name] = mod
        return mod


_INBOX_LOCK = threading.Lock()
ROLLOUT_CLAIM_CODE = "rollout-claim"  # v35 KITROLL-RESPONDER-RACE
ROLLOUT_CLAIM_KINDS = ("inbox", "triage", "order")


def _inbox():
    """v35: the sibling kit module fleet_inbox.py, loaded by path like _lanes()."""
    name = f"fleet_kit_inbox_v{KIT_VERSION}"
    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    with _INBOX_LOCK:
        mod = sys.modules.get(name)
        if mod is not None:
            return mod
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("fleet_inbox.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[name] = mod
        return mod


def check_rollout_claim(code, note, kind, now=None):
    """v35 (LW FIX 2042 item 2; MAIN ruling 2026-12-03-rollout-mem-admit D7/A2):
    an inbox / triage / order run on a note the nightly kit rollout has claimed
    for this tree refuses (code "rollout-claim") while the claim is live, so
    the rollout and the tree's responder never both answer one ORDER. The
    adoption run itself (kind build) is exempt. A claim that cannot be read is
    no claim (fail open = the pre-v35 behaviour)."""
    if kind not in ROLLOUT_CLAIM_KINDS:
        return
    try:
        live = _inbox().rollout_claim_live(code, note, now)
    except Exception:  # noqa: BLE001 - an unreadable claim never blocks a run
        live = False
    if live:
        raise Refused(f"note {str(note)[:80]} is claimed by tonight's kit rollout "
                      f"for {code}; its adoption run answers it", code=ROLLOUT_CLAIM_CODE)


QUIET_CODE = "quiet-window"  # v36 KIT-QUIET-WINDOW
QUIET_ENV = "FLEET_QUIET_WINDOW"
QUIET_NAME = "quiet_window.json"
QUIET_LOG_NAME = "quiet_window_log.jsonl"
QUIET_MAX_S = 3 * 3600
QUIET_END_BY = (3, 55)  # local; Maint-KitRollout 04:00-04:50 is never inside a window
QUIET_AHEAD_S = 24 * 3600
QUIET_NIGHTS = 3  # armed nights per owner per rolling 7 days
QUIET_NIGHTS_S = 7 * 86400


def quiet_path(environ=None):
    """~/.fleet/quiet_window.json; FLEET_QUIET_WINDOW names another file (named
    empty = no file). Under pytest with the variable unset: None (no window)."""
    env = os.environ if environ is None else environ
    if QUIET_ENV in env:
        v = (env.get(QUIET_ENV) or "").strip().strip('"')
        return Path(v) if v else None
    if env.get("PYTEST_CURRENT_TEST"):
        return None
    return Path.home() / ".fleet" / QUIET_NAME


def _quiet_log(path, event, **fields):
    line = dict({"ts": _iso(_now()), "event": event}, **fields)
    p = Path(path).with_name(QUIET_LOG_NAME)
    with contextlib.suppress(OSError):
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="ascii", newline="\n") as fh:
            fh.write(json.dumps(line, sort_keys=True) + "\n")


def _quiet_log_rows(path):
    out = []
    with contextlib.suppress(OSError):
        for raw in Path(path).with_name(QUIET_LOG_NAME).read_text(
                encoding="ascii", errors="replace").splitlines():
            with contextlib.suppress(ValueError):
                d = json.loads(raw)
                if isinstance(d, dict):
                    out.append(d)
    return out


def quiet_window(now=None, path=None, owners=None):
    """v36 KIT-QUIET-WINDOW (ruling 2026-12-04-w49-ss-quiet-window): the active
    window as {"owner", "start", "end", "reason"} (epochs), or None. Fail open:
    a missing, unreadable, invalid, expired, not-yet-started or out-of-bounds file
    is no window; a bad file is logged once per content (quiet_window_log.jsonl).
    Bounds: owner on lanes.json quiet_window_owners; end - start <= 3 h; end at
    or before 03:55 local; start at most 24 h ahead; at most 3 armed nights per
    owner per rolling 7 days (each night recorded once, event "armed")."""
    now = _now() if now is None else now
    p = quiet_path() if path is None else Path(path)
    if p is None or not p.is_file():
        return None
    try:
        raw = p.read_bytes()
    except OSError:
        return None
    digest = hashlib.sha256(raw).hexdigest()[:16]
    rows = _quiet_log_rows(p)

    def bad(why):
        if not any(r.get("event") == "invalid" and r.get("sha") == digest for r in rows):
            _quiet_log(p, "invalid", sha=digest, why=why)
    try:
        doc = json.loads(raw.decode("ascii"))
    except (ValueError, UnicodeError):
        return bad("not ASCII JSON")
    if not isinstance(doc, dict):
        return bad("not a JSON object")
    owner = str(doc.get("owner") or "").strip().upper()
    if owners is None:
        owners = _lanes().quiet_window_owners()
    if owner not in owners:
        return bad(f"owner {owner[:8]!r} not in quiet_window_owners")
    try:
        start, end = _epoch_of(str(doc.get("start"))), _epoch_of(str(doc.get("end")))
    except (TypeError, ValueError, OverflowError, OSError):
        return bad("start/end not ISO times")
    if not start < end:
        return bad("end not after start")
    if end - start > QUIET_MAX_S:
        return bad("longer than 3 h")
    e = time.localtime(end)
    if (e.tm_hour, e.tm_min) > QUIET_END_BY or (e.tm_hour, e.tm_min) == QUIET_END_BY and e.tm_sec:
        return bad("ends after 03:55 local")
    if start - now > QUIET_AHEAD_S:
        return bad("starts more than 24 h ahead")
    if not start <= now < end:
        return None  # not yet, or expired by its own end time
    nights = {r.get("start") for r in rows if r.get("event") == "armed"
              and r.get("owner") == owner and isinstance(r.get("start"), (int, float))
              and start - QUIET_NIGHTS_S < r["start"] <= start}
    if start not in nights:
        if len(nights) >= QUIET_NIGHTS:
            return bad(f"over {QUIET_NIGHTS} armed nights in 7 days")
        _quiet_log(p, "armed", owner=owner, start=start, end=end)
    return {"owner": owner, "start": start, "end": end,
            "reason": str(doc.get("reason") or "")[:120]}


def check_quiet_window(root, code, note, kind, budget=None, now=None, path=None, owners=None):
    """v36: inside an active quiet window a NEW kind build (lane) spawn refuses,
    code "quiet-window" - logged (event "refused"), a pause row (reason quiet),
    status refused. Exempt: every other kind (order carrying a FIX included),
    the kit rollout adoption (note "kit-rollout v<n>"), a note naming a FIX, and
    the owner tree's own runs. In-flight runs are never touched (this runs only
    before a start). Never raises anything but Refused."""
    if kind != "build":
        return
    label = str(note or "")
    if label.startswith("kit-rollout") or re.search(r"(^|[^A-Za-z])FIX([^A-Za-z]|$)", label):
        return
    try:
        win = quiet_window(now, path, owners)
    except Exception:  # noqa: BLE001 - fail open: a broken flag never stops the fleet
        win = None
    if not win or str(code or "").upper() == win["owner"]:
        return
    until = time.strftime("%H:%M", time.localtime(win["end"]))
    p = quiet_path() if path is None else Path(path)
    if p is not None:
        _quiet_log(p, "refused", tree=str(code), note=label[:80], owner=win["owner"],
                   until=_iso(win["end"]))
    with contextlib.suppress(Exception):  # a pause row never blocks
        _lanes().note_pause(root, code, None, "quiet",
                            f"quiet window ({win['owner']}) until {until}")
    raise Refused(f"quiet window armed by {win['owner']} until {until} - no new lane run",
                  code=QUIET_CODE)


_SUITE_GATE_LOCK = threading.Lock()


def _suite_gate():
    """v30 (DRIVE-REAPER): the sibling kit module fleet_suite_gate.py, loaded by
    path like _lanes() - one loader at a time, published in sys.modules only
    after exec_module finished; a failed load publishes nothing."""
    name = f"fleet_kit_suite_gate_v{KIT_VERSION}"
    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    with _SUITE_GATE_LOCK:
        mod = sys.modules.get(name)
        if mod is not None:
            return mod
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("fleet_suite_gate.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[name] = mod
        return mod


DRIVE_MIN_FREE_RAM_MB = 8192  # v30 DRIVE-REAPER: the operator's 8 GB (answers E)


def check_drive_room(root, cwd, min_free_ram_mb=None, suite_idle=False, free=None,
                     holders=None):
    """v30 (DRIVE-REAPER, ruling 2026-11-08-sweep2-candidates item 2): raise
    Blocked when a drive should not start. min_free_ram_mb set: free RAM
    unreadable or under it -> code "low-ram". suite_idle: a live suite-gate
    holder in this tree (or an unreadable gate) -> code "suite-busy".
    free / holders are test hooks (a number or list, or a callable returning
    one); defaults read fleet_suite_gate."""
    if min_free_ram_mb is not None:
        if free is None:
            free = _suite_gate().free_ram_mb
        try:
            mb = free() if callable(free) else free
        except Exception:  # noqa: BLE001 - unreadable reads as unknown, fail closed
            mb = None
        if mb is None:
            raise Blocked("free RAM unreadable", code="low-ram")
        if mb < min_free_ram_mb:
            raise Blocked(f"free RAM {mb:.0f} MB under {min_free_ram_mb} MB", code="low-ram")
    if suite_idle:
        try:
            gate = _suite_gate()
            tree = gate.tree_name(cwd or root)
            if holders is None:
                recs = gate.holder_records(gate.gate_dir())
            else:
                recs = holders() if callable(holders) else holders
            busy = any(isinstance(r, dict) and r.get("tree") == tree
                       for r in (x[1] if isinstance(x, tuple) else x for x in recs))
        except Exception:  # noqa: BLE001 - fail closed on any gate read error
            raise Blocked("suite gate unreadable", code="suite-busy") from None
        if busy:
            raise Blocked("whole suite running in this tree", code="suite-busy")


def _governor(root, code, governor, governor_timeout, governor_root, budget, note,
              since=None):
    """The slot context for one run: a no-op when governor is None."""
    if governor is None:
        return contextlib.nullcontext(None)
    lanes = _lanes()
    if governor not in lanes.PRIORITIES:
        raise Refused(f"governor {governor!r} not None or one of {lanes.PRIORITIES}")
    return lanes.governor_slot(
        code, note or "spawn", governor, governor_root, timeout=governor_timeout,
        since=since,
        on_wait=lambda: _status_quietly(root, code, "backoff", "Waiting for Slot", budget))


def _ledger_root(root):
    with contextlib.suppress(OSError, ValueError):
        return main_checkout(root)
    return Path(root)


def tree_budget(root, code):
    """v26: the tree's RunBudget - in the MAIN checkout (RM-798, a worktree
    spawn counts against its tree) with the tree's cap from the machine config
    (fleet_lanes.runs_cap: 120 unless MAIN set 1..500 for this code)."""
    cap = RUNS_CAP
    with contextlib.suppress(Exception):  # a config problem keeps the default
        cap = int(_lanes().runs_cap(code))
    if not 1 <= cap <= RUNS_CAP_MAX:
        cap = RUNS_CAP
    return RunBudget(_ledger_root(root) / BUDGET_REL, cap=cap)


def cap_hit(code, budget, route_file=None):
    """v26: one `cap-hit` line on the machine ledger (beside the route file):
    tree, count, cap, window start, next free time. Returns the next free time."""
    try:
        starts = budget._load()
    except (BudgetUnreadable, OSError):
        starts = []
    nxt = _iso(starts[0] + budget.window) if starts else None
    _ledger("cap-hit", route_file, tree=str(code), count=len(starts), cap=budget.cap,
            window_start=_iso(budget.clock() - budget.window), next_free=nxt)
    root = _budget_root(budget.path)  # any other path names no tree: no row
    with contextlib.suppress(Exception):  # v30 CARRY-8: a pause row never blocks
        if root is not None:
            _lanes().note_pause(root, code, None, "budget",
                                f"run cap {len(starts)}/{budget.cap}, next free {nxt or '?'}")
    return nxt


def budget_reset(root, code, reason, environ=None, route_file=None):
    """v26 `budget reset`: the recorded reset of a tree's run window, on the
    operator's word only. Refuses inside a headless child and on an empty
    reason. Under the budget lock: archives the in-window starts to
    headless_budget.reset-<date>.json beside the budget file, writes a
    `cap-reset` ledger line (count before, window start, reason) and empties
    the window. headless_usage.jsonl is never touched. Returns the record."""
    env = os.environ if environ is None else environ
    # the child markers child_env() sets (fleet_board.is_headless reads the same)
    if env.get(BG_OFF_ENV) == "1" or env.get("FLEET_SUBAGENT_FIRST") == "off":
        raise Refused("budget reset is interactive only - a headless run never resets "
                      "its own cap", code="reset-headless")
    why = " ".join(str(reason or "").split())
    if not why:
        raise Refused("budget reset needs --reason (the operator's words)",
                      code="reset-no-reason")
    budget = tree_budget(root, code)
    with budget._lock():
        starts = budget._load()  # an unreadable file refuses (BudgetUnreadable)
        now = budget.clock()
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        arc = budget.path.with_name(f"headless_budget.reset-{day}.json")
        prior = []
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            prior = json.loads(arc.read_text(encoding="ascii"))["resets"]
        rec = {"ts": _iso(now), "tree": str(code), "count": len(starts), "cap": budget.cap,
               "window_start": _iso(now - budget.window), "reason": why[:200],
               "starts": starts}
        _atomic_write(arc, json.dumps({"resets": [*prior, rec]}, indent=1) + "\n")
        _atomic_write(budget.path, json.dumps({"starts": []}))
    _ledger("cap-reset", route_file, tree=str(code), count=len(starts), cap=budget.cap,
            window_start=rec["window_start"], reason=why[:200])
    return {k: v for k, v in rec.items() if k != "starts"}


def _finish(root, code, budget, line, limit=False):
    # v26 RM-798: the MAIN checkout's ledger, also for a spawn from a worktree.
    log = _ledger_root(root) / USAGE_REL
    with contextlib.suppress(OSError):
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="ascii", newline="\n") as fh:
            fh.write(json.dumps(line) + "\n")
    fb = bool(line.get("fallback"))
    if limit:  # v20: the run that hit a usage limit ends "limit" (no in-run retry)
        _status_quietly(root, code, "limit", "Turn Limit Reached", budget, time.time(),
                        reason="usage limit (%s)" % (line.get("limit") or "unknown"),
                        route=line.get("route"), fallback=fb)
    else:
        _status_quietly(root, code, "idle", "Idle", budget, time.time(),
                        route=line.get("route") if fb else None, fallback=fb)


def _secs(value):
    """A timeout rendered from numbers only for a Refused message; anything
    that is not a number reads 'the default wait'."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "the default wait"
    return f"{value:g}s"


SENTINELS_REL = Path("ops") / "stop_sentinels.json"


def stop_sentinel_hit(root):
    """v19 (CS FIX 2026-10-18-1213 item 1): the first stop sentinel the tree
    declares in ops/stop_sentinels.json {"paths": [rel, ...]} that exists
    (any entry, dangling links too), else None. No file = no sentinels. An
    unreadable file or a path outside the tree raises Refused (fail closed)."""
    path = Path(root) / SENTINELS_REL
    if not os.path.lexists(path):
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        rels = doc["paths"]
        if not isinstance(rels, list) or not all(isinstance(r, str) and r for r in rels):
            raise ValueError("paths")
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        raise Refused(f"{SENTINELS_REL.as_posix()} unreadable - fail closed",
                      code="halted") from None
    for rel in rels:
        rp = Path(rel)
        if rp.is_absolute() or rp.drive or ".." in rp.parts:
            raise Refused(f"stop sentinel path outside the tree: {rel}", code="halted")
        if os.path.lexists(Path(root) / rp):
            return rel
    return None


def spawn(root, code, prompt, note="", writes_code=False, bare=False,
          rules_file=None, timeout=3600, extra=(), run=None,
          url_source=base_url, connect=socket.create_connection,
          exe_source=claude_exe, cwd=None, stdin=False, return_stderr=False,
          persist=False, session_id=None, resume=None, model=None, effort=None,
          setting_sources=DEFAULT_SOURCES, floors_in_hooks=False, pin=None,
          log_path=None, halt_file=None, governor=None, governor_timeout=None,
          governor_root=None, governor_since=None, kind=None, stdin_data=None,
          slot_id=None, progress_task=None, route_source=None, unit_id=None,
          min_free_ram_mb=None, suite_idle=False, claim_clock=None):
    """Start ONE headless run and wait for it. Returns the usage line (dict)
    plus "result" (and "stderr" when return_stderr). Raises Refused, before
    anything starts, when the fleet rules forbid it; the status file then reads
    refused / halted / limit. A timeout returns a line with error "timeout" and
    rc None after the process tree is killed. Budget, status and usage files
    live under root; the child runs in cwd (default root). governor="queued" or
    "interactive" holds one machine-wide slot for the run (v6); a slot not won
    within governor_timeout seconds raises Refused and nothing starts; a caller
    that retries passes governor_since (its first ask) so it keeps its age. A
    lane run inside fleet_lanes.run_lane takes its ONE slot here, nowhere else.
    kind (v8) labels the run build / inbox / triage in the usage line.
    stdin_data (v10) keeps the prompt in argv and feeds this text on stdin
    (it cannot be combined with stdin=True). An OSError before the run starts
    (unreadable registry, unwritable status dir, ...) is raised as Refused.
    v16: an empty or blank note label refuses (code "empty-note") before
    anything starts (v18: so does a missing kind, code "no-kind"); slot_id
    (a lane / slot id) is the usage row's "slot",
    else the governor slot's name, else null. When the run ends, however it
    ends, every progress row the child process owned and the progress_task
    row (when given) that still say running are written as failed.
    v19.1: the route file is read first, fresh, on every call (route_source is
    a tests-only hook; the CLI never passes it). v20 (LANE-95): unit_id names
    the resumable unit the run works on; the usage line records it as "unit".
    v30 (DRIVE-REAPER): min_free_ram_mb (a drive passes DRIVE_MIN_FREE_RAM_MB)
    and suite_idle=True refuse with Blocked ("low-ram" / "suite-busy", status
    "blocked") when free RAM is short or a whole suite runs in this tree;
    checked before the governor and again once its slot is won. Defaults off.
    v35 (KITROLL-RESPONDER-RACE): an inbox / triage / order run on a note
    tonight's kit rollout claimed for this tree refuses, code "rollout-claim"
    (check_rollout_claim; claim_clock is a tests-only hook)."""
    root = Path(root)
    route_source = read_route if route_source is None else route_source
    budget = tree_budget(root, code)
    run = _run if run is None else run
    if halt_file and os.path.lexists(halt_file):  # any entry halts, dangling links too
        _status_quietly(root, code, "halted", "Halted", budget)
        raise Refused("halt file present")
    try:
        hit = stop_sentinel_hit(root)
    except Refused as sentinel_exc:  # v21 (CS 2356 item 5): its own shape
        _status_quietly(root, code, "halted", "Halted", budget)
        raise Refused(str(sentinel_exc), code="halted") from None
    if hit:
        _status_quietly(root, code, "halted", "Halted", budget)
        raise Refused(f"stop sentinel present: {hit}", code="halted")
    try:
        primary = route_source()
        # v20 ACCT-FALLBACK: the state is read fresh too; an armed fallback whose
        # 7-day trigger fired moves this spawn to the other route until the reset.
        primary = as_accounts(primary)
        route, falling_back = effective_route(primary)
        if not str(note or "").strip():
            raise Refused("empty note label - every run names its note or task",
                          code="empty-note")
        if kind is None:
            raise Refused(f"no kind - every run names its kind, one of {KINDS}",
                          code="no-kind")
        check_door(bare, extra, floors_in_hooks)
        check_drive_room(root, cwd, min_free_ram_mb, suite_idle)
        run_kind(note, kind)  # an unknown kind refuses before anything starts
        check_rollout_claim(code, note, kind, claim_clock() if claim_clock else None)
        check_quiet_window(root, code, note, kind,
                           now=claim_clock() if claim_clock else None)  # v36
        if model is None:  # v30 LANE-MODEL: the lane's default; explicit wins
            with contextlib.suppress(Exception):
                model = _lanes().lane_model(code, slot_id, note)
        model, effort = pick_model(writes_code, model), pick_effort(note, effort)
        if stdin and stdin_data is not None:
            raise Refused("stdin=True and stdin_data both feed stdin - pick one")
        if not stdin and len(prompt) > ARGV_PROMPT_MAX:
            raise Refused(f"prompt over {ARGV_PROMPT_MAX} chars in argv - pass stdin=True")
        url = url_source()
        host, port = check_url(url, pin)  # both routes: the variable is the kill switch
        degraded = False
        if route["mode"] == "single":
            if bare:
                # v22 (KIT-V22-BARE): --bare reads no OAuth and the single route
                # has no proxy to swap in the pinned key, so a bare child could
                # not authenticate. It is DEGRADED to the other lean form of
                # FLEET-COMMON 10 (strict MCP + project settings), which loads
                # the tree's hooks too - never fewer floors than --bare. The
                # rules file still reaches the child; the usage line says so.
                bare, degraded = False, True
                if rules_file:
                    extra = [*extra, "--append-system-prompt-file", str(rules_file)]
        else:
            probe(host, port, connect=connect)
            # v26: a pinned proxy entry = the variable's origin + /tc-acct/<uuid>
            url = entry_url(route, url, host, port)
        argv = build_argv(exe_source(), prompt, model, effort, bare, rules_file, extra,
                          stdin=stdin, persist=persist, setting_sources=setting_sources,
                          output_format="stream-json" if log_path else "json",
                          session_id=session_id, resume=resume)
        slot_cm = _governor(root, code, governor, governor_timeout, governor_root,
                            budget, note, governor_since)
    except Refused as exc:
        _refused_status(root, code, budget, exc)
        raise
    except OSError as exc:
        _status_quietly(root, code, "refused", REFUSED_TASK, budget)
        raise Refused(f"start failed: {exc.__class__.__name__}") from None
    with contextlib.ExitStack() as slot_stack:
        try:
            slot = slot_stack.enter_context(slot_cm)
        except _lanes().SlotTimeout:
            _status_quietly(root, code, "backoff", "Backing Off", budget)
            raise Refused(f"no governor slot within {_secs(governor_timeout)}",
                          code=SLOT_TIMEOUT_CODE) from None
        if min_free_ram_mb is not None or suite_idle:
            try:  # v30: a governor wait can be long - read the room again
                check_drive_room(root, cwd, min_free_ram_mb, suite_idle)
            except Refused as room_exc:  # its own shape (CS 2356 item 5 pin)
                _refused_status(root, code, budget, room_exc)
                raise
        return _spawn_slotted(root, code, prompt, note, bare, budget, run, url, argv,
                              model, effort, cwd, stdin, timeout, log_path,
                              return_stderr, slot, kind, stdin_data, slot_id,
                              progress_task, route, (primary, falling_back, route, url), unit_id,
                              degraded)


def _spawn_slotted(root, code, prompt, note, bare, budget, run, url, argv, model,
                   effort, cwd, stdin, timeout, log_path, return_stderr, slot,
                   kind=None, stdin_data=None, slot_id=None, progress_task=None,
                   route=None, fb=(None, False), unit_id=None, degraded=False):
    """The v5 run body, entered only once a governor slot (if any) is held."""
    try:
        counted = budget.start()
    except Refused:
        _status_quietly(root, code, "refused", REFUSED_TASK, budget)
        raise
    except OSError as exc:
        _status_quietly(root, code, "refused", REFUSED_TASK, budget)
        raise Refused(f"budget write failed: {exc.__class__.__name__}",
                      code="budget-write-failed") from None
    if not counted:
        # v26 KIT-VW-RUNCAP: a cap hit refuses, one cap-hit line on the machine
        # ledger, status refused "run cap" with the next free time.
        nxt = cap_hit(code, budget)
        _status_quietly(root, code, "refused", REFUSED_TASK, budget,
                        reason=f"run cap {budget.used()}/{budget.cap}, next free {nxt or '?'}")
        raise Refused(f"run budget exhausted ({budget.used()}/{budget.cap})",
                      code="budget-spent")
    started = time.time()
    mode = route["mode"] if route else None
    _status_quietly(root, code, "running", "Running Session", budget, started, route=mode,
                    entry=route.get("entry") if route else None,
                    fallback=fb[1])
    kw = {"cwd": str(Path(cwd) if cwd else root),
          "env": child_env(url, bare, route=route, code=code),
          "text": True, "encoding": "utf-8", "errors": "replace", "timeout": timeout,
          "creationflags": _NO_WINDOW}
    if stdin:
        kw["input"] = prompt
    elif stdin_data is not None:
        kw["input"] = stdin_data
    slot_name = slot_id if slot_id not in (None, "") else (Path(slot).name if slot else None)
    marked = {"ok": None}
    child = {"pid": None}
    if run is _run or _accepts_on_start(run):
        if slot:
            marked["ok"] = False

        def _mark(pid):
            child["pid"] = pid
            if slot:
                _lanes().mark_child(slot, pid)
                marked["ok"] = True
        kw["on_start"] = _mark
    try:
        return _spawn_body(root, code, note, bare, budget, run, argv, model, effort,
                           log_path, return_stderr, slot, kind, slot_name, kw, marked,
                           started, mode, fb, unit_id, degraded)
    finally:
        _close_child_rows(root, cwd, child["pid"], progress_task)


def _close_child_rows(root, cwd, pid, progress_task):
    """v16: never leave a finished run's progress rows saying running."""
    tops = []
    for top in (root, cwd):
        if top:
            with contextlib.suppress(OSError):
                m = main_checkout(top)
                if m not in tops:
                    tops.append(m)
    for top in tops:
        with contextlib.suppress(OSError, ValueError):
            if pid:
                close_owned_progress(top, pid)
    if progress_task and tops:
        with contextlib.suppress(OSError, ValueError):
            close_progress(tops[-1] if cwd else tops[0], progress_task)


def _entry_fields(line, fb):
    """v26: usage line "entry" (1-based position) and "pinned" - never the pin."""
    ent = fb[2] if len(fb) > 2 else None
    line["entry"] = ent.get("entry") if isinstance(ent, dict) else None
    line["pinned"] = bool(ent.get("pin")) if isinstance(ent, dict) else False
    return line


def _spawn_body(root, code, note, bare, budget, run, argv, model, effort, log_path,
                return_stderr, slot, kind, slot_name, kw, marked, started, route=None,
                fb=(None, False), unit_id=None, degraded=False):
    proc, error = None, None
    try:
        with contextlib.ExitStack() as stack:
            if log_path:
                Path(log_path).parent.mkdir(parents=True, exist_ok=True)
                kw["stdout"] = stack.enter_context(
                    Path(log_path).open("w", encoding="utf-8", newline="\n"))
                kw["stderr"] = subprocess.PIPE
            else:
                kw["capture_output"] = True
            proc = run(argv, **kw)
    except subprocess.TimeoutExpired:
        error = "timeout"
    except BaseException as exc:
        _finish(root, code, budget, _entry_fields(
            usage_line(None, code, note, model, effort, bare, None, time.time() - started,
                       type(exc).__name__, kind, slot_name, route, fb[1], unit_id), fb))
        raise
    if log_path:
        result = _result_from_log(log_path)
    else:
        result = _json_or_none(getattr(proc, "stdout", None))
    rc = getattr(proc, "returncode", None) if proc is not None else None
    run_error = error  # None, or the run never finished ("timeout")
    if run_error is None and rc not in (0, None):
        # v27 KIT-HEADLESS-STDERR: a failed run's row names why (stderr tail);
        # v31 FI-A3 rewrites it below as "<cause>; rc <n>; <detail>".
        error = stderr_tail(getattr(proc, "stderr", None)) or f"rc {rc}"
    partial = _partial_usage(log_path) if log_path and run_error and result is None else None
    line = usage_line({"usage": partial} if partial else result, code, note, model, effort,
                      bare, rc, time.time() - started, error, kind, slot_name, route, fb[1],
                      unit_id)
    if partial:
        line["partial"] = True  # v30 RSC-3: tokens seen so far; never a price
    line["governor_slot"] = Path(slot).name if slot else None
    _entry_fields(line, fb)
    if degraded:
        line["bare_degraded"] = True  # v22: asked --bare, ran lean on single
    if kw.get("env", {}).get(TMPDIR_ENV):
        line["tmpdir"] = kw["env"][TMPDIR_ENV]  # v22: the child's temp root
    line["child_marked"] = marked["ok"]
    cls = None
    if run_error is None and proc is not None and (rc not in (0, None) or line["is_error"]):
        # v20: the child's OWN limit message (result text, then stderr) - only of
        # a failed run; a timeout or a successful run's text is never read.
        res = result.get("result") if isinstance(result, dict) else None
        err = getattr(proc, "stderr", None)
        text = "\n".join(x for x in (res, err) if isinstance(x, str))
        cls = classify_limit(text)
        if not (cls and cls.get("window") == "7d") and proxy_text_seen(text):
            # v30 ROUTE-FALLBACK-NOMOVE: the proxy's own pinned 429 hides the
            # window; only its quota record, cross-checked live, confirms it.
            got, why = None, "status-unreachable"
            with contextlib.suppress(Exception):
                got, why = proxy_probe(fb[0], fb[2] if len(fb) > 2 else None,
                                       fb[3] if len(fb) > 3 else None)
            if got:
                cls = got
                line["limit_source"] = "proxy-status"
            else:
                line["limit_probe"] = why
                if not cls:
                    line["limit"] = "unknown"
    if run_error is None and proc is not None and rc not in (0, None):
        # v31 FI-A3: the cause first, rc second, then the detail.
        res = result.get("result") if isinstance(result, dict) else None
        err = getattr(proc, "stderr", None)
        err = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
        line["cause"] = classify_cause(
            "\n".join(x for x in (err, res) if isinstance(x, str)), cls)
        line["error"] = cause_error(line["cause"], rc, err, res)
    if cls:
        line["limit"] = cls["window"] or "unknown"
        with contextlib.suppress(OSError, Refused):
            _limit_after_run(fb[0], fb[1], cls,
                             entry=(fb[2] or {}).get("entry") if len(fb) > 2 else None)
    _finish(root, code, budget, line, limit=bool(cls))
    line["result"] = result.get("result") if isinstance(result, dict) else None
    line["receipt"] = result if isinstance(result, dict) else None
    if return_stderr:
        line["stderr"] = getattr(proc, "stderr", None) if proc is not None else None
    return line


# ---------------------------------------------------------------- CLI (v10)

CLI_OK, CLI_USAGE, CLI_REFUSED, CLI_TIMEOUT = 0, 2, 3, 4
_ARM = "<arm>"  # v26: the bare --fallback switch (never a valid mode)
PERMISSION_MODES = ("acceptEdits", "bypassPermissions", "default", "dontAsk", "plan")


def main(argv=None, spawn_fn=None, stdin=None, stdout=None):
    """`python fleet_headless.py spawn --root R --code C --note N [options]`
    for callers that are not Python (CS 0224). v11: --permission-mode MODE
    (one of PERMISSION_MODES) is the only pass-through flag. The prompt comes from
    --prompt-file, else stdin. Prints the usage line as one JSON line. Exit
    0 ran, 2 bad arguments, 3 Refused, 4 timeout. Every fleet rule applies
    exactly as for spawn(); no flag or variable bypasses the proxy or the door."""
    import argparse
    ap = argparse.ArgumentParser(prog="fleet_headless.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("spawn")
    sp.add_argument("--root", required=True)
    sp.add_argument("--code", required=True)
    sp.add_argument("--note", required=True)
    sp.add_argument("--kind", choices=KINDS, required=True)
    sp.add_argument("--effort", choices=EFFORTS)
    sp.add_argument("--model")
    sp.add_argument("--writes-code", action="store_true")
    sp.add_argument("--timeout", type=int, default=3600)
    sp.add_argument("--cwd")
    sp.add_argument("--floors-in-hooks", action="store_true")
    sp.add_argument("--prompt-file")
    sp.add_argument("--permission-mode", choices=PERMISSION_MODES)
    sp.add_argument("--slot")
    sp.add_argument("--progress-task")
    sp.add_argument("--unit")
    rp = sub.add_parser("route")
    rsub = rp.add_subparsers(dest="rcmd", required=True)
    rsub.add_parser("show")
    rs = rsub.add_parser("set")
    rs.add_argument("mode", nargs="?")
    rs.add_argument("--config-dir")
    # v26: with --account, --fallback is a bare switch; with a mode, the v20 value
    rs.add_argument("--fallback", nargs="?", const=_ARM)
    rs.add_argument("--no-fallback", action="store_true")
    rs.add_argument("--account", action="append", default=[],
                    help="proxy | proxy:<uuid> | config:<dir>, in list order (1-3)")
    bp = sub.add_parser("budget")
    bsub = bp.add_subparsers(dest="bcmd", required=True)
    bs = bsub.add_parser("show")
    bs.add_argument("--root", default=".")
    bs.add_argument("--code", required=True)
    br = bsub.add_parser("reset")
    br.add_argument("--root", default=".")
    br.add_argument("--code", required=True)
    br.add_argument("--reason", required=True)
    pp = sub.add_parser("progress")
    pp.add_argument("--root", required=True)
    pp.add_argument("--task", required=True)
    pp.add_argument("--pct", type=int, required=True)
    pp.add_argument("--step", required=True)
    pp.add_argument("--eta-s", type=int)
    pp.add_argument("--status", choices=PROGRESS_STATES, required=True)
    pp.add_argument("--reason")
    pp.add_argument("--owner", type=int)
    ag = sub.add_parser("agents")  # v31 MF-4: warnings only, always exit 0
    ag.add_argument("--root", default=".")
    try:
        args = ap.parse_args(argv)
    except SystemExit:
        return CLI_USAGE
    out = stdout or sys.stdout
    if args.cmd == "agents":
        warns = agent_pin_warnings(args.root)
        print("\n".join(warns) if warns else "MF-4: every agent file pins model and effort",
              file=out)
        return CLI_OK
    if args.cmd == "route":
        # v19.1: the only writer of the route file. Never prints the path.
        if args.rcmd == "set":
            try:
                if args.fallback and args.no_fallback:
                    raise _route_invalid("--fallback and --no-fallback together")
                if args.account:
                    # v26 KIT-ROUTE-ACCOUNTS: an ordered list, v1 written when it fits
                    if args.mode is not None or args.config_dir is not None:
                        raise _route_invalid("--account takes no mode or --config-dir")
                    if args.fallback not in (None, _ARM):
                        raise _route_invalid("with --account, --fallback takes no value")
                    write_accounts([parse_account(a) for a in args.account],
                                   armed=args.fallback == _ARM)
                else:
                    if args.mode not in ROUTE_MODES:
                        raise _route_invalid("route set takes split, single or --account")
                    if args.fallback == _ARM or (
                            args.fallback is not None and args.fallback not in ROUTE_MODES):
                        raise _route_invalid("--fallback must name split or single")
                    # v20: --config-dir names the account dir of whichever route is
                    # single (the primary, else an armed single fallback).
                    single_fb = args.fallback == "single" and args.mode == "split"
                    write_route(args.mode, None if single_fb else args.config_dir,
                                fallback=args.fallback,
                                fallback_config_dir=args.config_dir if single_fb else None)
            except Refused as exc:
                log_route_refusal("route set --account" if args.account else
                                  "route set " + str(args.mode), exc,
                                  armed=args.fallback is not None)
                print(json.dumps({"error": str(exc)[:200], "code": exc.code}), file=out)
                return CLI_USAGE
            except OSError as exc:
                print(json.dumps({"error": "route write failed: " + exc.__class__.__name__}),
                      file=out)
                return CLI_USAGE
        doc = route_show()
        print(json.dumps(doc), file=out)
        return CLI_OK if doc["valid"] else 1
    if args.cmd == "budget":
        try:
            if args.bcmd == "reset":
                doc = budget_reset(args.root, args.code, args.reason)
            else:
                b = tree_budget(args.root, args.code)
                doc = {"tree": args.code, "count": b.used(), "cap": b.cap,
                       "next_free": _iso(b.frees_at())}
        except Refused as exc:
            print(json.dumps({"refused": str(exc)[:200], "code": exc.code}), file=out)
            return CLI_REFUSED
        except OSError as exc:
            print(json.dumps({"error": exc.__class__.__name__}), file=out)
            return CLI_USAGE
        print(json.dumps(doc), file=out)
        return CLI_OK
    if args.cmd == "progress":
        try:
            doc = write_progress(args.root, args.task, args.pct, args.step, args.eta_s,
                                 args.status, reason=args.reason, owner=args.owner)
        except (ValueError, OSError) as exc:
            print(json.dumps({"error": exc.__class__.__name__}), file=out)
            return CLI_USAGE
        print(json.dumps(doc), file=out)
        return CLI_OK
    if not args.note.strip():
        print(json.dumps({"error": "empty --note"}), file=out)
        return CLI_USAGE
    try:
        if args.prompt_file:
            prompt = Path(args.prompt_file).read_text(encoding="utf-8")
        else:
            prompt = (stdin or sys.stdin).read()
    except (OSError, UnicodeDecodeError) as exc:
        print(json.dumps({"error": f"prompt unreadable: {exc.__class__.__name__}"}), file=out)
        return CLI_USAGE
    if not prompt.strip():
        print(json.dumps({"error": "empty prompt"}), file=out)
        return CLI_USAGE
    try:
        line = (spawn_fn or spawn)(
            args.root, args.code, prompt, note=args.note, writes_code=args.writes_code,
            timeout=args.timeout, cwd=args.cwd, stdin=len(prompt) > ARGV_PROMPT_MAX,
            model=args.model, effort=args.effort, floors_in_hooks=args.floors_in_hooks,
            kind=args.kind, **({"slot_id": args.slot} if args.slot else {}),
            **({"progress_task": args.progress_task} if args.progress_task else {}),
            **({"unit_id": args.unit} if args.unit else {}),
            extra=("--permission-mode", args.permission_mode) if args.permission_mode else ())
    except Refused as exc:
        print(json.dumps({"refused": str(exc), "code": getattr(exc, "code", "refused")}),
              file=out)
        return CLI_REFUSED
    print(json.dumps(line), file=out)
    return CLI_TIMEOUT if line.get("error") == "timeout" else CLI_OK


if __name__ == "__main__":
    sys.exit(main())
