---
description: This repo's test rules. The failing test first, which tests to run at each tier, and what makes a test here prove something. Use when adding or changing behavior, or fixing a bug, in this repo.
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

# Test-driven development in this repo

1. **Red.** Write a test for the new behavior, or one that reproduces the bug, and run it. It must fail for the reason you expect. A test that passes at once proves nothing.
2. **Green.** Write the least code that makes it pass.
3. **Tidy.** Clean up with the tests green.

Configuration, documentation and static content without behavior need no new test.

## What to run

The TIER TABLE in `tools/done.md` decides. In short:

- While iterating: the new test file, or `--lf`.
- Before the commit, for one module: its test files plus the guards that `python tools/census_pins_for.py --base HEAD` names. Stage new files first, because the guards read the git index.
- For schema, engine, scorer or item-effect changes: one gated run of both trees by the merger, `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`.

Run pytest from the repo root and name what you run; never `pytest .`. Run a command again only after the code changed.

## What makes a test prove something here

- Assert on outcomes and computed values, not on which functions were called. Use the real implementation where it is fast and deterministic; stub only external calls such as Riot, Claude or the network.
- For engine math, compare with the source formula evaluated in the test. Check invariants over several levels, stats and targets, and never rank one item against another.
- For a new guard, break the thing it guards and see it fail, then restore it. Check that an empty file list would fail too.
- For a default change, test both values. Existing tests may only ever have exercised the old one.
- A test that walks the repo uses `tests/_repo_walk` (ADR-015).
- Wrap a stub reached through the class with `@staticmethod`.
- Read `INDEX_testing_traps.md` in the project memory before writing a guard: it lists ways a test can pass and prove nothing.

For page changes, also open the page: see the UI Fixture Ritual in `CLAUDE.md`.
