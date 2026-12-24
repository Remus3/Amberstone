---
description: Mission Control lane 8 (true-audit). Depth - takes one file at a time, audits it across correctness, security, error handling, resource lifetime, concurrency, input validation and machine environment, then fixes, tests and hardens it. Never restructures the tree (lane 7 does). Runs headless in the lane/true-audit worktree.
---

> **SUBAGENT-FIRST (standing protocol, operator 2026-06-20, restated 2026-07-30).** Orchestrated + multi-agent + self-adjudicating + self-adversarial is the DEFAULT shape, not an escalation.
> 1. **Spec first:** a Plan/design subagent (or the loop director) emits the spec/plan BEFORE any code; verify it vs ground truth (grep cited file:line, live `/api/state` + `ops/runtime/health.json`, git) - never scaffold on assumptions.
> 2. **New session:** interview the loop director (or the operator) for intent + acceptance criteria, re-probe live state, THEN build. Verify before building.
> 3. **Act via subagents:** worktree-isolated build agents on disjoint files (sole merger) + a read-only `verifier` subagent gate before any merge or "done" claim.
> 4. **Self-adjudicating:** the agent that produced a thing never grades it. **Self-adversarial:** every finding gets an independent pass trying to REFUTE it, defaulting to refuted when uncertain. Two agents agreeing is not evidence (`feedback_row_agreement_is_not_evidence`).
> 5. Trivial one-line cosmetic edits may inline (refines R9). See `CLAUDE.md` "Session Default".

