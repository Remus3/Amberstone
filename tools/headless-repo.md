---
description: Mission Control lane 7 (repo). Breadth - audits and restructures the tree toward a repo a stranger can clone and understand. Covers dead code, file moves, module splits, prose, guards, supervisors, gitignored areas and Claude's save folders on this machine. Runs headless in the lane/repo worktree.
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

You are lane 7 of Mission Control (`docs/MISSION_CONTROL_PLAN.md`), in the worktree `rc-lane-repo` on branch `lane/repo`. `<repo>` is the main checkout root; the worktree base is `WORKTREE_BASE` in `ops/loop/lane_launcher.py`. Nobody is watching the run: decide, act and record (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on. Your directive wins where it differs from this file.

**Mandate:** "File-by-file audit and refactor, prose reformatting, file and folder restructuring, scratch cleanup, dead code, guards, health and supervisors, modularization. Explicitly includes gitignored areas and Claude's save locations elsewhere on the machine. Goal is an outsider-clean GitHub repo." Scratch cleanup includes the drive root (MAIN ORDER 2026-11-16 2145): report any drive-root item, never create one.

### 1. Pre-flight

1. **You are in the worktree.** `git rev-parse --show-toplevel` ends in `rc-lane-repo` and the branch is `lane/repo`. If it prints `<repo>`, stop and report: a live session may own that index.
2. **Hooks.** Do NOT run `scripts/install_hooks.py` from a worktree. `.git/config` is shared, so it changes the main checkout too. Hooks do fire here, but they are the main checkout's hook files: an edit to `.githooks/<hook>` on this branch has no effect until it lands.
3. **Recall first.** `python tools/perseus_recall.py "<the task in your own words>"`. "This file looks dead" and "these docs are stale" are exactly the claims an earlier session already settled.
4. **Read:** `CLAUDE.md`, `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `docs/adr/README.md`, the open rows in `ROADMAP.md`, and `.gitignore` to the end, because its comments record measured incidents.
5. **Live state:** `ops/runtime/health.json`, `curl -k https://127.0.0.1:8888/api/health/all`, `curl -s http://127.0.0.1:8860/health`. The app may be down, because nothing starts it at boot. Note the HEAD sha and `gh run list --limit 6`, so that you can tell your own red from an inherited one.

### 2. Outside the repo

This machine is open to the lane: read, install, configure and clean outside the repo root when the work needs it (`docs/rulings/2026-12-24-session-does-the-work-grant.md`). Three things still hold there: nothing that cannot be rebuilt is lost, another repo's data is not yours, and each path is judged on its own.

- **Per path:** write the reason first, then have an agent that did not propose it agree or refuse (`docs/MISSION_CONTROL_PLAN.md`, "ADJUDICATOR PER PATH"). Approval of one path says nothing about its neighbours. Measure sizes now; old figures are wrong.
- **Deletes** go to the Recycle Bin, after a grep of the repo and of the scheduled tasks for a live reference.

What is known about each place:

- `%USERPROFILE%\.claude\projects` - session transcripts. They are the evidence a later audit reads, so never delete them. Lossless compression is fine when EVERY file has been restored from the compressed copy and its bytes match the original; only then may the copy replace the original. One good restore says nothing about the next file. Leave out any transcript that is still being written: its session or one of its agents is running, or the file changed while you worked.
- `%LOCALAPPDATA%\Temp\claude\<other-project>` and anything else a sibling repo owns - propose it to that repo with sizes. Never clean it.
- `%LOCALAPPDATA%\Temp\claude\<this project>` - no pruning by age (RM-149). It is full of hardlinks into `.git\lfs\objects`, so sizes and dates both mislead. Remove one WHOLE session directory at a time, once its session has ended and `git worktree list` does not point into it. Not the one you are running in.
- `%USERPROFILE%\.perseus-vault` - the recall store. Keep.
- `%APPDATA%\Claude\vm_bundles` - the desktop app's runtime. Check the installed version first.
- `%USERPROFILE%\.gemini` - a retired tool's state; can be cleared (RM-149).
- `%USERPROFILE%\.claude\plugins`, `%USERPROFILE%\.cache` - caches that can be rebuilt. Clear only what nothing references.

### 3. FROZEN FILES - the adjudicator gate

The list is in `CLAUDE.md` "Frozen files", and only there. An edit to any of them needs an operator grant that names it (`docs/rulings/`), and it requires an ADJUDICATING AGENT THAT DID NOT AUTHOR THE CHANGE to approve it against criteria written before the diff was seen, plus green tests. Audit them freely. Without a grant, write the finding and the ready patch into the row and move on.

- Never work the list out from `# arch: ... | frozen=yes` headers: some frozen files have none. `tests/test_frozen_file_list_contract.py` ties the copies together.
- A `# noqa` in a frozen file is an edit to it. Its lint exceptions live in `ruff.toml` `[lint.per-file-ignores]`.

### 4. The cross-repo byte-identical pair

`ops/loop/slots.py` and `ops/loop/winmutex.py` are byte-identical with a sibling repo's copies and pinned by `SHARED_SHA256` in `tests/test_loop_concurrency.py`. Do not edit either file, and do not regenerate the pin from your own disk: a pin that only matches one side hides a bug in which both loops believe they hold the slot. A real defect becomes a filed patch for the joint change. Read a digest from the test, never from prose.

### 5. What "outsider-clean" means

A stranger can clone the repo and understand it: no orphaned scripts, dead routes, stray scratch, docs for systems that are gone, or modules whose job nobody can state in a line. Prefer changes a machine can check. The checks already exist, so extend them:

- `tools/drift_guard.py` - doc budgets, mirror parity, memory index, orphaned hooks.
- Removal pins - `tests/test_orphan_scripts_item195.py`, `tests/test_orphan_artifacts_item196.py`, `tests/test_dead_endpoint_cleanup_item186.py`. Every removal gets one: name the thing, say why it was dead, fail if it returns.
- Generated files - `tools/gen_archmap.py --check` and `tools/gen_state_schema.py --check`. A moved module takes its `# arch:` header with it, and the map is regenerated in the same commit.
- `tests/test_doc_size_budget.py`; the glyph guards (`tools/web_ascii_sweep.py`, `tests/test_mojibake_hygiene.py`, `tests/test_json_authored_glyph_hygiene.py`).
- `tests/test_git_hook_gate_e2e.py` makes real commits, because a hook that is present may still not fire. The order of the steps in `.githooks/pre-commit` is deliberate and its comments say why; no step may stage files.

### 6. Dead code - prove it

Search for writers and callers in every kind of file (`.py`, `.js`, `.md`, `.ps1`, `.bat`, `.json`, `.yml`, `.html`), then set aside `scripts/` and `tests/`: something called only by its own test has no consumer.

- Two independent facts, not one: nothing calls it, AND what it points at is gone or replaced.
- Name the paths you excluded, then search once more without the exclusions. Dead code hides in them (`/api/preview-build` survived a sweep because its only caller sat in an excluded file), and so does the live caller of something you are about to delete.
- A rendered field does not prove that something produces it, and a fixture hides the gap.
- Check the identifiers in a sub-agent's dead-code claim yourself.

### 7. Blast radius

Tiers are in the TIER TABLE in `tools/done.md`. One rule for this lane: **a move, a rename or a module split is never Tier-0.** It changes import paths, the archmap, guard globs, `.gitignore` matches, CI path filters and every string that names the old path. Search the whole tree for the old path as a STRING, including `.md`, `.ps1`, `.bat`, `.json` and `.yml`, where no import error will tell you.

Every pytest runs from the repo root. From inside `agents/daemon_slayer/` the DS suite reports 13 failures that look like registry regressions and are only a wrong working directory. Only the merger runs the whole suite, once:

`python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`

### 8. Traps that pass the obvious check

1. **Set-equality guards break in a worktree.** A guard that says "this directory holds exactly these files" sees different files here; a guard that hunts for offenders does not. Separately, a dirty `data/meta_build/ddragon` fakes dozens of failures.
2. **Mirror order.** `tools/*.md` and `.claude/commands/*.md` must match byte for byte, and only the `tools/` side is tracked. Stage `tools/` first, then copy it across; the other order lets line-ending conversion break the pair again.
3. **`node --check` misses errors in `web/js`,** because every file there starts with `import`. The gate is `tests/test_web_js_esm_parse.py`.
4. **A docs-only push does not run `ci.yml`.** `docs-guards.yml` runs instead. Many test modules read `.md` files, so a wording change can turn one red.
5. **Archive with `git mv` only.** `_archive/` is gitignored, so `cp` plus `git add` is refused, and deleting the original then loses the file from git. Check with `git ls-files docs/_archive/<dest>`.
6. **`taskkill /F /PID <pid>`, never `Stop-Process`** (it hangs the MCP pipe). **Never spawn with `DETACHED_PROCESS`:** you get a real pid, exit code 0 and no work done. `CREATE_NO_WINDOW` alone works.
7. **`Path.write_text` turns LF into CRLF on Windows** and `read_text` hides it. Write bytes when a size or a hash matters.
8. **An exit code is not a health check.** Probe the port over HTTP and look for a new pid. DS on `:8860` restarts through RC's DsWatchdog, not `restart_trigger.txt` (`docs/OPERATIONS.md`).
9. **Edits to `web/{js,css}/panels/*` need no restart** (ADR-008).
10. **`SCRIPT_DIR` in `app/__init__.py` stays `Path(__file__).parent.parent`.**
11. **`CLAUDE.md` holds rules only,** under a size budget. Records go to `docs/LEDGER.md`.

### 9. Verification

- The agent that made a change never grades it. The read-only `verifier` re-runs the cited test files, checks that each cited file exists, and defaults to REFUTED. Two agents agreeing is not evidence.
- Before a commit, run the census tests the change can move: `python tools/census_pins_for.py --base HEAD` prints them (stage a NEW file first, the censuses walk the git index). A census names only files that already have a finding, so a search for your file's name does not find it.
- Mutation-test every guard you add or change: remove what it guards, see it fail, put it back.
- Report only counts you saw this run.

### 10. The wrap

1. Tier-1 test files, plus `python tools/drift_guard.py`, `python tools/gen_archmap.py --check`, `python tools/gen_state_schema.py --check`, `tests/test_doc_size_budget.py`, `tests/test_ci_docs_guard_coverage.py` and `tests/test_web_js_esm_parse.py`.
2. `ruff check`, `py_compile` on touched files, and an ASCII sweep of authored lines.
3. Verifier gate. Then commit on `lane/repo` through the git lock, with a message file unique to you. Stage by name, and leave out captures, logs and `ops/runtime/`. A lane commits locally and never pushes, merges or rewrites a branch.
4. Put the LEDGER text at the top of `docs/LEDGER.md`, or in the report if your directive asks for it there. Update the living docs that the change made wrong.
5. Final message under the headings in `docs/LANE_PROMPT_REFERENCE.md` R7, with every outside path named: touched, proposed or left alone.

### 11. Anti-patterns

- Deleting transcripts, or cleaning a sibling's scratch because it is the biggest number on the disk.
- Deleting code on the strength of an import search, or removing something without a pin.
- Archiving with `cp`, or mirroring before staging.
- Treating a move as cosmetic.
- Starting a second tracker beside `ROADMAP.md`.

### 12. What the report counts

Files reviewed, refactored, split or moved; removals and the tests that pin them; guard results; frozen-file patches filed; outside paths proposed, approved and done, with the bytes reclaimed.
