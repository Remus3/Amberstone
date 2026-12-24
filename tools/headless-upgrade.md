---
description: Long unattended improvement run for this repo. Plans independent slices, builds them in parallel worktrees, merges only verified work, and advances the goal of zero live Haiku coaching calls. Use for "headless upgrade", an overnight run or a broad self-directed improvement session.
argument-hint: "[focus]"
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

This run has full authority over the repo and this machine: tools, installs, CPU, memory, the browser, the desktop and RC's own app (`docs/rulings/2026-12-05-operator-autonomy-grant.md`, `docs/rulings/2026-12-19-full-machine-usage-grant.md`, `docs/rulings/2026-12-24-session-does-the-work-grant.md`). Intent and acceptance criteria come from the arguments, the hand-off and the rows. Make each decision yourself, record it and go on. The limits that still hold are the BOUNDARY list and the frozen-file rule in `CLAUDE.md`: leave such an act undone, record it, and go on with other work.

Two standing goals:

- **Primary:** no live Haiku calls. Replace each live coaching call with a precomputed Daemon Slayer result (section 4b).
- **Secondary:** lower runtime cost and latency without making the product worse (section 4).

### 1. Pre-flight

- Read `RC-NEXT-SESSION.txt`, `ROADMAP.md`, `ops/loop/control/backlog.md`, the Settled section of `CLAUDE.md` and `git log --oneline -15`. Check a hand-off item against the tree before you build it: some have already shipped.
- Recall each task first: `python tools/perseus_recall.py "<task>"`. A closed or refuted hit is reported, not rebuilt.
- Probe `ops/runtime/health.json`, `https://127.0.0.1:8888/api/state` and `http://127.0.0.1:8860/health` (plain HTTP). If RC is down and the run needs it, start the app. If DS serves an older `engine_version` than `agents/daemon_slayer/__init__.py` on main, restart it (section 3).
- `gh run list --limit 6`: fix a red main first.
- `python ops/fleet_kit/fleet_done.py reap --apply` clears merged worktrees and branches and keeps unmerged work.
- Start the slice manifest, so that a crash costs one slice at most: `python tools/slice_orchestrator.py init --run-id <YYYY-MM-DD-NN> --head <sha>`, then `add` one entry per slice. If a manifest with uncommitted slices exists, this run is a resume: `python tools/slice_orchestrator.py resume` lists what is left. `tools/headless_run.ps1` relaunches a crashed run this way.
- Report progress in `ops/loop/control/progress/<task>.json` (FLEET-COMMON items 12 and 13).

### 2. Build in parallel, merge in one place

- You are the only merger. Give each agent one slice with its own files, and start independent slices in one message. Split when the files are disjoint and the parts do not depend on each other; do a small or coupled change in one agent. The ceiling is 100 worktree agents per task, and free memory usually sets the real limit.
- A slice agent's brief carries the goal, the files, the acceptance check, and what is already closed (Settled, `docs/history_notes.md`).
- Before a merge, the read-only `verifier` agent runs the cited tests fresh and checks that the cited files exist. Merge on CONFIRM. On REFUTE, mark the slice `failed` and send it back with the reason. For a round of several slices, `python tools/truth_gate.py --claims <claims.json>` checks counts, claimed edits and CI in one pass; exit 2 blocks the commit and names the slices to redo.
- Merge the slice that changes the engine or `ENGINE_VERSION` first, then the slices that depend on it, then the docs. Use `git -C "<repo>" merge --no-ff --no-commit <branch>`, because a merge started in a worktree lands on the wrong branch. Commit it with the subject `merge: <topic>` (`.github/CONTRIBUTING.md`); the commit hook refuses git's own worktree subject.
- Record each step in the manifest: `python tools/slice_orchestrator.py set --id <S> --status in_progress`, then `verified`, then `committed --commit <sha>`.
- A bug or data slice follows `tools/root-cause-fix.md`.

### 3. After each slice

1. `python -m py_compile <files>` and `python -m ruff check <files>`.
2. Tests at the change's tier (the TIER TABLE in `tools/done.md`). A Tier-2 change, or a merged wave, takes one gated run by the merger from the repo root:
   `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`.
   The DS tests live only in `agents/daemon_slayer/tests`. `pytest tests/daemon_slayer` collects nothing and exits 5, so read the collected count as well as the exit code.
