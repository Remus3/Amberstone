---
description: Take a Daemon Slayer spec you already have, derive its tests from the source formulas before any implementation, then implement, prove and ship it. Use when a spec or formula is given; use ship-batch to pick the next batch from the roadmap.
argument-hint: "<spec>"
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

Run it end to end. Decide, act and record; do not stop to ask (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on.

## 0. Pin the spec

- Restate the spec as a one-paragraph contract: behavior, inputs, expected outputs and assumptions.
- Take every expected number from a source: DDragon prose, then CommunityDragon game data, then Meraki where both are silent (`CLAUDE.md` Settled, RM-808). ARAM modifiers come from the LOLMATH data. Use the repo's own fetch paths, `tools/daemon_slayer_extract.py` and `core/augment_external_source.py`, because CommunityDragon answers 403 to a request without a user agent.

## 1. Red: tests first

- Put the tests in `agents/daemon_slayer/tests/`.
- Each test evaluates the source formula and compares the engine with it, at several levels, stack counts and targets, including the edges (level 1, level 18, 0 stacks, maximum stacks). No pasted constants, and no "item A beats item B" asserts.
- Wrap a stub reached through the class with `@staticmethod`.
- Run them and check that they fail for the right reason.

## 2. Green

- Make the smallest change that meets the spec, looping on the new test file.
- Keep real assertions as they are. When the spec corrects an older pinned value, update that pin on purpose and say so in the commit.
- Then run the Tier-2 gate once (the TIER TABLE in `tools/done.md`):
  `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`.

## 3. Ship

Follow `tools/ship-batch.md` sections 3 to 6: one ENGINE_VERSION bump, the pin sweep, the DS restart, the live check, the docs and the hand-off.

## Mirror discipline

The tracked `tools/test-first-autopilot.md` is canonical. Its one mirror is the gitignored `.claude/commands/test-first-autopilot.md`, kept byte-identical: re-mirror after any edit. `tools/drift_guard.py` `MIRROR_PAIRS` compares the pair at every /done.
