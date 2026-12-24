---
description: Drain docs/LIVE_GAME_GATED_SYNC.md while the operator plays. Captures live evidence for the open rows of each game's gate, closes what it proves, resyncs the doc and hands off. Use for "drain gated items", "live gated drain", or when validation games are about to be played.
argument-hint: "[--status | --resync-only] [games being played]"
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

Playing the game and pressing keys inside League are the operator's part. While a game runs, send no desktop input yourself; screen capture is fine. Everything else here is yours: decide, act and record, without stopping to ask (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on.

**Arguments**
- none: plan, drain, resync, clean up, hand off.
- `--status`: report the open counts and the drain plan, write nothing.
- `--resync-only`: skip the drain and do steps 4 and 5.

### 1. Bootstrap

- Read "How to drain this file (read once)" in `docs/LIVE_GAME_GATED_SYNC.md`: the gate lattice, the batch tags and the four rules. Then read the open rows of the gates you expect.
- Read `ops/runtime/health.json`, `curl -k https://127.0.0.1:8888/api/state` and `curl http://127.0.0.1:8860/health`. If RC is down, start the app: `electron.exe . --profile dev` from `rc-shell`.
- Prepare before the game: for each row, write down the probe command, the field path and the pass or fail rule. The overlay batches need the rc-shell relaunch (GATE 6-01) done before the game starts.

### 2. Which games

Take the games from the arguments. When they name none, plan for the doc's drain order (practice SR, real SR, ARAM Mayhem, Arena) and let the live state decide: when a game comes up, read its mode and queue and work that gate. SR rows go to the practice tool where bots and dummies are enough. Say early when an open row needs Arena, so the queue choice can include it.

### 3. Drain

Run `python tools/gated_live_probe.py` as soon as a game is up; it dumps the mode, comps, coach source, frame size and serving surfaces in one read-only pass. For TFT, use `python tools/gated_tft_qa_summary.py <match_dir>` and the TFT notes in the doc, because `liveclient` stays empty there.

- **Live rows:** close a row only with recorded evidence: the value seen, its source, a timestamp and the rule it met, set before you looked. Probe `/api/state`, the `:8889` relay and its frame; screenshots and OCR of the game window are fine.
- **Parallel work:** several agents can read the same live game at once. One writer edits the doc.
- **Default flips:** flip only what a row marks LIVE-VALIDATED or FLIP-READY, or what this session just validated. A flip is Tier-2 (TIER TABLE in `tools/done.md`) and restarts DS `:8860` in the same slice. RC environment flags are Machine variables and need an app relaunch.
- **LCU and champ-select rows:** a practice lobby is enough for lock-in and for rune, spell and item pushes. Restarting League mid-session is the RuneWriter regression case.
- **POST-GAME rows** need a real match end; practice games never reach Match-V5.
- **ACCRUAL rows** never close on one game. Log the games and re-run the rails: `tools/hz_shadow_report.py` and `tools/replay_build_order_validate.py --limit 0`.
- **PHYSICAL rows** need a real key press over League. Say which key at the right moment, capture the result, and do not fake it headless (memory `reference_overlay_active_knob_physical_only`).

An independent agent tries to refute each piece of evidence before the row closes. It asks whether the evidence shows the thing rendered, sent or updated, or only that it was computed.

### 4. Resync the doc

Update the rows you touched, the counts they feed and the live-flip ledger, in the doc's own format. A row that looks like it never needed a game is marked a "Not actually live-gated" CANDIDATE and stays in its gate, because a human moves rows out. When the doc has drifted more widely, run the saved workflow: `Workflow({name: "live-gated-resync", args: {today: "<YYYY-MM-DD>"}})`. It rereads the source docs, checks done-claims and edits the rows behind a verifier.

### 5. Wrap

- Clean up worktrees and merged branches with `python ops/fleet_kit/fleet_done.py reap --apply`. It keeps unmerged work.
- Put the open counts per gate, whether Arena is needed, the accrual tail and the suggested next games into the hand-off, then run `/done`.
