---
description: Resume the RC 2.0 program at the first unfinished stage of docs/RC2_PLAN.md. Use to continue RC2 after a /clear, a crash or a new session.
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

Intent and acceptance criteria come from the arguments and the stage row. Decide, act and record; do not stop to ask (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on.

## Pick the stage

1. Read `docs/RC2_PLAN.md`. Its stage tables are the state; `docs/LEDGER.md` and git carry the detail.
2. Take the first stage, top to bottom, that is not `DONE`, `CLOSED` or `LIVE`.
3. Skip a stage you cannot finish now and take the next one:
   - It needs a live game: its remaining work belongs in `docs/LIVE_GAME_GATED_SYNC.md`.
   - It rewrites git history or force-pushes (part of E10): that needs a MAIN ORDER (`CLAUDE.md`, kit v37). The rest of the stage can still be done.
4. A `GATE` stage does not block: build it behind a flag, keep the current design live, and go on.

## Run the stage

- Write the failing test first for logic. Test at the change's tier: the TIER TABLE in `tools/done.md`.
- Split the stage across worktree-isolated agents when its parts touch different files. You are the only merger, and the `verifier` agent confirms the cited tests before a merge.
- A UI stage passes the 5-phase audit (STRUCTURE / TYPOGRAPHY / HIT-TARGETS / ASCII / HIERARCHY) and a look at the rendered page in rc-shell or a browser before its commit.
- A new DS seam ships DEFAULT-OFF, with the ENGINE_VERSION bump and the DS `:8860` restart in the same slice. Its live flip goes to `docs/LIVE_GAME_GATED_SYNC.md`.
- Frozen files follow the frozen-file rule in `CLAUDE.md`; this program holds no standing grant.
- Commit, set the stage row to `DONE` with the commit hash, correct the stage counts in the plan's PROGRESS banner, and add a `docs/LEDGER.md` entry named `RC2-<stage>`. The push follows the push tier in `CLAUDE.md`.

## When only gated stages are left

Run Phase 9 once: the delta research sweep, the design re-synthesis and the final consolidation. Then report the stages still gated and stop. The loop form starts with `ops/loop/launch_loop.ps1 -Mode live -Cfg ops/loop/config.rc2.json` and stops when `ops/loop/control/STOP` exists.
