---
description: Light weekly maintenance. Moves old session notes out of WAKEUP_NOTES.md, keeps ledger entries out of CLAUDE.md, corrects stale memories and handles start-up anomalies. Use weekly or for "run weekly hygiene"; use sync-all-md for a full doc reconcile.
argument-hint: "[--dry-run]"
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

A light pass over docs and memory. Decide each case yourself and record it; do not leave a list of choices (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone and record it. It changes no product code and nothing under `data/`. `--dry-run` reports and writes nothing.

### 1. WAKEUP_NOTES.md

Run `python scripts/wakeup_prune.py --keep 3`. It moves older sessions word for word into `docs/history_notes.md`. It splits sessions on `---` lines, so if `--check` counts fewer sessions than you can see, add the missing separators first (memory `reference_wakeup_prune_separator_gotcha`). Never summarize or rewrite the moved text.

### 2. CLAUDE.md

It loads in every session and is limited to 60 KB. Move any per-item ledger entry or session detail that leaked in to `docs/LEDGER.md` or the wakeup notes. Edit the rest only for rule, frozen-list or Settled changes.

### 3. Memory

- Run `python tools/drift_guard.py` for its memory checks, then scan the project memory folder for facts about things that are gone: retired hosts and services, old file paths, old Riot IDs.
- Check each suspect against the live system. Update it and its index line when it is wrong, send it to the Recycle Bin when nothing is left of it, and leave it when you cannot settle it, with what you checked.
- Memory lives outside git, so copy a file to the scratchpad before a large edit.

### 4. Start-up anomalies

Run `"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools/rc_facts.py`. For each anomaly, decide whether it is expected on this machine. Find the cause of one that is not, fix it with a test when it is in reach, and file a ROADMAP row when it is larger.

### 5. Finish

Commit the doc changes, staging only the files you touched. The push follows the push tier in `CLAUDE.md`. Report in a few lines what moved, what was fixed and what was filed.

Leave to other passes: the full doc reconcile (`/sync-all-md`), DS coverage and ENGINE_VERSION prose (a DS batch), and dated artifacts, which are never rewritten.
