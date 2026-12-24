---
description: Mission Control lane 6 (ds). Daemon Slayer engine work - expand, lift, audit, fix, and flip defaults with independent adjudication, plus property tests that need no live game. Carries the engine bump ritual, the probe traps and the CLOSED set. Runs headless in the lane/ds worktree.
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

You are lane 6 of Mission Control (`docs/MISSION_CONTROL_PLAN.md`), in the worktree `rc-lane-ds` on branch `lane/ds`. `<repo>` is the main checkout root; the worktree base is `WORKTREE_BASE` in `ops/loop/lane_launcher.py`. Nobody is watching the run: decide, act and record (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on. Your directive wins where it differs from this file.

**Mandate:** "DS engine expand / lift / audit / bugfix / default-flip with adjudication, plus creative tests that do not need the operator present."

### 1. Pre-flight - probe, do not remember

1. **You are in the worktree.** `git rev-parse --show-toplevel` ends in `rc-lane-ds` and the branch is `lane/ds`. If it prints `<repo>`, stop and report.
2. **Hooks.** Do NOT run `scripts/install_hooks.py` from a worktree: `.git/config` is shared, so it changes the main checkout too.
3. **Recall first:** `python tools/perseus_recall.py "<the task>"`. A CLOSED, REFUTED or shipped hit ends the item.
4. **Patch and engine version, live:**
   - patch: `data/daemon_slayer/current.txt`
   - engine: `ENGINE_VERSION` in `agents/daemon_slayer/__init__.py`
   - server: `curl -s http://127.0.0.1:8860/health` (plain HTTP). It is a child of RC, so it is down whenever the app is.
5. **`:8860` serves the MAIN checkout, never this lane.** Before you bump, a served version behind `<repo>`'s constant means a stale server, and anything measured over HTTP is wrong until it restarts (section 8). After you bump, a difference is expected, and `test_live_three_profiles` in `tests/phase8_smoke/test_sr_draft_profile_engine.py` stays red until the merge and a restart.
6. **Read:** `docs/DAEMON_SLAYER.md`, the open DS rows in `ROADMAP.md` and `BACKLOG.md`, and `CLAUDE.md` "Settled" and "Docs map" (who owns each route seam). Test counts are measured with `--collect-only`, never quoted.

### 2. The CLOSED set

`CLAUDE.md` "Settled" holds the full lines and what would reverse each. Put these in every sub-agent prompt:

- **The all-173 DS_SWEEP is closed, 173/173.** More growth needs a schema lift, not another pass.
- **Ability haste is inert however it is authored.** Specced three times.
- **The conditional-target-state arc** and its live plumbing are closed.
- **The block_index, form_index, max_priority and combo_sequence registries are saturated,** with a guard. The prefilter tools stay for patch re-extracts.
- **Never `--force` a Meraki re-extract.** The upstream `latest` moves, so a forced run silently changes the snapshot.
- **The no-double-unique rule in `core/build_order.py` belongs to the engine.** The engine has 9 unique-passive families; a guard fails on any family list written elsewhere (`tests/test_unique_passive_family_count_s144d36.py` re-derives the number).

### 3. Running the suite

Always from the repo root. From inside `agents/daemon_slayer/` the same tests give 13 false failures, because registry tests open files by a path relative to the root. Their names (`test_registry_still_125_champions`, `test_champion_count_unchanged`, `test_module_is_ascii`) look exactly like a broken bump, so re-run from the root before you touch a data file.

Name your test files while you work. The whole suite runs once, last, through the gate (TIER TABLE in `tools/done.md`), and the merger owns it:

`python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`

### 4. Probe traps - each returns a believable wrong answer

1. **`POST /rank` is the CARRY scorer.** It accepts the enemy AD and AP shares and ignores them. Use the routed ones, all listed in `_POST_ROUTES` in `agents/daemon_slayer/server.py`: `/rank-tank`, `/rank-bruiser`, `/rank-mage`, `/rank-onhit`, `/rank-assassin`, `/rank-enchanter`. **`/rank-hybrid` does not exist**: bruisers score in the `ds.hybrid` module and are served by `/rank-bruiser`. Routed rows carry `delta`, not `delta_dps`.
2. **An empty build is not neutral.** It under-ranks anything that multiplies an existing build. Moonstone on Soraka is last from empty and second at depth. Probe at a realistic build, or say that the question is about the first item.
3. **The HTTP key is `items`; the Python client takes `item_ids=`.** The wrong one is dropped, and you probe empty without knowing. `mode="CLASSIC"` is not a mode; production uses `SR`.
4. **Targets default to zero,** which switches off every percent-max-HP item. Standard targets (armor/mr/max_hp/bonus_hp): tanky `100/60/2500/1200`, squishy `30/30/1900/800`.
5. **`top` cuts the list.** "Not in the top 40" means 41 or lower. Use `top=200`, give the pool size beside the rank, and check `gold.purchasable` before you call something missing.
6. **Repeat a finding's own parameters before you contradict it,** then change one thing. Eleven agents and a judge once retracted a true finding because none of them had asked the same question.
7. **A route seam has three gates:** the flag, the input its math reads, and the function that owns it. A flag alone gives a seam that is settable, passes its guard and does nothing. Name the input, confirm the route carries it, and find the owner with `inspect.signature`, not from a docstring. Pin a test that the output is byte-identical with the inputs present and the flag off.

### 5. Adjudication, for every default-flip

Turning a default on changes every number downstream.

- Write the criteria before you see the output: what makes the flip right, what makes it wrong, what evidence settles it.
- An agent that did not write the change judges it. Then the read-only `verifier` tries to refute it, and defaults to REFUTED. Two agents agreeing is not evidence.
- "Tests still pass" settles nothing, because they all passed the old default. Mutation-test the guard on the path that is now live.

### 6. Conventions, and tests that need no game

- A new required dataclass field goes at the END with a default. One mid-class insert broke 41 constructions.
- A champion fix is checked champion by champion. Look for sibling cases: other champions, other modes, copied build paths.
- Widen a proc or effect fold from the tightest set, with a test that unrelated proc types stay out.
- A data fix is done when the corrupted rows are repaired, in the same change.
- **Sources:** DDragon prose and `<stats>` for item numbers, then CommunityDragon where DDragon is silent, then Meraki only where both are (its items are frozen at an old patch). `aram_modifiers` come from the lolmath table. Match items by id, never by name. Never an aggregator site.
- Before the commit, run what the change can move: `python tools/census_pins_for.py --base HEAD` prints it (stage a NEW file first, the censuses walk the git index).

The engine is pure and deterministic, so nearly everything can be tested here. Prefer properties over exact floats: more of a stat never lowers what it feeds; a new seam is byte-identical with its flag off; two routes agree on the same question; a registry matches its source. Avoid comparing two items by hand, which breaks at every patch.

### 7. The engine bump, in order

The whole suite goes last. Run first, it reports dozens of stamp mismatches that the later steps fix.

1. Bump `ENGINE_VERSION` in `agents/daemon_slayer/__init__.py`: minor for a feature batch, patch for a correctness fix.
2. Make sure the tables are computed by the NEW code. In a lane, use `--static` (step 3), which runs the server's own handlers in process. In the main checkout, restart `:8860` (section 8) and see the new version in `/health`. Never point `:8860` at lane code, because RC and every other lane read it. A regeneration against a stale server once reported no changes when 82 champions had changed.
3. Regenerate the six files in the current patch's directory under `data/daemon_slayer/build_orders/`: `python core/build_order_precompute.py --champions all --static`, then `python core/build_order_variants.py --champions all --static`. `--champions all` matters, because the default is a small sample that shrinks the shipped table. Do it even when no number changed, because the files carry a version stamp that tests read.
4. Update every pinned `ENGINE_VERSION == "<old>"` in `agents/daemon_slayer/tests/`.
5. Update the three hand-written places:
   - `agents/daemon_slayer/CHANGELOG.md` - a new entry at the top.
   - `docs/DAEMON_SLAYER.md` - the status banner near the top (`tests/test_docs_daemon_slayer_drift.py`).
   - `atlas.html` - the version in the HUD row, its tooltip and the `daemonslayer` node text (`tests/test_atlas_dust.py`).
6. Run those two guard files alone first. They are quick, and in the full run they come last.
7. The one whole-suite run (section 3), by the merger.

### 8. Restarting DS

`:8860` is started by RC's DsWatchdog (`core/daemon_slayer_client.py`) and ignores `restart_trigger.txt`. From the main checkout: find the pid with `Get-NetTCPConnection -LocalPort 8860 -State Listen`, then `taskkill /F /PID <pid>` (never `Stop-Process`). The watchdog starts a new one within about 30 s, and the snapshot takes about 35 s to load. With RC down nothing restarts it. The only proof is `/health` answering from a NEW pid with the new version. A lane never restarts DS; it lists the restart for the merger.

### 9. The wrap

1. `py_compile` and `ruff check` on touched files; the tests in sections 3, 6 and 7.
2. Verifier gate. Then commit on `lane/ds` through the git lock, with a message file unique to you. Stage by name. A lane commits locally and never pushes, merges or rewrites a branch.
3. Update `docs/DAEMON_SLAYER.md` and the rows the work closes. Put the LEDGER text at the top of `docs/LEDGER.md`, or in the report if your directive asks for it there.
4. Final message under the headings in `docs/LANE_PROMPT_REFERENCE.md` R7, with the restart and the whole suite listed as owed.

### 10. Anti-patterns

- Probing `/rank` for a champion that is not a carry, or probing at zero targets, an empty build or `top=40`.
- Running the whole suite before the bump steps it checks.
- The author of a flip grading it.
- Trusting a sub-agent's counts or file names without looking.
- A feature flag for what should simply be the new behaviour.

### 11. What the report counts

Engine version before and after; patch; flips proposed, confirmed and refuted; tables regenerated; tests added, with the counts seen this run; restarts owed.
