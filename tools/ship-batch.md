---
description: Ship the next Daemon Slayer batch in one pass. Picks the batch from ROADMAP.md, implements it, proves it green, bumps ENGINE_VERSION, restarts DS and hands off. Use for "ship a DS batch" or "continue ds".
argument-hint: "[batch or target]"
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

Run the pass end to end. Decide, act and record; do not stop to ask (FLEET-COMMON item 1). The exception is an act on the `CLAUDE.md` BOUNDARY list that no grant names: leave it undone, record it, and go on.

## 0. Pick the batch

- Take the target in the arguments, or the highest-priority open DS row in `ROADMAP.md`, then `BACKLOG.md`. Check it with `python tools/perseus_recall.py "<the row>"`: a closed or refuted row is reported, not rebuilt.
- Live DS truth: `ENGINE_VERSION` in `agents/daemon_slayer/__init__.py`, the patch in `data/daemon_slayer/current.txt`, and `curl -s http://127.0.0.1:8860/health`.
- State the batch scope and its assumptions before editing.
- Run the upstream feed watch (RM-668, external reference L): `python tools/ds_feed_watch.py`. It is read-only and has no schedule, so run it every batch and at least every 3 to 4 weeks. It compares the upstream changelog with the tracked date in `data/daemon_slayer/ds_feed_watch.json`, checks each recorded data-block URL and body hash, and walks the live build's chunk graph, because a rebuild publishes new names while the old URLs keep answering 200 (RM-839). Act on its verdict lines:
  - new changelog entries: read them, then `--ack YYYY-MM-DD`;
  - `MOVED:` a recorded block changed or left the live build, so the extractor's numbers may be stale. Scope a re-extract into this batch. When only this upstream moved, the extractor's single-source refresh flag skips the other fetches (`tools/daemon_slayer_extract.py --help`);
  - `UNVERIFIED:` the walk was capped, partial or could not read the root. Re-run it; it does not mean "none moved";
  - `UNREACHABLE:` a recorded URL no longer answers 200. Re-extract; the extractor finds the chunks again.
  After a re-extract, record the hashes with `--record`, then run `python tools/ds_feed_index.py --write`.

## 1. Implement

- Change the schema, engine or registry for this batch only.
- Write files atomically (`tmp.write_text(...)`, then `tmp.replace(target)`), because overlays read mid-write.

## 2. Prove it

- Add tests for the new behavior: properties and values recomputed from the source formula, not pasted constants, and no "item A beats item B" asserts. Magnitudes come from DDragon, then CommunityDragon, then Meraki (`CLAUDE.md` Settled, RM-808).
- Iterate on the failing test files by name.

## 3. Bump ENGINE_VERSION

- Edit `ENGINE_VERSION` in `agents/daemon_slayer/__init__.py`: minor for a feature batch, patch for a correctness fix.
- Update every pinned assertion in one sweep. The pin is the guard: a stale one fails and proves the bump was deliberate. Find them all, since most are spelled `assertEqual(daemon_slayer.ENGINE_VERSION, "<old>")` rather than `== "<old>"`:

  ```
  git grep -l 'ENGINE_VERSION' -- 'tests/*.py' 'agents/daemon_slayer/tests/*.py' | xargs grep -l '<old>'
  ```

- Restart DS (section 5) before you regenerate the build-order tables, and regenerate them even when the numbers look unchanged, because the tables carry the engine stamp. The order and the doc anchors are in `tools/headless-ds.md` section 7.
- Then run the Tier-2 suite once, last, through the gate (the TIER TABLE in `tools/done.md`):
  `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- python -m pytest tests agents/daemon_slayer/tests -q -n 4 --dist loadfile --max-worker-restart=0 --timeout=300`.

## 4. Commit

- `python -m py_compile` every changed `.py`; a syntax error fails silently under `pythonw.exe`.
- Commit with a subject that names the batch and the engine change, for example `feat(daemon-slayer): <batch> (ENGINE x.y.z -> x.(y+1).0)`. The push follows the push tier in `CLAUDE.md`.

## 5. Verify live

- DS `:8860` is a child of RC's DsWatchdog and ignores `restart_trigger.txt`. Restart it with `taskkill /F /PID <pid>`; the watchdog starts it again within about 30 s, and loading takes about 35 s more. With RC down nothing restarts DS, so start the app first.
- Check that `/health` serves the new `engine_version` and that a champion the batch should not move still has the same numbers.
- If RC code changed: `echo restart > restart_trigger.txt`, then read `ops/runtime/health.json` for a new `pid`, `alive=true` and `last_reload_ok=true`.

## 6. Hand off

Update the engine version in `docs/DAEMON_SLAYER.md` and add the `docs/LEDGER.md` entry: batch, engine change, commit, test result, live check and follow-ups. Run `/done` when this was the unit of work.

## Mirror discipline

The tracked `tools/ship-batch.md` is canonical. Its one mirror is the gitignored `.claude/commands/ship-batch.md`, kept byte-identical: re-mirror after any edit. `tools/drift_guard.py` `MIRROR_PAIRS` compares the pair at every /done.