3. Make it live. A dashboard route: `echo restart > restart_trigger.txt`, then a new `pid`, `alive=true` and `last_reload_ok=true` in `ops/runtime/health.json`. Engine math: `taskkill /F /PID <ds pid>`; RC's DsWatchdog starts DS again within about 30 s. Files under `web/{js,css}/panels/`: they reload by themselves (ADR-008).
4. Commit through the git lock with `-F` and a message file unique to you. Stage the files you wrote, by name. Commits carry the operator identity and no trailer.
5. The push follows the push tier in `CLAUDE.md`. After a push, read its CI run and fix red before the next slice.

### 3b. Frontend slices: look at it before you commit

Tests show that the code loads, not that the page is right.

1. Render the changed surface and look at it. Use rc-shell or the overlay over a game, `https://127.0.0.1:8888/?overlay=1` in a browser for the overlay, `https://127.0.0.1:8888/?ui_mock=1#<view>` (with `&mode=aram` or `&mode=arena`) for a page that needs match data, or the desktop harness in `tools/desktop_e2e/` for the app itself (no desktop input while a game runs, ADR-019 rail a). For a frame of a running game: GET `http://127.0.0.1:8889/latest-frame`, plain HTTP, with the header `X-RC-Token` from `core.vision_token.get_vision_token()`.
2. Run the 5-phase audit and fix every MUST-FIX in the same slice; file the rest:
   - STRUCTURE: the layout matches the intent.
   - TYPOGRAPHY: sizes use the tokens in `docs/UI_SCALE_SPEC_V2.md`, with nothing below `--fs-xs` unless a comment gives the operator's exception.
   - HIT-TARGETS: clickable elements meet `--hit-min`.
   - ASCII: no non-ASCII bytes added.
   - HIERARCHY: readable at 1920x1080 without scrolling.
3. If a check needs a live game and none is running, commit the code, and add the check as a row in `docs/LIVE_GAME_GATED_SYNC.md`.

Design references such as Linear, Vercel, Apple HIG, Material 3 and Radix are for method, not for copying assets.

### 4. Cost and latency

Ship a change here only when it saves something measurable and the tests stay green; otherwise record that the check was clean.

1. Prompt caching: `cache_control` on every `messages.create()` caller, or a reason why not.
2. Short caches on hot dashboard routes.
3. Network polling no faster than every 500 ms.
4. `_SUPPRESS_LOG_PATHS` keeps each path below about one line a second. Its entries are bare prefixes: a trailing space makes one match nothing.
5. Model choice: Haiku is the interim choice for a live coaching call and Sonnet is for vision and the auditor. The model fields in the ARAM, Arena and Brawl coaches configure the vision reader, which tries OCR first.
6. Scheduled tasks: `python tools/rc_facts.py` lists them and flags anomalies.
7. Every panel stylesheet is imported in `dashboard.css` (guarded by a test).

### 4b. The Haiku-to-zero program

Find the live call sites with `git grep -nE "claude-haiku|messages\.create" -- "*.py"`, leaving out tests. The auditor agent and vision are outside the program. Plans: `docs/NO_LLM_PRECOMPUTE_PLAN.md` and `docs/OBS_CV_MINIMAP_PLAN.md`; status: ROADMAP RM-12, RM-01 and RM-204. Read them before you pick a lane, because much of this is built and waits for a live check.

- **Lane A, laning verdicts:** precompute trade, all-in, back off, recall, cooldown and spike verdicts over matchup, level, items, cooldowns and mana, using `scenario_matrix.py`, `combo.py`, `mana_sim.py` and `fight_report.py` in `agents/daemon_slayer/`. The coach reads a table.
- **Lane B, build orders:** precompute the build order per champion, mode and enemy team from the DS ranker, `core/build_order.py` and the curated loadouts. ARAM modifiers come from the LOLMATH data.
- **Lane C, A/B choices:** show two grounded options with their DS verdicts through `coach.choices` instead of generated prose. The ARAM and Arena label templates are complete; what remains there is the live flip.
- **Lane D, overlay:** advance `rc-shell/` and `docs/ELECTRON_OVERLAY.md`. The overlay stays a normal desktop window: no DXGI capture, and League in Borderless.
- **Lane E, local vision:** template matching and OCR first, combined with the Live Client API by confidence, in place of the vision escalation.

