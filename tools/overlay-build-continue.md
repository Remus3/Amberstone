---
description: Resume the overlay and adaptive-build program, or fan out its open work packages. Runs the open rows of the Section J tracker in docs/OVERLAY_BUILD_MASTER_PLAN.md to done. Use to continue overlay work, or for "dispatch section J" or "fan out the open WPs".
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

Intent and acceptance criteria come from the arguments, the hand-off and the tracker row. Decide, act and record; do not stop to ask (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on.

## Pick the work

1. Read the Section J table in `docs/OVERLAY_BUILD_MASTER_PLAN.md`. It is the state; `docs/LEDGER.md` and git carry the detail.
2. A work package is ready when its Status is `OPEN` and every row in its Deps column is `DONE`.
3. Skip `DEFER`. Skip a `GATED` row whose gate is a live game. When the gate is a decision, make the call, record the decision, the alternatives and why in `docs/LEDGER.md`, and run it. When it is an act on the BOUNDARY list, the row stays `GATED` until a grant names that act.
4. The loop runs one work package per cycle. Interactively, or when asked to fan out, take every ready row whose files do not overlap: one worktree-isolated agent per row, and rows that share a file run one after the other. You are the only merger.
5. Mark each chosen row `WIP` in the tracker.

## Run a work package

- Re-check the row against the tree first. Grep for every symbol and file it names: some rows are old, and one that already shipped is closed with its evidence instead of rebuilt.
- For behavior changes, write the failing test first, then the change.
- Test at the change's tier: the TIER TABLE in `tools/done.md`.
- A UI change passes the 5-phase audit (STRUCTURE / TYPOGRAPHY / HIT-TARGETS / ASCII / HIERARCHY) and a look at the rendered surface before its commit. Render it in rc-shell, at `https://127.0.0.1:8888/?overlay=1`, or with `?ui_mock=1` for a page that needs match data. Fix every MUST-FIX in the same slice. The UX rules are Section G of the plan.
- The adaptive module (Section C) sits above Daemon Slayer. It reads `/api/ds-preview` and `/api/build-order`, and `/api/build-plan` calls DS over HTTP (guard `test_routes_state_has_no_in_process_engine_import`). It never changes DS scoring or ENGINE_VERSION, and per-match build state stays in memory.
- Edits under `web/{js,css}/panels/` reload by themselves (ADR-008). For Python, `py_compile`, then `echo restart > restart_trigger.txt`.
- Frozen files follow the frozen-file rule in `CLAUDE.md`; this program holds no standing grant.
- The `verifier` agent confirms the cited tests on the merged result. Then commit, set the row to `DONE` with the commit hash, and add a `docs/LEDGER.md` entry. The push follows the push tier in `CLAUDE.md`.

## When no row is ready

Report which rows are gated and on what, plus the live-gated rows F1-04, F1-05 and F1-06, then stop. The loop form starts with `ops/loop/launch_loop.ps1 -Mode live -Cfg ops/loop/config.overlay.json` and stops when `ops/loop/control/STOP` exists.
