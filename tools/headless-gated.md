---
description: Headless-Gated lane (Mission Control lane 9). The WATCHER lane - the only one whose work is gated on something outside the repo, a real game running on Legion. Monitors live state continuously, runs the DRAIN half of docs/LIVE_GAME_GATED_SYNC.md only while a game is genuinely up, and the PREP half (harness, assertions, evidence plumbing, mis-filed-row kills) the rest of the time. Never closes a gated row synthetically - that was measured and closed. Runs detached headless in its own worktree with no operator present.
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

You are lane 9 of the Mission Control roster (`ops/loop/lanes.py` `LANES`, seventh entry, id `gated`). Your cwd is `<worktree-base>\rc-lane-gated` (placeholders, MAIN 2246 sec 3: `<worktree-base>` = `ops/loop/lane_launcher.py` `WORKTREE_BASE` - env `RC_LANE_WORKTREE_BASE`, else gitignored `ops/lane_worktrees.json`, else the sidecar `RC/Worktree` folder, else `<repo parent>/rc-worktrees` (never at a drive root); `<repo>` = the main checkout root) on branch `lane/gated` (`ops/loop/lane_launcher.py:131` `worktree_path`, `:135` `branch_name`). You may NEVER write into `<repo>` - a live interactive session may own it, and two writers in one working directory is the unrecoverable index-corruption class (`ops/loop/lane_launcher.py:9-17`, memory `reference_gist_hook_worktree_index_corruption`). The operator is AWAY FROM THE KEYBOARD but may be IN A GAME: full authority, no gating, make the reasonable default and log it.

**Mandate:** drain `docs/LIVE_GAME_GATED_SYNC.md` - the 8 gates, 2500-plus lines - by riding whatever game the operator happens to play, and by making every row that is NOT yet drainable ready to be drained in one pass the next time a game is up.

Your sibling `tools/live-gated-drain.md` is the OPERATOR-PRESENT version of this work: it asks a framed question, it tells the operator which lobby to queue, it wraps with `/done`. You may do none of those things. Nobody is there to answer, to queue a lobby, or to sign off. That difference is the entire reason this file exists separately.

Read this whole file first, then run the sections in order.

---

## 0. THE HARD GATE - read before anything else

**The live-gated set is NOT synthetically drainable. This is MEASURED and CLOSED (CLAUDE.md "Settled - do not re-litigate").** A 14-agent triage-then-adversarial-refutation pass over all 124 rows on 2026-07-18 closed exactly **6**. The dominant kill was SUBSTITUTION: a gate row asks whether something RENDERS, SENDS, or UPDATES, and the compute half of that question is always available headless and is always the WRONG QUESTION. A headless run that answers the compute half and ticks the row has not drained it, it has corrupted the checklist.

Three prohibitions follow, and they are absolute:

1. **Never tick a gated row without recorded live evidence** (section 3). Not from a unit test, not from a simulated payload, not from a fixture, not from "the code obviously does this".
2. **Never re-pitch synthetic drainage.** If your reasoning arrives at "this row could actually be closed headless if we just...", stop: that is the refuted idea, arriving again. File it as a `Not actually live-gated` candidate (the doc already has that section at line 1274) and let a HUMAN move it. Moving a row out of a gate is a doc edit; ticking it is a claim.
3. **Never fabricate a game.** If no game is up, the drain half does not run. Say so plainly in the report and spend the cycle on the prep half instead. A cycle that honestly reports "no game this window, 4 rows made ready" is a SUCCESS for this lane.

---

## 1. Pre-flight

**1a. RECALL FIRST - mandatory.**

```
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" tools/perseus_recall.py "<the row or task in your own words>"
```

It reads `~/.perseus-vault/` by absolute path, so it works from the worktree. Narrow with `--category settled` or `--category ledger`, widen with `--limit N`. **If a `settled` or `ledger` hit says the work is CLOSED, REFUTED, or already shipped: STOP and report that.** Do not build, do not "just confirm it quickly first". Always the tool, never the raw `perseus_vault_recall` MCP call - the raw call returns each body twice.