A call site is retired when its precomputed answer has been checked against a real or replayed game. A wrong table is worse than a live call, so do not flip one unchecked.

### 5. Frozen files

Starting this run is not a grant for frozen files. An edit needs an operator approval that names the file and the task (`CLAUDE.md` "Frozen files", records in `docs/rulings/`); quote it in the commit body. Without one, put the change in a module beside the frozen file, or write the finished patch into the row, and go on.

### 6. ASCII

Authored text is 7-bit ASCII: no em or en dashes and no smart quotes. The `"-"` no-data mark in the dashboard stays. Check a file with `LC_ALL=C grep -n '[^ -~]' <file>`: exit 1 means clean. `grep -P` fails in this locale and prints nothing, which looks like a clean result, so read the exit code. `python tools/strip_smart_quotes.py --apply` fixes quotes.

### 7. Research agents

- Give a research agent the closed list, and ask for findings marked NOW, FUTURE or CLOSED with reasons. Check its premises against live data before you act on them.
- File NOW items as rows, and build the ones that fit this run.

### 7b. Competitor teardown

"They have a build page" is not a finding. Use one agent per target and go deep. Any tool that helps is fine: a real browser with network capture, `evaluate_script`, Playwright, desktop control for a native app, WebFetch and WebSearch. Run or unpack a downloaded program only in an isolated scratch folder, away from `data/` and the live RC process, and clean up afterwards. Targets are public sites and tools, or this machine.

Every finding answers six points:

1. WHAT: the mechanic, math, interaction or data shape.
2. HOW: how it works underneath, such as the captured payload, formula or state machine.
3. HAVE: whether RC already does it, with the file.
4. WHERE: the file and layer in RC where it would go.
5. EFFORT and RISK: new data, a new dependency, a schema change, or presentation over existing DS math.
6. LIFT: high, medium or low, and why.

Re-implement ideas in RC's own code. Copying code or assets needs the licence gate in `CLAUDE.md` first. Write the result to `docs/_archive/<yyyy-mm>/COMPETITOR_LIFT_<YYYY-MM-DD>.md`. Build a high-value, low-risk item in this run; file the others as rows with their verdict.

### 8. Daemon Slayer iterations

- Independent engine changes run as parallel slices on separate modules. Prefer the ones that unblock lanes A and B.
- Item magnitudes come from DDragon, then CommunityDragon, then Meraki, whose item data is frozen at patch 25.15 (`CLAUDE.md` Settled, RM-808). In a Meraki row, read `active` as well as `passives`.
- Each iteration takes one area of the math and ends in an engine bump with tests, or in a recorded "no change" with the reason. Stop after 11 in a row without a change.
- The bump order, the doc anchors and the probe traps are in `tools/headless-ds.md` sections 4 and 7.
- Prefer parametrized tests of invariants over single pinned values.

### 9. Operator messages

A question gets an answer, and the run goes on. Any other message is a request to change course: finish the slice in hand, never leave a half-merged tree, then do what it says. If it asks for a stop, run `/done`. Do not open a question dialog in an unattended run, because it blocks until someone answers.

### 10. Context and continuity

- Keep long reads in agents and take their summaries back. Do not read an agent's `output_file`: it is the whole transcript. Ask the agent instead.
- Whatever must survive a `/clear` or a crash is on disk: the slice manifest, the progress file, `docs/LEDGER.md`, `RC-NEXT-SESSION.txt` and memory. Write durable lessons to memory as they come up.
- Update the living docs in one commit at the end of the run.
- When little context is left, finish and commit the slice in hand, update the manifest, and run `/done`. Do not start another slice.

### 11. End of run

Before `/done`, confirm that nothing of the operator's is still stashed (`git stash list`) and that the working tree is as you found it apart from your commits. Put the run's numbers in the `docs/LEDGER.md` entry: commits, engine change, test counts from this run, CI result, call sites retired, cost checks, pages looked at and anything owed to a live game. If the run touched Daemon Slayer, credit the data sources in the commit body. Then run `/done`, which rewrites the hand-off.