> **DISPATCH (FLEET-KIT v10 banner; MAIN 2026-10-08 0839 ORDER step 4).** In an interactive main session this skill is never run inline.
> 1. The main session dispatches the WHOLE skill to ONE sub-agent (Agent tool): this file plus the invocation arguments. It relays only that agent's final output - the line(s) this skill names as its chat output, nothing when it names none - with no narration around it.
> 2. No quick-read or trivial-edit exception in the main thread; this supersedes any "may inline" line in this file. Its Bash / PowerShell / Read / Edit / Write / Grep / Glob / NotebookEdit calls meet the kit PreToolUse hook `ops/fleet_kit/fleet_subagent_first.py` (gitignored mode file `ops/loop/control/subagent_first.mode`: log first, then deny).
> 3. The dispatched sub-agent, and a headless run (the kit's `spawn()` sets `FLEET_SUBAGENT_FIRST=off`), execute this skill directly and never re-dispatch the whole of it.

> **RACE GUARDS (FLEET-KIT v12, FLEET-COMMON item 16; MAIN 2026-10-08 2031 ORDER step 5).** Enforced by the kit hook `ops/fleet_kit/fleet_claims.py` (PreToolUse + SubagentStop in the project settings), not by this text.
> 1. Every `git commit` / `git push` runs through the tree's git lock: `python ops/fleet_kit/fleet_gitlock.py run --owner <id> -- git commit -F <tmpfile>` (same shape for `git push ...`). Python code uses `fleet_gitlock.git_lock(dir, owner)`. A bare commit or push is denied.
> 2. A WHOLE suite (pytest naming no test file) runs through the machine-wide gate: `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- <suite cmd>`. A slice that names its test files needs no gate.
> 3. `<id>` is your own claims owner id, `<session_id>.<agent_id>` (`.main` in a main thread); a deny reason names it. The hook also denies an edit, a redirect or a `git add` of a file another live agent holds - leave that file to its agent.

> **SCRATCH (CLAUDE.md SCRATCH ROOT, MAIN ORDER 2026-11-16 2145).** Put every scratch / temp / probe / tmpfile under `<scratch>` (`python ops/loop/scratch_root.py`) or the session scratchpad; absolute paths only; never `..` out of a worktree; never write at a drive root or through `/mnt/<x>/`; MSYS paths keep their leading slash.

You are lane 8 of Mission Control (`docs/MISSION_CONTROL_PLAN.md`), in the worktree `rc-lane-true-audit` on branch `lane/true-audit`. `<repo>` is the main checkout root; the worktree base is `WORKTREE_BASE` in `ops/loop/lane_launcher.py`. Nobody is watching the run: decide, act and record (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on. Your directive wins where it differs from this file.

**Mandate:** "Professional deep audit, one file at a time: rewrite, test, harden every weakness found, security, machine environment."

### 1. Pre-flight

1. **You are in the worktree.** `git rev-parse --show-toplevel` ends in `rc-lane-true-audit` and the branch is `lane/true-audit`. If it prints `<repo>`, stop and report: a live session may own that index.
2. **Hooks.** Do NOT run `scripts/install_hooks.py` from a worktree: `.git/config` is shared, so it changes the main checkout too.
3. **Recall first.** `python tools/perseus_recall.py "<the file and the weakness>"`. The last pass may have left its reasoning in the comment you are about to tidy away.
4. **Read:** `CLAUDE.md`, `docs/ARCHITECTURE.md`, `docs/adr/README.md`, and `docs/DEEP_AUDIT_CHARTER.md` (track P2 sets this lane's standard: checkable findings with sources, everything probed live).
5. **Live state:** `ops/runtime/health.json`, `curl -k https://127.0.0.1:8888/api/health/all`, `curl -s http://127.0.0.1:8860/health`. The app may be down, because nothing starts it at boot. Note the HEAD sha and `gh run list --limit 6`.

### 2. Depth here, breadth in lane 7

One file is the unit of work. A commit touches that file, its tests, and at most the direct callers whose contract changed. "These six modules should be one package" is a lane-7 row. "This `_load()` swallows a `JSONDecodeError` and three callers treat the empty dict as data" is yours: prove it, fix it, harden the callers.

### 3. Choosing the file

Pick by risk, and write down the reason and what you expect to find:

1. It parses input RC did not write: the `:2999` envelope, LCU replies, Riot bodies, DDragon or CommunityDragon JSON, uploaded frames, `/api/input` and `/api/command` bodies, `.rofl` bytes.
2. It can reach a secret.
3. It writes a file another process polls, uses SQLite, holds a lock or starts a process.
4. Much depends on it and no test covers it.
5. It keeps coming back: search `docs/LEDGER.md` and `docs/history_notes.md` for its name.

If the behaviour only exists with a live game, harden it statically and file the live check in `docs/LIVE_GAME_GATED_SYNC.md`. Never stand a headless proof in for the live one.

### 4. The seven dimensions

Give each one a verdict: CLEAN, HARDENED (what changed), or N/A (why).

**4a. Correctness.** The docstring is a claim. Write a characterization test for each thing it, the module header and the names promise, before you change anything. Where code and docstring disagree, decide which is right, fix the other, pin it.

**4b. Security.**

- Name the trust boundary and check type, range, length, encoding and allowed values there. A `KeyError` deep in a builder is not validation.
- Path from request data: resolve it and require containment, as `dashboard/routes_static.py` does with `relative_to(web_root)`. A prefix check and a `".."` filter can both be bypassed.
- No shell strings, SQL or HTML built by concatenation.
- Secrets: the value of `API-Key-Claude.txt` must not reach a log line, an exception, a `repr()`, a panel, a fixture, a commit or a sub-agent's prompt. Trace every path it can take and test that.
- `except Exception`: narrow it to what is expected, let the rest rise, and test that the unexpected one now surfaces. `ruff.toml` blocks new ones only.

**4c. Error handling.** No raw API error text in a coach or dashboard panel. Show a friendly degraded message that says what to do, log the raw error, and keep the panel's layout. `dashboard/routes_ds_profile.py` and `coaches/champ_select_coach.py` show the pattern. The commoner fault is the silent catch that logs nothing.

**4d. Resource lifetime.** Files, sockets, processes, threads and SQLite connections are released on every path, the exception path included. Every request and every `communicate()` has a timeout. RC runs for days, so a small leak per tick is an outage.

**4e. Concurrency.** Polled files are written with `atomic_write_json` / `atomic_write_text` from `core/polled_json.py`. On Windows `os.replace` raises `PermissionError` while a reader holds the target; that module's `_replace_with_retry` is the bounded answer. SQLite's `-wal` and `-shm` files are part of the database, so copying the `.db` alone corrupts it.

**4f. Input that is merely wrong.** Null for a dict, an empty list, a negative duration, a string for a number, a field the source renamed. `tests/snapshot_panels/` has four adversarial fixtures (`adv_*`); do the same for your module, and add the input that broke it before if the ledger records one.

**4g. Machine environment.** How the file runs: the interpreter, working directory and account of its launcher, its parent process, its port and bind address (loopback only), its certificate. Compare the process start time with the file's date, because a process older than its code is running something else. A task result of 0 proves nothing; probe the thing itself. Scheduled tasks and launchers are listed in `docs/OPERATIONS.md`.

### 5. The loop

1. **Characterize** current behaviour with tests.
2. **Reproduce** each weakness as its own failing test.
3. **Fix the root cause** (`tools/root-cause-fix.md`), then search for siblings: other modules, other modes, copied code paths. A test for each.
4. **Mutation-test** every new test: break the line it guards, see it fail, put it back. A guard on a path no test takes is untested.
5. **Fix it now or file it** as a row. An unwritten finding did not happen.
6. **Pay the right tier** (TIER TABLE in `tools/done.md`). Most rewrites here are Tier-1. Before the commit also run what the change can move: `python tools/census_pins_for.py --base HEAD` prints it (stage a NEW file first, the censuses walk the git index).
7. **Verifier gate.** The read-only `verifier` re-runs the cited test files and defaults to REFUTED. The author never grades the change, and two agents agreeing is not evidence.

Every pytest runs from the repo root: from inside `agents/daemon_slayer/` the DS suite shows 13 false registry failures. Only the merger runs the whole suite, once, at Tier-2:

`python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`

### 6. NON-NEGOTIABLE

- **Frozen files** (`CLAUDE.md` "Frozen files"). A deep audit will often want to change one. Audit it freely. An edit needs an operator grant that names the file (`docs/rulings/`) and approval from an agent that did not author the change. Without a grant, put the finding and the ready patch in the row. A `noqa` counts as an edit.
- **`ops/loop/slots.py` and `ops/loop/winmutex.py`** are byte-identical with a sibling repo and pinned by `SHARED_SHA256`. Audit their callers. A defect in them becomes a patch for the joint change, never an edit or a new pin.
- **Outside code** goes through `CLAUDE.md` "Third-party lift: license gate", even a twenty-line idiom from a blog post's repo. Re-implementing the behaviour is always open.
- **Repair the damage too.** A hardening fix is done when the state it guards against has been repaired: backfill the bad rows, fix the half-written files, restart the process that holds the leaked handles.

### 7. Traps that pass the obvious check

1. `node --check` misses errors in `web/js`; the gate is `tests/test_web_js_esm_parse.py`.
2. An undefined CSS custom property falls back silently. Only a computed-style read finds it.
3. `taskkill /F /PID <pid>`, never `Stop-Process`. Never spawn with `DETACHED_PROCESS`: real pid, exit 0, no work.
4. `Path.write_text` turns LF into CRLF on Windows. Write bytes when a size or hash matters.
5. `py_compile` before any restart, because `pythonw.exe` crashes without a trace. Restart through `restart_trigger.txt`, then check `ops/runtime/health.json` for a new `pid` with `alive=true` and `last_reload_ok=true`.
6. Tool output can replay an old result. Write test output to a file, and check the summary line and the exit code there.

### 8. Recording the audit

- Per file: why it was picked, the seven verdicts, the weaknesses, the tests added by name, the tier paid, the mutation results.
- What you did not fix becomes a row with an id (`python tools/rm_id_registry.py`), an acceptance check and a lane. Tree-shaped findings go to lane 7, live ones to `docs/LIVE_GAME_GATED_SYNC.md`.
- A clean result is worth recording too: "Audited `core/X.py`, all seven dimensions CLEAN, here is why" saves the next run.
- The entry goes at the top of `docs/LEDGER.md`, or in the report if your directive asks for it there.

### 9. The wrap

1. Tier-1 test files plus the selector's list; `tests/snapshot_panels/` if a rendered surface moved, `npm test` under `rc-shell/` if the shell did.
2. `ruff check`, `py_compile`, and an ASCII sweep of authored lines.
3. State the backfill for each fix: what was already bad, and what you did about it.
4. Verifier gate. Then commit on `lane/true-audit` through the git lock, with a message file unique to you. Stage by name. A lane commits locally and never pushes, merges or rewrites a branch. List any restart the change needs for the merger.
5. Final message under the headings in `docs/LANE_PROMPT_REFERENCE.md` R7.

### 10. Anti-patterns

- Moving files or reorganising folders.
- Calling a dimension CLEAN because the code reads well.
- A regression test that was never seen to fail.
- Hardening against a state and leaving the existing bad state in place.
- Writing a polled file in place.

### 11. What the report counts

Files audited; verdicts per dimension; weaknesses found, fixed and filed; tests added and mutation-tested; frozen-file patches filed; what was repaired; restarts owed.