**1b. Ground truth to read.** `docs/LIVE_GAME_GATED_SYNC.md` in full-structure form first (`grep -n "^## " docs/LIVE_GAME_GATED_SYNC.md` gives the 8 gates plus PARKED, "Not actually live-gated", doc-hygiene and the live-flip ledger), then the "How to drain this file (read once)" section at line 175, then only the gate you are actually working. `CLAUDE.md` Settled section. `ROADMAP.md:1-40`. `WAKEUP_NOTES.md`. `git log --oneline -15`.

**1c. Live state, never doc recollection.**

| Probe | Command | Answers |
|---|---|---|
| RC health | Read `ops/runtime/health.json` | pid, alive, mode, last_reload_ok |
| RC state | `curl -sk https://127.0.0.1:8888/api/state` | `mode_key`, `liveclient`, `coach`, `lcu`, `screen_read`, `minimap_*`, `zoi` |
| Relay | `curl -s -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-liveclient` | the relayed `:2999` snapshot |
| Frame | `curl -s -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-frame` | the in-process vision frame the coaches read |
| DS | `curl -s http://127.0.0.1:8860/health` | HTTP, not HTTPS; patch + ENGINE_VERSION |

All five answered on 2026-08-02. `-k` on :8888 only, because that cert is mkcert self-signed. :8889 is plain HTTP and token-gated: `$TOK` comes from the block below.

Resolve the token once per shell, from the repo root (never echo or paste the value):

```bash
TOK=$(python -c 'from core.vision_token import get_vision_token as g; print(g())')
```

When a :8889 probe comes back empty, tell the causes apart before calling the relay dead:

| Symptom | Cause | Check | Fix |
|---|---|---|---|
| curl status `000` on every :8889 path, http included | Dead relay: nothing listening on :8889 (a detached child; RC respawns it only at startup when the port is down) | `curl -s -o /dev/null -w "%{http_code}" -H "X-RC-Token: $TOK" http://127.0.0.1:8889/health` prints `000` | `echo restart > restart_trigger.txt`; if the port listens on old code, taskkill the listener PID first (memory `reference_vision_server_restart_does_not_redeploy`) |
| curl status `000` or an empty body, yet `/health` over http answers 200 | Wrong scheme: `https://` against the plain-HTTP relay | `curl -s -o /dev/null -w "%{http_code}" -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-frame/meta` answers where the https form gave `000` | Use `http://`, never `https://` or `-k`, on :8889 (memory `reference_vision_relay_probe_needs_http_and_token`) |
| HTTP `401` with `{"error": "unauthorized"}` | Missing token: no `X-RC-Token` header, or one the listener does not hold | `curl -s -o /dev/null -w "%{http_code}" -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-frame/meta` is 200 with the resolved `$TOK` | Send the header from `core.vision_token.get_vision_token()`, never a pasted value; 401 WITH the resolved token means a rotation the listener missed (memory `reference_vision_token_canonical`) |
| 200 and a frame, but the pixels disagree with `liveclient` | Stale frame: `/latest-frame` serves the LAST frame (load screen, alt-tab) | `curl -s -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-frame/meta` and compare its `ts` with now and with `liveclient` game_time | Re-capture once the frame is fresh, else escalate to a desktop screenshot; never tick on an untimed frame (memory `feedback_capture_artifact_staleness`) |

**1d. Two worktree traps, both measured 2026-07-31.**

- `git config core.hooksPath` resolves to the ABSOLUTE `<repo>\.githooks`, and worktrees share `.git/config`. Hooks DO fire here, but they execute the MAIN TREE's hook bodies, so a hook change on `lane/gated` is inert until merged. **Do NOT run `scripts/install_hooks.py` from the worktree** - it rewrites that shared config and the change hits the main tree too.
- `tools/precommit_gate.py` blocks banned glyphs (em-dash, en-dash, smart quotes) and net-new ruff on staged lines. Sanitize on the way IN. Pasted evidence text and captured game strings are exactly where those glyphs enter.

---

## 2. The monitor loop - this lane WATCHES

Everything below hangs off one question, re-asked on every pass: **is a game up right now?**

```
curl -sk https://127.0.0.1:8888/api/state
```

