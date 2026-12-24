---
description: End-of-session ritual. Commits and pushes the session's work, syncs the living docs, collects CI, rewrites RC-NEXT-SESSION.txt with every unacted item carried forward, then prints only "Done ritual complete, safe to clear". Use when the work is wrapped, or when no checklist task remains.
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

> **PATHS (MAIN 2246 ORDER section 3).** No machine path is written in this file. `<repo>` = this tree's MAIN checkout root (in the main session it is the cwd; from a worktree, the parent of `git rev-parse --path-format=absolute --git-common-dir`). `%LOCALAPPDATA%` / `%USERPROFILE%` expand per account (`$env:LOCALAPPDATA` in PowerShell, `$LOCALAPPDATA` in Git Bash). `%USERPROFILE%/.claude/projects/<project-slug>/` = Claude Code's project dir for this checkout (`core/claude_project.py` `project_dir()`; under the account's own config dir when `CLAUDE_CONFIG_DIR` is set).
> **SCRATCH (CLAUDE.md SCRATCH ROOT, MAIN ORDER 2026-11-16 2145).** Put every scratch / temp / probe / tmpfile under `<scratch>` (`python ops/loop/scratch_root.py`) or the session scratchpad; absolute paths only; never `..` out of a worktree; never write at a drive root or through `/mnt/<x>/`; MSYS paths keep their leading slash.

The user wants to end the session cleanly so the next one starts with a fresh context window. This is /wrap, but with auto-commit instead of "stop and ask". Run all sections in order - in the ONE dispatched executor below, never in the main session.

> **/done DISPATCH PROTOCOL (FLEET-KIT v10; MAIN 2026-10-08 0839 ORDER step 4).** The WHOLE ritual - sections 0 through 10 - runs in ONE sub-agent, the /done EXECUTOR. The main session runs none of it.
> - **Main session, before the dispatch (no Bash / PowerShell / Read / Edit / Write / Grep / Glob):** stop the monitors IT armed this session (TaskStop - section 3's monitor half; TaskStop is not a hooked tool). Note the background agents and commands still running, and do NOT stop them (FLEET-COMMON banner). Then launch ONE sub-agent (Agent tool, general-purpose, NOT worktree-isolated: it commits and pushes the main checkout) whose prompt carries what only the main session knows: the session number `<n>`; this session's `Session <n> checklist` with every task marked done (and what was read back) or not done; the in-flight agents / commands with their progress-file paths; and every steer, operator instruction or decision made in chat that the hand-off must carry. The prompt ends: "You are the /done executor. Run tools/done.md sections 0-10 in order yourself; never re-dispatch the whole ritual. Your FINAL message is exactly one line: `Done ritual complete, safe to clear` or `/done stopped: <reason>`."
> - **Main session, after:** wait for the executor's completion notification and relay its final line VERBATIM as the only chat output - nothing before or after it. If the executor ends without one of those two lines, relay `/done stopped: done executor returned no final line`.
> - **The executor:** runs every section below itself. It may fan out its own helpers (a `verifier`, a background CI watch), but it owns the ritual and its final line. Section 3 covers the tasks IT started; the main session's in-flight work arrives in the prompt and goes into the hand-off as in-flight. Section 9's done marker and the one line are its last acts.

> **AGENT PINS (MAIN ORDER 2026-11-14 0930 O4).** Every Agent spawn in this ritual names model and effort: the /done executor `model: sonnet`, `effort: medium`; a `verifier` helper takes its frontmatter pins (sonnet, medium); a background CI-watch helper `model: haiku`, `effort: low`.

> **CHAT OUTPUT CONTRACT (FLEET-KIT v3 items 2, 3 and 5; operator order 2026-10-03).**
> /done's ONLY chat output is the single line `Done ritual complete, safe to clear`,
> or, when something stopped the ritual, one line `/done stopped: <reason>` instead -
> the executor's final line, relayed verbatim by the main session (DISPATCH PROTOCOL above).
> No banner, no review, no recap, no checklist, and NEVER the hand-off or a
> next-session prompt in chat. The LAST act before that line is the kit done
> marker `python ops/fleet_kit/fleet_done.py mark --session <n> --status done`
> (FLEET-KIT v9 item 15; section 9). Everything a section below used to "surface" or
> "report in the banner" goes into `RC-NEXT-SESSION.txt` (section 10) instead.
> Run long steps (CI watch, suites) as background commands so the pane shows only
> the compact summaries.

> **SESSION CHECKLIST (FLEET-KIT v7 item 13; operator order 2026-10-05, relayed by MAIN).**
> `/done` is the LAST line of every `Session <n> checklist` and RUNS UNPROMPTED once no
> other task remains - the session invokes it itself; the operator then only clears.
> The "no checklist" above is about /done's OWN output: it prints no checklist, review
> or recap, only the one completion line. The session counter is the `SESSION: <n>`
> line in `RC-NEXT-SESSION.txt` (owner: `tools/session_checklist.py`); section 10
> writes `SESSION: <n+1>`.

> **SHAPE.** Four phases, in this order, so the paperwork overlaps the CI run instead of waiting for it:
> **Phase 1** the fast local gate (sections 0-0b, about a minute) -
> **Phase 2** commit + push, which starts CI's fast guards plus an IMPACT SLICE (sections 1-2), then at most ONE full-suite dispatch when nothing else covers the pushed tree (section 2c) -
> **Phase 3** the paperwork while CI runs (sections 3-7) -
> **Phase 4** collect CI, write the hand-off file, print the one completion line (sections 8-10).
>
> **What a push runs (source: `.githooks/pre-push` and `.github/workflows/ci.yml`; re-read both before editing this block).** The local pre-push hook runs no tests: the identity gate, the sibling-name sweep, the credential scan, then the LFS upload. On GitHub, a push to main that changes any non-`.md` path runs the `check` job's fast guards plus the test modules `tools/ci_impact_selector.py` maps to the changed paths (the impact slice). The selector escalates to the full dual suite only when it cannot see the coupling: conftest, pytest.ini, dependency pins, the workflow, the selector itself, an unresolvable push base, or more than 300 changed paths. A `.md`-only push runs no `ci` (`paths-ignore`); `docs-guards.yml` covers it. The full dual suite runs on pull_request, on workflow_dispatch, on an escalated push and in the nightly schedule. A slice is not the suite: coupling the source never spells is invisible to the selector.
>
> **PUSH TIER (MAIN FIX 2026-10-25 1935 sec 4a, CLAUDE.md Hard rules).** Lanes and sessions commit locally; this ritual's push is THE push, plus at most one mid-session push per hour. A module red on CI is re-run locally under the runner's Python (3.12) before any re-dispatch.
>
> **No duplicate full run (RM-157).** Section 2c dispatches one only when no full run covers the pushed tree, and never a second.
>
> **No serial local dual suite.** Its cost is spread over every test, so there is no slow minority to trim. For Tier-0/1 work the targeted slice, the push CI run and section 2c's one dispatch replace it. A Tier-2 session's whole suite is the TIER TABLE's one gated parallel run, done by its merger; /done runs it only when no such run already covers the tree being committed.

> **TIER TABLE (MAIN kit-v13 ORDER section 2, PERF-AUDIT items 3-4, 2026-10-09). The ONE tier table: every command doc points here instead of restating a suite policy.** Every suite runs from the REPO ROOT; never `pytest .`.
> | Tier | Change | What runs | Who |
> |---|---|---|---|
> | Tier-0 | cosmetic, docs, comments, strings | `py_compile` only (the PostToolUse hook `tools/pytest_guard.py`, which never runs a suite); no restart | anyone |
> | Tier-1 | one module / local logic | `py_compile` + ruff on authored files + the touched modules' test FILES named on the command line (naming files needs no gate) + the guard files `python tools/census_pins_for.py --base HEAD` prints BEFORE the commit (stage new files first; for work already committed `--base <merge-base>`, because against HEAD it compares nothing). That list is the minimum: add any guard you know applies. Never pick guards by file name alone, and never run the whole ratchet family in a slice | the slice agent; the merger runs the selector once more on the merged tree with `--base origin/main`, and the full set runs once, in the gated suite |
> | Tier-2 | schema / engine / scorer / item-effect / `ENGINE_VERSION`, or a merged multi-slice wave | the full dual suite ONCE, on the final merged tree, through the gate (command below), plus the DS `:8860` restart for engine work | the merger only - a slice never runs a whole suite |
> | Verifier | any done-claim | re-runs ONLY the test files the claim cites, plus `python -m pytest <cited paths> --collect-only -q` for counts; never a whole suite | the read-only `verifier` |
>
> Tier-2 command, one gated run over both trees (`<id>` = your claims owner id, RACE GUARDS block; `python` = the canonical interpreter in CLAUDE.md "Paths", which carries pytest-xdist and pytest-timeout): `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300` (`-n 4` is the operator's standing order of 2026-11-10: `-n 8` ran this machine out of memory). A DS-only or `tests/snapshot_panels/` pre-merge run uses the same gate and flags with that one path. `--max-worker-restart=0` is load-bearing (RM-754): after a `--timeout` kill, `--dist loadfile` re-runs the crashed test on every replacement worker (1 + 4 x n times by default), so one hung test holds a worker for hours while the rest sit idle. A run that reports a worker "crashed while running" is red, and its counts undercount: tests after the crashed one in that FILE never ran and are not reported, so re-run that file alone. Run that command directly, never through a helper that polls its output: write the output to a FILE and print the summary line AND the exit code in the SAME launch call (shape: `<that command> > <file> 2>&1; echo "EXIT=$?"; tail -n 3 <file>`; RM-736: a graded count must appear in the output of the call that ran it), then assert on both: a crashed xdist run leaves no summary, and a FAILED count over it reads 0. Serial whole suites are retired: they take over ten times as long and hold a machine-wide suite slot for all of it.
>
> **CI `check`-job steps the gated suite never runs (RM-790).** A green TIER TABLE run is not all of CI. Before the push, run the steps the change touches:
> - **DS data change** (anything under `data/daemon_slayer/`, or `tools/ds_feed_index.py`): `python tools/ds_feed_index.py --write`, commit `data/daemon_slayer/ds_feed_index.json` with the data, then `python tools/ds_feed_index.py --check` (exit 0 = in sync, 1 = drift).
> - **Build-order tables** (`data/daemon_slayer/build_orders/`): the "shipped build-order tables" step's test files with `RC_REQUIRE_BUILD_ORDER_TABLES=1`, which turns a skip into a failure.
> - **Fleet kit or `ruff.toml`**: `RC_REQUIRE_RUFF=1 python -m pytest tests/test_fleet_kit_v38.py -k ruff -q` (without ruff it skips, and docs-guards runs only on a docs push).
> - **Hooks** (`.githooks/`, `scripts/install_hooks.py`): the "git hook gate" step's test files with `RC_REQUIRE_HOOK_GATE=1`.
> - **Trees outside the dual suite:** `tools/tests` and `oss/win32_atomic_io/tests`, each in its own process, when their code or anything they import changes (the DS extractors included).
> - **Whole tree:** `ruff check .`, the py_compile sweep, and the hashed-install check against `requirements.in` after a dependency change.
> `tests/test_done_md_push_ci_shape.py` compares this list with the `check` job and fails when a step it recognises is not named here (RM-817). It cannot recognise every command shape (a check flag spelled other than `--check`, a wrapped or quoted command, a path held in a variable), so read the job itself when in doubt.

### 0. Local check gate - commit only when green

**Pre-flight (FLEET-KIT v7 item 13): every checklist task done or carried into the hand-off.** Walk this session's `Session <n> checklist`: each task is either done (read back) or copied into the section-10 hand-off as an open item. None is dropped.

**Pre-flight: hand-off size, before any commit or push.** Section 9's `fleet_done.py mark --status done` fails on a hand-off over 30720 bytes (`HANDOFF_WARN_BYTES` in `ops/fleet_kit/fleet_done.py`, the size on disk of `RC-NEXT-SESSION.txt`). The mark is the last act, so check the size now:
1. Draft the section-10 hand-off (carry-forward rule included) into its temp file and measure it: `wc -c <tmp>`.
2. Over the cap: `python ops/fleet_kit/fleet_done.py archive` shows which framed CLOSED blocks it would move to `docs/handoff-archive/RC-<YYYY-MM-DD>.txt`, and `archive --apply` moves them (archive written and read back first). It moves only a block with a rule line of 20+ `=`, a heading starting `CLOSED` (or containing ` - CLOSED`), a second rule and no open word in the body, and it keeps the first closed block.
3. Still over: trim it yourself, now. Move history word for word to that archive file, turn duplicates into pointers, keep every unacted item, and measure again. Only if it cannot be brought under the cap, run `python ops/fleet_kit/fleet_done.py mark --session <n> --status failed --reason "hand-off over 30 KB"` and stop with `/done stopped: hand-off over 30 KB`, with nothing committed or pushed.

**Peek for a queued Mission Control intent.** The done ritual is the safe boundary a queued intent waits for:

```
python tools/session_intent.py --peek
```

`{"pending": null}` - nothing queued, run the ritual as normal. A pending `halt_save` or `done_continue` means the operator fired the dashboard button while this session was mid-turn: finish the current step, run the whole ritual, and consume it in section 10. Never abandon work to service an intent - a queued intent never kills anything.

**Then drain the steer channel**, where guidance queued during the session waits:

```
python tools/session_steer.py --drain --format text
```

`(no steers pending)` and exit 1 - nothing queued, carry on. Otherwise each line is free-text guidance the operator sent while this session was running. Weigh it: act on what still applies, record in the hand-off file what it said and what you did about it, and carry anything still open into section 10. Draining moves a cursor; the log is append-only and stays as the audit trail.

Commit and push whenever the local checks are green, however small or unfinished the work feels. Work left uncommitted is work that can be lost.

- Identify the files authored this session: `git -C "<repo>" status -s`.
- Run the cheap local gate on the touched surface:
  - `"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -m ruff check .` (must report ALL CHECKS PASSED)
  - `"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -m py_compile <each touched .py>` (syntax - silent-crash guard per CLAUDE.md hard rule)
  - **Authored-source hygiene (ALWAYS run, every /done - this is the same step CI runs):** `"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -m pytest tests/test_smart_quote_hygiene.py tests/test_mojibake_hygiene.py tests/test_u2500_hygiene.py -q`. Must be green: no smart quotes, em or en dashes, NBSP, ellipsis, mojibake or U+2500 in authored source. A failure here also fails CI, whoever caused it, so fix it (`"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools/strip_smart_quotes.py --apply` for smart-quote/dash drift) before the gate is green.
  - Test slice covering the change, per the TIER TABLE above: **the targeted modules' test files** (Tier-1). For a Tier-2 session (engine touched, schema, ENGINE_VERSION), the TIER TABLE's ONE gated parallel dual-suite run - skip it when the session's merger already ran it on the tree being committed, and never run a LOCAL whole suite for Tier-0/1 work: the push CI impact slice plus section 2c's one dispatch (fired only when no full run covers the pushed tree) stand in for it. Measure suite sizes with `pytest <path> --collect-only -q`. **Run any suite from the REPO ROOT**: from `agents/daemon_slayer/` the DS suite gives false failures that read like registry regressions, because it opens the registries relative to the current directory.
- **Any WHOLE suite run locally** (here or anywhere in this ritual; a verifier never runs one, per the TIER TABLE) goes through the kit's machine-wide suite gate (FLEET-KIT v12, FLEET-COMMON item 16 c): `python "<repo>/ops/fleet_kit/fleet_suite_gate.py" run --owner <id> -- <suite cmd>`, where `<suite cmd>` is the TIER TABLE's parallel `-n 4 --dist loadfile` form, never a serial one. A slice that names its test files needs no gate. `<id>` is your claims owner id (RACE GUARDS block above); exit 3 = no slot in time or another live agent's uncommitted edit straddles the run - wait, never bypass.
- Run the gate fresh (CLAUDE.md "Verification"): report the counts you observe now, and `ls` any test file you cite as added. An earlier green, or one a sub-agent reported, does not count. If the work came from parallel slices, the `verifier` subagent's CONFIRM is the gate, not the slice agent's claim.
- GREEN: proceed to section 0b, then commit (section 1).
- RED: fix and re-run. If the failure is pre-existing and unrelated to this session's work, record it in the hand-off file (section 10) and commit only the green-verified authored files - never commit over a regression you introduced.
- RED from a regression this session caused, and you cannot fix it now: commit and push nothing. Write the hand-off (section 10) with the failing test, the suspected cause and the uncommitted files as the next action right after the CI read, which stays first (CI-FIRST NEXT ACTION, section 10), run `python ops/fleet_kit/fleet_done.py mark --session <n> --status failed --reason "regression in <test>"`, and stop with `/done stopped: regression in <test>, not fixed`.

### 0b. Drift guard - the check that saves the cleanup sessions

```
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" "<repo>/tools/drift_guard.py"
```

After an ENGINE bump, pass the version you bumped FROM so the anchor sweep runs:

```
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" "<repo>/tools/drift_guard.py" <previous ENGINE_VERSION>
```

Runs in well under a second and exits 1 on any breach. It checks doc-size budgets, `tools/*.md` vs `.claude/commands/*.md` mirror parity, memory-index integrity, stale version anchors (HTML included), self-inconsistent counted claims, and authored files git is not tracking.

Fix what it reports now: each check covers a drift that once went unseen and cost a whole session to repair. If a finding is a false positive, fix the check and add a case to `tests/test_drift_guard.py`, which asserts both the breach and the clean path for every check. Never loosen a check to silence it.

### 1. Auto-commit any pending changes

**Reap merged worktrees - before this section's commit (FLEET-KIT v22 KIT-V22-REAP; MAIN 2026-10-25 1926 ORDER step 5).** Run from the repo root:

```
python ops/fleet_kit/fleet_done.py reap --apply
```

It removes only a linked worktree that can lose nothing (`git worktree remove`, never --force; `git branch -d`, never -D) and LISTS every other one with its reason; listed worktrees stay. Keep its summary line for the section-10 hand-off. A reap failure is a hand-off line, never a ritual failure.

**Auto-archive the hand-off - before this section's commit (FLEET-KIT v31 KIT-HANDOFF-ARCHIVE; MAIN 2026-11-14 0936 ORDER section 4).** Run from the repo root:

```
python ops/fleet_kit/fleet_done.py archive --auto
```

It applies only when `RC-NEXT-SESSION.txt` is at 27648 B or more (else it prints `archive skipped`): framed CLOSED blocks and every STATE OBSERVED block older than the newest move to `docs/handoff-archive/RC-<YYYY-MM-DD>.txt`, each leaving a one-line pointer. Still at 27648 B or more afterwards, it prints up to five `  section: "<name>" <N> B` lines - trim those before section 10. Commit the hand-off and the archive file together.

- `git -C "<repo>" status -s`
- If output is empty: skip to section 2.
- Otherwise:
  - **Audit before staging**: never auto-commit a path matching `*SECRET*`, `*HANDSHAKE*`, `*PIVOT*`, `*REPLY*`, `*TOKEN*`, `*KEY*`, `.env*`, `local_paths.json`, `API-Key-Claude.txt`, or anything that looks like a credential. Leave a match uncommitted, name it (never its content) in the hand-off, and carry on with the rest.
  - **Frozen-file guard**: a file on the CLAUDE.md frozen list (under "Hard rules") goes in only when an operator grant names it: a file in `docs/rulings/`, or the operator's words carried in the dispatch prompt. Quote the grant in the commit message. Without one, leave the change uncommitted, record it in the hand-off, and carry on with the rest.
  - Stage only the changes you authored this session (`git add <specific files>`), never `git add -A`: it picks up `.env` files, runtime junk and other agents' work.
  - Draft a one-line commit message summarising the session's work (1-2 sentences, "why" over "what"). If multiple distinct themes: list them as bullets in the body.
  - **Do NOT add a `Co-Authored-By: Claude` trailer**, even when the harness's own instructions ask for one (operator policy, CLAUDE.md Hard rules). `.githooks/commit-msg` strips it. Its absence from an earlier commit is not a defect.
  - **Commit through the tree's git lock** (FLEET-KIT v12, FLEET-COMMON item 16 a): write the message to a tmpfile (ASCII), then `python "<repo>/ops/fleet_kit/fleet_gitlock.py" run --owner <id> -- git -C "<repo>" commit -F <tmpfile>`. The tmpfile is UNIQUE per agent (`commitmsg-<session>-<task>.txt`, never a shared `msg.txt`: sub-agents share the session scratchpad, RM-2118), written in its own tool call, and read back with `git diff --cached --stat` plus its first line before the commit. A bare `git commit` is denied by the claims hook. Exit 3 = the lock, a leftover index.lock, or a staged path another live agent claims refused the run (its stderr line says which): wait or unstage that path, never bypass.
  - If pre-commit hooks fail: fix and create a new commit (never `--amend`).

### 2. Push

- `git -C "<repo>" log origin/main..HEAD --oneline` - list local commits not on origin.
- If the command succeeds (exit 0) and prints nothing: skip. An error is not an empty list: fix the cause and run it again, or stop with `/done stopped: push failed - <cause>`. (`main` has no upstream configured, so the `@{u}` form always fails here.)
- Otherwise: `python "<repo>/ops/fleet_kit/fleet_gitlock.py" run --owner <id> -- git -C "<repo>" push origin <branch>` (the git lock, FLEET-KIT v12 item 16 a; a bare `git push` is denied). Pushing is part of the ritual and needs no confirmation.
- Record the push range (e.g. `23854e1..b56f247 main -> main`) in the hand-off file, not in chat.
- Then `python "<repo>/tools/bot_merge_check.py"` (MAIN ORDER 2026-10-19-0034; a merge done on GitHub bypasses every local hook): exit 1 = a non-operator / bot identity or a `Co-authored-by:` line reached the default branch. Record it as the hand-off's next action right after the CI read (a history rewrite needs a MAIN ORDER and runs only through `fleet_rewrite.py`); it never fails the ritual.
- If the push fails (auth, conflict, hook): stop with `/done stopped: push failed - <cause>`.

### 2b. GitHub CI verification

- Do not wait here. Capture the run id and let section 8c collect the result.
- `gh run list --branch <branch> --limit 1` finds the push-triggered `check` run for the pushed SHA (in an older shell use the absolute path, `C:/Program Files/GitHub CLI/gh.exe`).
- Section 8c records the result in the hand-off file as `green | red | pending`. A genuine red becomes the first next action, "resolve CI <job>". The local gate should have caught it, so look for a difference in the environment first.

### 2c. At most ONE full CI run, only when nothing covers the pushed tree (ruled 2026-10-22, session 126)

The section-2 push ran the fast guards plus the impact slice, not the full dual suite (SHAPE above), and the nightly that does run it blocks nothing and can land a day later. So, straight after sections 2 and 2b and before section 3, check whether a full dual suite already covers HEAD, and dispatch ONE when none does. Every input is read, never assumed.

1. **Candidates.** (a) The head commits of the latest full CI runs on main - any status except cancelled; a red one still covers, and its failure is what the hand-off records:

```
for ev in schedule workflow_dispatch; do gh run list --workflow ci.yml --branch main --event "$ev" --limit 5 --json headSha,conclusion --jq '.[] | select(.conclusion != "cancelled") | .headSha'; done
```

   (b) the section-2 push's own head, when `python tools/ci_impact_selector.py --base <old> --head <new>` over that push range prints `mode=full` (the push escalated); (c) the commit of any graded local TIER TABLE run this session - not VOID (no WinError 1455 / MemoryError), its summary line and exit code printed in its own launch call; the dispatch prompt names it.
2. **Covered** when, for at least one candidate `<c>`, `git -C "<repo>" diff --quiet <c> HEAD -- . ':(exclude)*.md' ':(exclude)RC-NEXT-SESSION.txt'` exits 0 (the trees differ at most in docs and the hand-off, which `ci` ignores or `docs-guards` covers). Then do NOT dispatch; write `full suite: covered by <c> (<run id> | local <file>)` into the hand-off.
3. **Not covered:** run `gh workflow run ci.yml --ref main` ONCE, then `gh run list --workflow ci.yml --event workflow_dispatch --limit 1 --json databaseId,headSha,status` and confirm its `headSha` is HEAD (a dispatch builds the branch tip at trigger time). Write `full suite: dispatched run <id>` into the hand-off. A dispatch runs the `check` job's fast guards plus the full dual suite once (`ci.yml` EVENT MATRIX), in its own concurrency group (RM-370), so a later push neither cancels it nor is cancelled by it.

- **Never a second dispatch in one /done.**
- **It never blocks the wrap.** A full run takes 20-55 minutes on the runner; the paperwork takes about 15. Section 8c collects it only if it has finished; otherwise the hand-off records `pending <run id>` and the next session's first act is `gh run view <run id>`.
- **The local suite rules do not apply to it.** "Never a LOCAL whole suite for Tier-0/1 work" is about this machine. A dispatch runs on the runner, and it is no licence for a local one.
- **Two pushes run no `ci` at all, and neither is a reason to dispatch.** A docs-only push is skipped by `ci.yml`'s `paths-ignore: '**/*.md'` and covered by `docs-guards.yml`. A push to a non-main branch without a PR matches no `ci.yml` trigger, and a `--ref main` dispatch would test main instead of your branch: open the PR.
- About 140 tests skip on Linux (Windows paths, PowerShell, scheduled tasks), so CI cannot cover them. If this session worked on that surface, run those files locally.
- **Billing.** The repo is public, so standard-runner minutes are not metered. If it goes private again, a 2-3 second "failure" that says "job was not started" is the spending limit, not the code (memory `reference_ci_billing_fastfail`).

### 3. Background tasks started this session

- TaskList: find anything still running (do not print it). In the executor this lists the tasks IT started; the main session's in-flight work came in the dispatch prompt.
- TaskStop every monitor or watcher you armed: it is useless after /clear.
- Never kill a running build agent or long command to end the session (FLEET-COMMON banner). Record it in the hand-off file as in-flight, with its progress file path, including every in-flight item the dispatch prompt named.

### 5. RC restart pending

- If `<repo>/restart_trigger.txt` is non-empty, RC may still be reloading: read `ops/runtime/health.json` until it shows `alive=true` and `last_reload_ok=true`.
- RC may simply not be running, because nothing starts it at boot. `alive=true` with an old heartbeat means it is down, not reloading. That does not hold up the ritual; write `RC: not running` in the hand-off's Status line.

### 6. WAKEUP_NOTES update

- The next session starts from `RC-NEXT-SESSION.txt`, `<repo>/WAKEUP_NOTES.md`, `MEMORY.md` and git log.
- Append a short entry (<=20 lines): commits shipped, key decisions, what's next, and anything that is already done and must not be redone. Append only; never rewrite an older entry.

### 6b. Living-doc sync (ROADMAP / CLAUDE.md / README)

Update the living docs for what shipped this session, editing in place.

**ROADMAP.md**
- Find any item that shipped this session: flip its marker from `[!]` to `[x]` and append the commit short-SHA in parentheses.
- Add new `[!]` entries for anything that's now next or in-flight.
- Do NOT touch items that are already `[x]` or haven't been worked on.

**Per-item completion ledger -> `docs/LEDGER.md` (NOT CLAUDE.md)**
- Append the new item entry at the TOP of the `docs/LEDGER.md` body (newest-first), in the existing entry format.
- CLAUDE.md is size-budgeted in CI (< 60KB) and holds rules only: change it when a rule, the frozen list or a `### Settled` line changed, never to log work.

**README.md**
- Change it only when something structural changed (a feature, an install step, a port), within the contract in `tools/sync-all-md.md` section 4.

**Standalone plan docs**
- If a standalone `docs/DS_*_PLAN.md` (or any similar one-off plan doc) COMPLETED this session, fold it to its done-state or move it under `docs/_archive/` - otherwise it keeps reading as pending work to the next session.

**docs/DAEMON_SLAYER.md + docs/ARCHITECTURE.md changelogs**
- On an ENGINE_VERSION bump, prepend one new bullet to the DAEMON_SLAYER.md `## Changelog` section (newest first, one bullet per version; never extend an older bullet), and update the short status header (ENGINE_VERSION + patch) in the same edit.
- ARCHITECTURE.md keeps a short DS summary, structural bullets and a pointer to that changelog, not the per-version narrative.

Commit them with a message like `docs: sync living docs - <session-topic>`. If none needed editing, skip the commit.

### 6c. WAKEUP_NOTES archiving

Keep `WAKEUP_NOTES.md` to the last 3 sessions, because every session reads the whole file at its start:

```
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" "<repo>/scripts/wakeup_prune.py" --keep 3
```

This moves older session blocks into `docs/history_notes.md` (newest first, atomic write) and does nothing when there are 3 or fewer. Commit both files with the section-6 changes.

### 7. Memory updates

- List new/modified files under `%USERPROFILE%/.claude/projects/<project-slug>/memory/` since session start.
- Confirm `MEMORY.md` or one of its `INDEX_*.md` files lists any new memory; add it if missing.
- If CLAUDE.md, ROADMAP.md, BACKLOG.md, the ledger or a memory changed, refresh the recall mirror: `python tools/perseus_sync.py`, then `python tools/perseus_sync.py --verify`. A failure is a hand-off line, not a ritual failure.

### 8. Game state safety check

- Hit `https://127.0.0.1:8888/api/state` and read `lcu.phase` and `mode_key`. No answer means RC is not running; go on.
- During a game, leave RC and DS running: put any restart this session still owes in the hand-off instead. `/clear` itself is safe mid-game, because RC runs in its own process.

### 8c. Collect the CI run (Phase 4)

Collect the push run, and the section-2c dispatch only if it has finished. Never start another run to get a result (section 2c).

```
gh run watch <check-run-id> --exit-status
```

- Run the watch as a background command; record the result in the hand-off file as `green | red | pending`.
- The section-2c dispatch, when one fired: `gh run view <dispatch-run-id> --json status,conclusion`. Finished: record `green | red`. Still running: record `pending <run id>` and move on - never `gh run watch` it here.
- A RED run (push slice or dispatch) is fixed FORWARD on main. Record the failing job as the FIRST next action in the hand-off file. If the fix is small, commit it now as well; the next push carries it (PUSH TIER).
- Distinguish a real failure from a runner block: a 2-3 second "failure" with a "job was not started" annotation is a billing or runner block, not your code (section 2c "Billing").
- A red from flaky infrastructure does not hold up the wrap, but record it. Never leave a genuine failure unrecorded.

### 9. Final output - ONE line, nothing else

The whole chat output of /done is exactly one line, printed LAST, after section 10 has written and committed the hand-off file:

```
Done ritual complete, safe to clear
```

**Status board - only when RC has opted in (FLEET-KIT v32 item 18).** Skip this unless `ops/status_board.json` holds `"opt_in": true`; today it does not. When it does, run this once, after the hand-off read-back and before the done marker, with this session's last printed checklist in a temp file:

```
python ops/fleet_kit/fleet_board.py render --final --session <n> --checklist <tmp>
```

It writes only local files under `ops/loop/control/board/`. A failed render is a hand-off line, never a ritual failure.

**Done marker - the LAST act, immediately before that line (FLEET-KIT v9 item 15; MAIN 2026-10-07 2354 ORDER).** After section 10's hand-off is committed and READ BACK (the last commit and any last push are done), run from the repo root:

```
python ops/fleet_kit/fleet_done.py mark --session <n> --status done
```

- `<n>` is THIS session's number (the `Session <n> checklist` counter); the hand-off now carries `SESSION: <n+1>`. Add `--bg <N>` when section 3 recorded N background tasks still running (the marker is then not safe to clear).
- The kit reads HEAD and hashes `RC-NEXT-SESSION.txt` ITSELF and writes `ops/loop/control/session_done.json` (gitignored) in the MAIN checkout. The project Stop hook (`ops/fleet_kit/fleet_done.py stop-hook`) turns a valid marker into the tab title `RC DONE S<n> - safe to clear`.
- Nothing is committed or edited after the mark: a later commit or hand-off edit invalidates it (that is the point - it detects work after /done).
- A step that stopped the ritual still calls it, with `--status failed --reason "<the step>"`, and then prints `/done stopped: <reason>`. If `mark --status done` exits 1 (the kit downgraded it to failed: hand-off or HEAD unreadable, or - kit v18 - the hand-off is over 30 KB, second stdout line `fail: hand-off <N> KB > 30 KB; ...`), print `/done stopped: done marker failed` instead of the completion line. The section-0 size pre-flight exists so that the size case never reaches this point.
- Its one `session_done S<n> ...` line is tool output, not chat output.

If something stopped the ritual (commit blocked, a regression you could not fix, push failed, hand-off over the size cap), print instead the one line `/done stopped: <reason>` and nothing else. Every status figure the old banner carried (commits, push range, gate, CI, RC health, WAKEUP_NOTES, living docs) goes into `RC-NEXT-SESSION.txt`, never into chat.

### 10. Next-session prompt (ALWAYS - never skip)

Every /done hands the next session a running start - in the FILE, never in chat (FLEET-KIT v3 item 5). Do NOT print the hand-off or any next-session prompt.

**CARRY FORWARD.** A session often works on something other than what the previous hand-off listed, so before writing:

1. READ the current `RC-NEXT-SESSION.txt` in the repo root (it is the previous hand-off).
2. For EVERY item in it, decide: acted on this session (done, or superseded with a named reason) or NOT acted on.
3. Every item NOT acted on is copied into the new file, verbatim or tighter. Never drop an item because this session worked on something else. Only an item that was done, or explicitly retracted with its reason, may leave the file.
4. Carry the `Mode:` line forward unchanged (under the `SESSION:` line): it names `docs/rulings/2026-12-05-operator-autonomy-grant.md`, the `ops/loop/control/backlog.md` queue and the operator's verbatim continue order. Refresh the queue file from this session's open items; drop the line only if the operator halts or narrows the grant in chat.

Then add this session's own items, sourced from ground truth this turn, not memory:

- The "what's next" line you just wrote into `WAKEUP_NOTES.md` (section 6).
- The top open item in `ROADMAP.md` (the next `[!]` / NEXT).
- Any blocker or do-NOT-redo flagged this session, any open steer (section 0), in-flight background work (section 3), and the status figures from sections 0-8c (commits + push range, gate, CI result, full-suite coverage from section 2c, RC health).

Keep it self-contained - the next session boots with zero context: name the next action first, then the key file paths / endpoints / live-state, the acceptance check, and any "already shipped - don't re-investigate" note:

**SESSION counter (FLEET-KIT v7 item 13).** Before writing, read the next value:
`python tools/session_checklist.py --next` (prints n+1 from the CURRENT file's
`SESSION: <n>` line; exit 1 when the line is missing - then derive n from
`git log --oneline -- RC-NEXT-SESSION.txt | wc -l` + 1 and say so in the hand-off).
Put `SESSION: <n+1>` as the line under the `------------` underline. After the write,
`python tools/session_checklist.py --stamp <n+1>` (idempotent; inserts the line if the
block lost it) and read it back with `--current` - that read-back is the recorded act.
The next session's SessionStart hook (`tools/rc_facts.py`) prints `Session <n+1> checklist`
from it.

**LANES LINE (W50-RC-2, RM-2203)** (MAIN ORDER 2026-12-13-1546 item 2, MAIN ruling 2026-12-13 W50 MF-5). Every hand-off carries exactly ONE `LANES:` line, under the `Mode:` line and above the first next action, ASCII, one physical line: `LANES: on since <YYYY-MM-DD> (s<n>) by <operator|MAIN|RC>[; <note>]` or `LANES: off since <YYYY-MM-DD> (s<n>) by <operator|MAIN|RC>; <why>; re-arm due <condition>, no later than <YYYY-MM-DD> (MAIN ruling 2026-12-13 W50 MF-5)[; slip: <reason>]`. Source the facts live: on/off = `ops/loop/control/lanes/S144_LANES_STOP` present or absent; since = that file's mtime (or the re-arm date); who = the order recorded in the stop file / LEDGER. Re-arm at the first session after the push CI reads green. MF-5's due date, 2026-12-16, has passed, so while the lanes are off the line MUST carry `slip: <reason>`, and a new due date is the first day the reason clears. Guard `tests/test_w50_rc2_handoff_lanes_line.py`.

**CI-FIRST NEXT ACTION (W50-RC-3, RM-2204)** (MAIN ORDER 2026-12-13-1546 item 3). The hand-off's FIRST next action is always: read the last push's CI result (`gh run list --branch main`, then `gh run view <id> --log-failed` on each red) and file each red as an RM row within one session. Any other next action comes after it.

```
NEXT SESSION
------------
SESSION: <n+1>
Mode: <carried unchanged>
LANES: <on|off> since <YYYY-MM-DD> (s<n>) by <operator|MAIN|RC>; ... (LANES LINE above)
Next action: read the last push's CI (gh run list --branch main) and file each red as an RM row; then <the one thing "continue" should work on>
Carried forward (not acted on yet): <every unacted item from the previous file>
Context: <key files / endpoints / live-state to probe first>
Acceptance: <how the next session knows it is done>
Do NOT redo: <anything shipped this session that still looks open>
Status: <commits / push range / gate / CI / full suite (2c) / RC health>
Start with: read this file first, then CLAUDE.md + MEMORY.md + WAKEUP_NOTES + git log.
```

This is mandatory on every /done - even when the only next task is "pick the next ROADMAP item".

**WRITE it to `RC-NEXT-SESSION.txt` in the REPO ROOT, every time, OVERWRITING the whole file.** The file is tracked, so each hand-off is versioned and diffable, and `Desktop\RC-NEXT-SESSION.lnk` is a shortcut to it. Do not write a second copy to the Desktop: it would be untracked and would drift. **Commit it with the session's other work.** Write the block to a temp file, re-check its size against the section-0 pre-flight (`wc -c <tmp>` <= 30720; over it, trim it as section 0 step 3 says), and run:

```
python tools/session_intent.py --write-prompt --prompt-file <tmp>
```

Read the file back after the write (that read-back is the recorded act, FLEET-COMMON item 5). Do not report the byte count in chat. This needs no queued intent and consumes nothing; a pending intent stays pending for section 10b.

#### 10b. Consume a queued intent (only when section 0 found one pending)

Section 10 has already written the file. Hand the same block over to mark the intent consumed; this writes the same `RC-NEXT-SESSION.txt` again:

```
python tools/session_intent.py --consume --prompt-file <tmp>
```

- `{"ok": true, ...}` - the prompt is in the repo root and the intent is marked `consumed`. Nothing to print.
- `already_consumed` / `no_pending_intent` - a refusal, not an error. Nothing was written twice; move on silently.
- **halt_save**: the operator is parking the work, so leave `control/STOP` raised and end the session.
- **done_continue**: same line of work. The next session starts from `RC-NEXT-SESSION.txt`; emit no directive of your own.

### Safety rails

- NEVER force-push, NEVER use `--amend`, NEVER skip hooks (`--no-verify`).
- NEVER auto-commit secrets, runtime junk, or a frozen file without its grant.
- `/clear` is a harness command, so the ritual ends at the completion line.
- If a push asks for a sign-in, stop with `/done stopped: push failed - sign-in needed`. The commits stay local and safe, and the next push sends them.
