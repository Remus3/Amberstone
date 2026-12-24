---
description: Starts the directed upgrade loop - a Python controller asks a read-only Claude director for one directive per cycle, runs it, and has an auditor score the diff. Use only when the operator asks for the directed or looping upgrade run by name; for a single run use headless-upgrade. Also the command each executor cycle runs.
argument-hint: "[start | (none, inside a cycle)]"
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

This command is used in two places, so decide which one you are in:

- **Inside a cycle.** The prompt also told you to read `ops/loop/control/directive.md`. Go to PART B.
- **Starting the loop.** The operator asked for it by name. Go to PART A.

Continuity lives on disk (git history, `docs/LEDGER.md`, the directive), because each cycle starts with an empty context. Decide, act and record; do not stop to ask (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on.

## PART A - start the loop

1. **Know what starting does.** `ops/loop/launch_loop.ps1` removes `ops/loop/control/STOP`, the operator's halt file, and ends any earlier controller of this repo. That is why a start needs the operator's request in this session, not a guess that it would help.
2. **Check the channel** in `ops/loop/config.json`:
   - `sdk` - each cycle is a headless run through the fleet kit. This window is left alone.
   - `ahk` - an AutoHotkey bridge types `/clear` and the directive into one Claude window. It needs `C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe` and exactly one window with the configured title; the script refuses otherwise.
3. **Dry run first** if the loop has not run for a while. It costs nothing: `powershell -NoProfile -ExecutionPolicy Bypass -File ops\loop\launch_loop.ps1 -Mode dry`.
4. **Launch:** the same line with `-Mode live`.
5. **Confirm** a fresh `loop start dry_run=False` line at the end of `ops/loop/control/controller.log`. Report the channel, `max_cycles`, and how to stop it (create `ops/loop/control/STOP`). On the `ahk` channel end the turn there, because the next text typed into the window is the first directive.

## PART B - one cycle

1. Read `ops/loop/control/directive.md`. It names the work and the acceptance.
2. Run it by the rules in `tools/headless-upgrade.md`: pre-flight, slices, the verifier gate, tests by the TIER TABLE in `tools/done.md`, the UI audit, docs. The directive wins where the two differ. For a live frame the recipe is `curl -s -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-frame`, with `$TOK` from `core.vision_token.get_vision_token()`.
3. Commit locally. A cycle does not run `/done`, although `tools/headless-upgrade.md` ends with it, because `/done` pushes. Push, or run `/done`, only if the directive says so.
4. Finish with the FINAL STEP the prompt gives you. The two channels need opposite ones, so take it from there: on `ahk` it is `python ops/loop/done_sentinel.py --tests <N> --regressions <0|1>`, and on `sdk` the structured result replaces it.

## PART C - when a cycle meets a real blocker

Settle what you can yourself and log the choice. For a decision that should change the next directive:

1. Write the findings, the context and the exact question to `ops/loop/control/gemini_ask.txt` (temp file, then `os.replace`; ASCII). The name is historical, and the controller still reads it.
2. Finish the slice in hand, so the tree is never left half merged, and end the cycle with its FINAL STEP.
3. The controller puts the text into the next director call under `EXECUTOR ESCALATION`, once. The director is read-only: it decides, and the next cycle does the writing.

If you can neither go on nor end the cycle cleanly, take the safest option that can be undone, log it, and file the rest as a `BACKLOG.md` row.

## PART D - how it stops, and tuning

The controller stops when: `ops/loop/control/STOP` exists; the director returns no work; a cycle passes `cycle_deadline_sec`; two cycles in a row end on the same commit; or `max_cycles` is reached. After a cycle the auditor scores the diff, and a regression makes the next directive fix-first. The loop has no spending limit of its own, but the fleet kit's limits still apply. Every headless run it starts (the director, the auditor, and each cycle on `sdk`) counts against this tree's run cap per 24 hours, and the kit refuses to start one over the cap. Its cost counts toward the day's dollar ceiling, which the kit checks when a lane starts.

Tuning is in `ops/loop/config.json`: `max_cycles`, `cycle_deadline_sec`, `channel`, `executor_model`, `clear_each_cycle`, `directive_suffix`. What each key means is in `docs/LOOP_CONFIG_NOTES.md`; notes never go into the JSON (`tests/test_loop_config_notes_relocated.py`).