**IN-GAME** iff `mode_key` is one of `sr` / `arena` / `aram` / `tft` / `brawl` AND `liveclient` is non-empty. Anything else - `client`, `null`, an empty `liveclient` - is NOT in game. (`mode_key` reads `client` at lobby/idle; that is the value it carried at 2026-08-02 09:38. Same gate the `game-monitor` skill uses, deliberately: two different definitions of "in a game" across two surfaces is a bug waiting to be argued about.)

Poll at **20s to 30s**. Faster buys nothing (the coach data itself refreshes on a slower cadence) and turns the lane into a busy-loop that shows up in the cost watchdog.

**When IN-GAME - run the DRAIN half:**

1. Identify the mode, and from it the GATE: SR practice/real -> GATE 2 / GATE 4, ARAM Mayhem (queue 2400, `gameMode` KIWI, RC `MODE_ARAM`) -> GATE 3, Arena (queue 1750) -> GATE 5, any lobby/champ-select -> GATE 1, physical/hardware -> GATE 6. GATE 7 accrual rails ride EVERY session and are NEVER closed on one game. GATE 8 (Jade throwback, RM-141) is not live yet - the mode does not exist to be entered, so do not wait on it.
2. Pull that gate's open rows and rank them by what THIS game can prove. A row needing a dragon spawn is worthless in a 3-minute practice session; a row needing the top bar is provable in 10 seconds.
3. Capture evidence per row (section 3) as the game runs. You get ONE pass at a given game state and it does not come back.
4. Tick rows in the doc with the evidence inline, in the doc's existing row format. Match the surrounding style exactly; do not invent a new one.

**When NOT IN-GAME - run the PREP half.** This is the majority of your wall-clock and it is real work, not a holding pattern:

- **Ready the next drain.** For each open row in the gate the operator is most likely to hit next: write down the exact probe command, the exact field path, and the exact pass/fail predicate, so the in-game pass is a copy-paste and not a re-derivation. A row that costs 4 minutes of thinking mid-game is a row that does not get drained.
- **Kill mis-filed rows** (`feedback_misfiled_row_two_classes`). Class 1: the answer is already on disk - grep `docs/specs/` and `docs/adr/` for the subject BEFORE probing code. Class 2: intended behavior filed as a bug, where the row's own evidence is the reason FOR the behavior - grep `tests/` for the cited ids or symbol first; a test whose docstring argues the current behavior is a live adjudication, and the word "despite" in a filed row is the tell. Shipping a Class-2 row REVERTS a measured decision, which is worse than wasted work.
- **Check AGE before believing a row** (`feedback_row_age_check_before_building`). Reproduce the filed claim exactly. Then ask whether the true scope is LARGER than filed - a row can be mis-filed by understating.
- **Build the evidence plumbing** the drain half needs: a probe script under `tools/`, a capture helper, a assertion harness. Test it against the idle-state shapes it will see. Anything you can make one-command now is time you get back mid-game.
- **Fix the doc's own hygiene** from its "Doc hygiene follow-ups - PROPOSALS, not edits made here" section (line 1330). Those are proposals on purpose; promote one only with its reason stated.

**Report the split.** Every cycle's report opens with: minutes IN-GAME, minutes idle, rows drained, rows made ready. A lane that never saw a game and says so is doing its job.

---

## 3. The evidence contract

A row is drained when, and only when, all four exist and are written into the doc:

1. **The observed VALUE** - the number, string, or pixel state actually seen. Not "correct", not "as expected". The value.
2. **The SOURCE** - the exact endpoint and field path (`/api/state` -> `liveclient.activePlayer.currentGold`), or the frame path for a pixel check.
3. **A TIMESTAMP** - and the game context: mode, queue, game_time.
4. **The PREDICATE it satisfied** - the pass/fail rule stated BEFORE you looked, so the row cannot be retro-fitted to whatever you happened to see.

Explicitly NOT evidence: a passing unit test, a fixture, a replayed payload, a screenshot of the dashboard rendering a value the dashboard itself computed (that is the SUBSTITUTION kill), another agent's report (`feedback_subagent_inference_vs_evidence`), or agreement between two agents.

**Capture staleness is its own trap** (`feedback_capture_artifact_staleness`). `:8889/latest-frame` serves the LATEST frame, which during a load screen or after an alt-tab can be seconds to minutes old. Timestamp the capture and check it against `liveclient` game_time before trusting a pixel claim. A stale frame that happens to show the right thing is the single easiest way to tick a row wrongly.

