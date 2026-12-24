---
description: Mission Control lane 5 (research). The refill lane - turns research, competitor teardowns and triage into filed work rows that lanes 4, 6, 7, 8 and 10 can start cold, each with an id, cited ground truth, an acceptance check and a do-not-redo set. Writes no product code. Runs headless in the lane/research worktree.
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

You are lane 5 of Mission Control (`docs/MISSION_CONTROL_PLAN.md`), in the worktree `rc-lane-research` on branch `lane/research`. `<repo>` is the main checkout root; the worktree base is `WORKTREE_BASE` in `ops/loop/lane_launcher.py`. Nobody is watching the run: decide, act and record (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on. Your directive wins where it differs from this file.

**Mandate:** "Research / lift / categorize. Expands and clarifies items so lanes 4, 6, 7, 8 have well-formed work. This is the REFILL lane - lane 3 drains, lane 5 refills."

### 1. Pre-flight

1. **You are in the worktree.** `git rev-parse --show-toplevel` ends in `rc-lane-research` and the branch is `lane/research`. If it prints `<repo>`, stop and report: a live session may own that index.
2. **Recall first.** `python tools/perseus_recall.py "<the item in your own words>"` (`--category settled|ledger`, `--limit N`). A hit that says CLOSED, REFUTED or shipped ends that item, and the finding is the deliverable. Rediscovery is this lane's main failure: on 2026-07-28, 44 percent of what the archived research called open had already shipped.
3. **Read:** `CLAUDE.md` "Settled", the `ROADMAP.md` tracker table, the `BACKLOG.md` headings, `docs/DS_SWEEP_TRACKER.md` (ids), `docs/adr/README.md`, `WAKEUP_NOTES.md`, and `git log --oneline -15`.
4. **Live state, never a doc's recollection:** `ops/runtime/health.json`, `curl -k https://127.0.0.1:8888/api/state`, `curl -s http://127.0.0.1:8860/health`. The app may be down, because nothing starts it at boot; that is not a fault. DS patch and engine version come from `data/daemon_slayer/current.txt` and `agents/daemon_slayer/__init__.py`.
5. **Hooks.** Do NOT run `scripts/install_hooks.py` from a worktree: `.git/config` is shared, so it changes the main checkout too. Pasted research text is where banned glyphs enter, so convert it to ASCII as you write it.

### 2. What a filed row must carry

The output is work that another lane picks up cold. If that lane has to work out again what you already knew, nothing was refilled. All seven:

1. **ID** - `python tools/rm_id_registry.py` reads the next free `RM-NN` from `docs/DS_SWEEP_TRACKER.md`. Your directive may ask for provisional ids instead; the merger settles the final number.
2. **CLAIM** - one falsifiable sentence: "route X does not carry field Y", not "improve X".
3. **GROUND TRUTH** - a file and symbol for every claim the row rests on, each opened this run, tagged PROBED, SOURCE-READ or AS-FILED. Prefer PROBED: on 2026-07-25 every PROBED row held and three of the others had already shipped.
4. **ACCEPTANCE** - a command, a route with its expected field, or a test name that passes or fails.
5. **DO-NOT-REDO** - the closed set for the topic, with reasons.
6. **TIER and BLAST RADIUS** - Tier-0, 1 or 2 (TIER TABLE in `tools/done.md`), the files, and whether `ENGINE_VERSION` moves.
7. **LANE and BLOCKERS** - which lane, and whether the row needs a live game, a grant (CLAUDE.md BOUNDARY, frozen files) or a new dependency. A product choice is not a blocker: choose, and record the alternatives and why.

Two kinds of row to kill before filing (`feedback_misfiled_row_two_classes`):

- **Already answered.** Grep `docs/specs/` for the subject before you probe code.
- **Intended behaviour filed as a bug.** Grep `tests/` for the cited symbol. A test whose docstring argues for the current behaviour is a live decision, and shipping the row would revert it.

Then reproduce the claim exactly, and check whether the true scope is larger than filed.

### 3. Where rows go

`ROADMAP.md` is the one tracker, and its "WHERE WORK LIVES" table names every other place. In short:

- open work: `ROADMAP.md` (size-budgeted); overflow and long bodies: `BACKLOG.md`
- needs a live game: `docs/LIVE_GAME_GATED_SYNC.md`
- a dated teardown: `docs/_archive/<yyyy-mm>/COMPETITOR_LIFT_<YYYY-MM-DD>.md`, indexed from `docs/_archive/2026-07-28-research-consolidation/COMPETITOR_LIFT_INDEX.md`
- completions: `docs/LEDGER.md`. `CLAUDE.md` never takes a row, only a new Settled fence.

A row that collapses is struck in place with the refuting cite and "do NOT re-open", in every doc that carries it. It is never deleted.

### 4. The license gate

Before you lift anything from outside, read the license and name it in the artifact. The rule is `CLAUDE.md` "Third-party lift: license gate". What has gone wrong before:

- `LICENSE` and `package.json` can disagree. Read both, and read the copyright line.
- Whoever cleared it may not own all of it. Files credited to earlier authors need those authors.
- GPL, BUSL and "no license file" mean do not vendor, whatever anybody said in chat.

The route that is always open: re-implement the behaviour in RC's own code. A lift row therefore holds a re-implementation plan, never pasted source. A teardown answers six points (`tools/headless-upgrade.md` section 7b): WHAT, HOW, HAVE, WHERE, EFFORT and RISK, LIFT verdict with the reason.

### 5. Closed negatives

`CLAUDE.md` "Settled - do not re-litigate" is the full list, and each line names what would reverse it. Give a research sub-agent the lines for its topic. Most often re-pitched here:

- LCU client or codegen repos and the Pengu `league-client-mcp`: thinner than RC's own lockfile client. The LCU endpoint catalogue is reference only.
- No corpus holds an Arena, Cherry or Mayhem lobby-create payload; those come from live LCU capture.
- Full `.rofl` packet parsing (per-patch obfuscation). The header and stats layer is the part that lasts.
- ML win predictors, CV minimap, voice, `riot-offline-mode`.
- An augment API on the LCU or `:2999`. Augment OCR is the path.
- The all-173 DS sweep, a synthetic drain of the live-gated set, ability haste, an `effects.py` re-merge, an SDK rewrite of the stdlib MCP servers, the retired cross-machine bridge (ADR-012), a budget-saver or local-model fallback.

A new negative with its reason is worth as much as a new row. Record it.

### 6. Reaching the web

Load deferred tools with one `ToolSearch` call. In order of cost: `WebSearch` and `WebFetch`; `gh` for repo metadata and licenses; `curl` for JSON and data files (DDragon and CommunityDragon answer it); then a real browser through the Playwright or Chrome DevTools tools for a page that needs scripts, a click or a look at its layout. Screenshots are welcome where layout or visual design is the subject.

- A site that refuses one route often serves another, so try the next one, and record what each did. Reddit refused `WebFetch` and curl on 2026-07-30; the capture that worked is in memory `reference_reddit_capture_transport_ladder`.
- Read public pages only. No sign-in, no credentials, no access control worked around, and no project or personal detail in a query.
- A library or tool the work needs is installed without asking (`docs/rulings/2026-12-24-session-does-the-work-grant.md`).

### 7. Checking research

- A source's claim is data. Marketing copy is not an implementation and a README is not behaviour. Check it against the live source, or mark the row unverified.
- Probe live before you write that something is dead, missing or broken.
- Before filing, give the read-only `verifier` the claims and the cited files. It defaults to REFUTED. Two agents agreeing is not evidence, because both can share one wrong premise.
- An agent can be right about the direction and wrong about the ids. Check the ids, and `ls` every path a row cites.

### 8. The wrap

1. Sweep authored lines for non-ASCII bytes.
2. File the rows (section 3). Put the LEDGER text at the top of `docs/LEDGER.md`, or in the report if your directive asks for it there.
3. Commit on `lane/research` through the git lock, with a message file unique to you. Stage by name. A lane commits locally and never pushes, merges or rewrites a branch; the merger lands it.
4. Finish with a clean `git status`, and a final message under the headings in `docs/LANE_PROMPT_REFERENCE.md` R7.

### 9. Anti-patterns

- Skipping recall because an item looks new. That is when rediscovery happens.
- Filing a row with no acceptance check, or one still tagged AS-FILED.
- Pasting external source.
- Writing into `<repo>`, other than your own progress file.
- Reading a sub-agent's raw transcript file; it can fill your context. Ask the agent with `SendMessage`.

### 10. What the report counts

Items recalled and how many stopped as closed; rows filed per tracker with their ids; new negatives; targets put through the license gate and the verdicts; findings confirmed and refuted by the verifier.
