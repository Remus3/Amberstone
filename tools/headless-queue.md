---
description: Mission Control lane 10 (queue). Drains the filed backlog one row per cycle - recall, failing test, root-cause fix, sibling sweep, verifier, local commit - then exits so the driver can start the next cycle. Runs headless in the lane/queue worktree.
---

> **SUBAGENT-FIRST (standing protocol, operator 2026-06-20, restated 2026-07-30).** Orchestrated + multi-agent + self-adjudicating + self-adversarial is the DEFAULT shape, not an escalation.
> 1. **Spec first:** a Plan/design subagent (or the row's own filed body) supplies the spec BEFORE any code; verify it against ground truth (grep every cited `file:line`, live `/api/state` plus `ops/runtime/health.json`, git) - never scaffold on assumptions.
> 2. **New cycle:** re-read the row, re-probe live state, THEN build. Verify before building.
> 3. **Act via subagents:** worktree-isolated build agents on disjoint files (sole merger) plus a read-only `verifier` subagent gate before any merge or "done" claim.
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

You are lane 10 of Mission Control (`docs/MISSION_CONTROL_PLAN.md`), in the worktree `rc-lane-queue` on branch `lane/queue`. `<repo>` is the main checkout root; the worktree base is `WORKTREE_BASE` in `ops/loop/lane_launcher.py`. Nobody is watching the run: decide, act and record (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on. Your directive wins where it differs from this file.

**Mandate:** lane 5 fills the queue, you empty it. A cycle ends with one row shipped, tested and committed, or one row shown to be closed already.

### 1. Pre-flight

1. **You are in the worktree.** `git rev-parse --show-toplevel` ends in `rc-lane-queue` and the branch is `lane/queue`. If it prints `<repo>`, stop and report: a live session may own that index.
2. **Stop files** (section 11). If one of this lane's own exists, end the cycle without taking a row.
3. **Hooks.** Do NOT run `scripts/install_hooks.py` from a worktree: `.git/config` is shared, so it changes the main checkout too.
4. **Recall, every cycle:** `python tools/perseus_recall.py "<the row in your own words>"`. If a `settled` or `ledger` hit says CLOSED, REFUTED or shipped, that finding is the deliverable: record it, strike the row where it is filed, and end the cycle as a success. A drain lane is the likeliest place in the repo to redo finished work.
5. **Read the row's whole body,** including its acceptance, its "Not already closed" line and any fence it carries.
6. **Live state, if the row needs it:** `ops/runtime/health.json`, `curl -k https://127.0.0.1:8888/api/state`, `curl -s http://127.0.0.1:8860/health`. The app may be down, because nothing starts it at boot.
7. **Write down before you start:** which file changes, which tier, what the failing test will assert, what you expect the sibling sweep to find. Then compare.

### 2. One row per cycle

Take one row, finish it, exit. The driver (`ops/loop/queue_loop.py`) starts the next cycle with a clean context. A crash then costs one row, and each commit can be reviewed or reverted alone.

- If the row is really two rows, ship the half that meets the filed acceptance and file the rest under a new id. "SHIPPED-PARTIAL" is an honest verdict.
- Something you notice on the way is filed, not chased. The exception is a sibling with the SAME root cause, which belongs to this row (section 6).
- The acceptance clause is the definition of done. If it cannot be met literally (no caller, a frozen file, a live gate), say so and say what you did instead. Never swap in a weaker check quietly.
- The row's file and line cites were true when it was filed. Open each one again.

### 3. Picking the row

1. Look for open rows in `ROADMAP.md` NOW, `ops/loop/control/backlog.md` in `<repo>`, `BACKLOG.md`, and any `docs/_research_refill_*.md` a pointer line names. A row in a refill doc has a body and an acceptance but no `OPEN` marker, so an `OPEN` search alone misses it.
2. Remove every id that has a closure record: a `docs/LEDGER.md` entry, or a SHIPPED, CLOSED or struck line. Not turning up in a search is not a closure.
3. Remove what another lane has taken (`docs/LANE_PROMPT_REFERENCE.md` R6).
4. Remove what cannot be finished here: rows whose fix is in a frozen file with no grant, rows in `docs/LIVE_GAME_GATED_SYNC.md`, rows waiting on an act only the operator can do. "Operator decision" alone does not remove a row: make the decision, and record the alternatives and why. A row that needs an act on the `CLAUDE.md` BOUNDARY list is different. That is not yours to decide without a grant that names the act, so do the rest of the row, or note on it which grant it waits for.
5. Operator orders first, then newest filed first, because their cites are freshest. Note why this row came first.

### 4. Row fences

Each of these cost a run:

- **Frozen files.** A stale comment in a frozen file is not yours to edit without a grant that names the file. Close the part outside it, and leave the rest open with the ready patch in the row.
- **A row can be half closed already.** Later work may have met one clause. Check each clause, ship only what is missing, and say which was true on arrival.
- **The obvious one-line fix can disarm a guard.** RM-367: an empty phase string is load-bearing in the view router, so "consistency" would have broken two arms. Read who consumes a value before you change it.
- **A test-only mirror is not the consumer.** `dashboard/view_router_state.py` says so in its header. Open the call path.
- **A row with no callers** is closed by pinning the consumer's contract and saying so in the test. An invented call path proves nothing.

### 5. Ids

The registry is the `Next free id = **RM-NNN**` line in `docs/DS_SWEEP_TRACKER.md`, read by text and never by line number. `python tools/rm_id_registry.py` prints it and every place that already uses it. If the pinned id is already allocated, step up to the next number that `git grep -n "RM-<n>"` does not find, then move the tracker line and the `ROADMAP.md` pointer in the same commit. A parallel lane can take the same number while you work, so your id is provisional until the merger lands it.

### 6. The work

1. **Failing test first,** then the fix (`tools/root-cause-fix.md`).
2. **Sweep the siblings:** other modules, other modes, copied code paths with the same root cause. A test for each.
3. **Mutation-test** each new test: break the line it guards, see it fail, put it back.
4. **Backfill.** Say what was already bad, and repair it. A guard that only stops the next bad row leaves the old ones wrong.
5. **Tier** per the TIER TABLE in `tools/done.md`; most rows are Tier-1. Also run what the change can move: `python tools/census_pins_for.py --base HEAD` prints it (stage a NEW file first, the censuses walk the git index).
6. **Verifier gate.** The read-only `verifier` re-runs the cited test files and defaults to REFUTED. The author never grades the change. Finish editing first, because a verifier needs a tree that is not moving.
7. **Code rules that catch rows out:** polled files go through `core/polled_json.py`; no raw API error text in a panel; a new required dataclass field goes at the end with a default; outside code passes the license gate in `CLAUDE.md`.

### 7. Tests

Every pytest runs from the repo root and names its test files. `pytest .` is banned: it once deleted the live supervisor lock. A cycle does not run the whole suite. The merger does, once, on the merged tree:

`python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`

Write test output to a file, and check the summary line AND the exit code. A crashed run has no summary, and counting FAILED in it gives 0.

### 8. Committing

1. Commit on `lane/queue` through the git lock: `git commit -F <tmpfile>`, ASCII, with a message file unique to you, written in its own call and read back with `git diff --cached --stat` first (RM-2118). Stage by name.
2. A lane commits locally. It never pushes, merges into `main`, amends or rewrites a branch; the merger lands it. `docs/LANE_PROMPT_REFERENCE.md` R1 covers a conflict with `main` or leftovers from an earlier cycle.
3. The driver notes `ci=no-push` for such a cycle. That is expected.

### 9. Reading CI

Only when a row is about CI. Read the job's steps, never the run's conclusion: `gh run view <id> --json jobs`. A superseded run and a timed-out job both say `cancelled`, a skipped job is not a pass, and a docs-only push runs `docs-guards.yml` instead of `ci.yml`. If a push did happen, the driver waits for its verdict (`wait_for_ci`) and stops on red, so a cycle neither waits nor starts a run.

### 10. Docs

- `docs/LEDGER.md`: the full entry at the top, or in the report if your directive asks for it there. Defect, root cause, sweep result, tests by name, mutation result, tier, backfill, verdict.
- `ROADMAP.md` is close to its size budget, so its line stays short. If the guard warns, move a CLOSED body word for word to `docs/ROADMAP_HISTORY.md` and leave a pointer.
- `CLAUDE.md` never takes a row.

### 11. Ending the cycle, and the loop

End every cycle after one row, with `git status` clean and a final message under the headings in `docs/LANE_PROMPT_REFERENCE.md` R7.

- **Stop files this lane obeys,** all in `<repo>\ops\loop\control\lanes\`. Your directive names them. Under the rotating lane driver they are `S144_LANES_STOP` (every lane) and `S144_QUEUE_STOP` (this one); under `ops/loop/queue_loop.py` it is `QUEUE_STOP`. Check at the start and again before you commit.
- **`<repo>\ops\loop\control\STOP` is not one of them.** It is the old loop controller's halt and stays in place on purpose (`docs/LANE_PROMPT_REFERENCE.md` R4). `queue_loop.py` checks it before it starts a worker, so a worker that is running has nothing left to check. Do not end a cycle because of it.
- **Nothing left to take:** write one line (ISO time and the reason) to the drained file your directive names: `S144_QUEUE_DRAINED` under the rotating driver, `QUEUE_DRAINED` under `queue_loop.py`, in the same folder. That stops the driver.
- Never create, edit or remove any other stop file.

### 12. Traps

1. A filed row is a hypothesis. Check its age and re-derive its counts: "22 sites" has been 1, and has been 11.
2. Substitution. If the row asks whether something renders or sends, showing that it computes does not answer it.
3. An empty search is a claim about the pattern. Show that the pattern matches something first.
4. `node --check` misses errors in `web/js`; the gate is `tests/test_web_js_esm_parse.py`. An undefined CSS variable fails silently.
5. `Path.write_text` turns LF into CRLF on Windows. A fresh worktree can also hold CRLF copies of LF files (RM-343), so measure `tests/test_text_line_endings.py` before you call it your regression.
6. Showing that your change happened does not show that it matters. Compare what the consumer produces.
7. Tool output can replay an old result. Trust files, exit codes and `git status`.

### 13. Anti-patterns

- Two rows in one cycle.
- Skipping recall, or treating a recall-closed row as wasted time.
- A fix with no mutation-tested regression test, or a guard with no repair of the existing damage.
- Editing `ops/loop/slots.py` or `ops/loop/winmutex.py`, or re-pinning `SHARED_SHA256` from local disk. That is a joint act.
- `Stop-Process`, or a spawn with `DETACHED_PROCESS`.

### 14. What the report counts

The row and its verdict; the tier and why; tests added and mutation-tested; suite counts seen this run; the backfill; the verifier's verdict; the next candidate row; whether QUEUE_DRAINED was written.