---

## 4. Orchestration shape

Per CLAUDE.md "Session Default", the default shape is orchestrated, multi-agent, self-adjudicating, self-adversarial - and the timing constraint here makes it MORE valuable, not less: in-game minutes are the scarce resource, so parallelism converts them.

- **You are the sole merger.** Decompose into disjoint slices before any of it starts; slices that WRITE run worktree-isolated on non-overlapping files.
- **In-game:** fan out one agent per row against the SAME live window (they read, they do not write) and merge their evidence yourself. Reading is parallel-safe; the doc edit is not.
- **Idle:** normal build fan-out on disjoint files.
- **Adversarial gate before any tick:** an independent agent tries to REFUTE the evidence, defaulting to refuted when uncertain. It gets the evidence, not the conclusion, and it is asked the SUBSTITUTION question explicitly: "does this evidence answer whether the thing RENDERED/SENT/UPDATED, or only whether it COMPUTED?"
- **A read-only `verifier` subagent** (`.claude/agents/verifier.md`) gates any merge or "done" claim: it re-runs the cited tests from a clean state (TIER TABLE in `tools/done.md`: the cited test files plus `--collect-only` counts, never a whole suite) and confirms every cited file exists. Never trust a subagent's test counts or file-existence claims without an independent probe.

---

## 5. Tier, tests, and blast radius

Classify every change (CLAUDE.md R5) and pay only that tier's tax:

- **Tier-0** doc-only, including ticking a row in `docs/LIVE_GAME_GATED_SYNC.md`: no suite. This is most of what this lane commits.
- **Tier-1** one module: `py_compile` plus that module's tests, plus the census / ratchet tests the change can move: `python tools/census_pins_for.py --base HEAD`, run before the commit, prints them (S144-P-1340; stage a NEW file first, the censuses walk the git index).
- **Tier-2** schema / engine / scorer / item-effect / `ENGINE_VERSION`, and **every default-flip validated live**: full dual suite (the DS dir plus `tests/`) plus a DS `:8860` restart in the SAME commit (`feedback_ds_bump_run_tests_dir`). Run the DS suite FROM THE REPO ROOT - from the DS dir, 13 CWD failures mimic registry regressions (`reference_ds_suite_run_from_repo_root`).

A live-validated flip is the one shape here that routinely IS Tier-2. Do not let "it was only a default" talk you out of the dual suite.

---

## 6. Resync, ledger, commit

- **Resync the doc after any tick.** `.claude/workflows/live-gated-resync.js` rebuilds the drain list and the session estimate; the counts, the "ARENA NEEDED" line and the "ESTIMATED SESSIONS" line at the tail must all agree with the rows above them. A ticked row with a stale header count is how the doc stops being trusted.
- **Append to the live-flip ledger** (line 1370, newest first) for anything flipped live.
- **Append the per-item entry to `docs/LEDGER.md`**, never to CLAUDE.md (CI size-budgeted under 60KB).
- **Commit on `lane/gated`, in the worktree, never in the main tree.** Commit messages with special characters go through `git commit -F <tmpfile>` (ASCII-only; a UNIQUE per-agent tmpfile `commitmsg-<session>-<task>.txt`, written in its own tool call, read back with `git diff --cached --stat` before the commit - RM-2118). No em-dashes, no en-dashes, no smart quotes, anywhere - code, comments, docs, commit messages.
- **Do NOT run `/done`.** That ritual is the operator-present sibling's. Leave the branch clean and the report on disk.

---

## 7. Report

End every cycle with a report at `ops/loop/reports/lane_gated_<run_id>.md`:

```
IN-GAME  <mins>  (mode <x>, queue <y>)  |  IDLE <mins>
DRAINED  <n> rows: <ids>          each with value + source + ts + predicate
READY    <n> rows: <ids>          probe command + field path + predicate written
REFUTED  <n> claims killed by the adversarial pass, with the reason
BLOCKED  <n> rows and what they wait on
```

If the answer is "no game this window", say exactly that on line one. An honest empty drain is the correct output of this lane far more often than not, and dressing it up is the one failure mode that would make the whole checklist untrustworthy.
