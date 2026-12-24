---
description: Live-game tutor tick. Reports the active coach action, stale dashboard values and the next objective while a League or TFT game is running. Use during a game, once or on a loop.
---

> **DISPATCH (FLEET-KIT v10 banner; MAIN 2026-10-08 0839 ORDER step 4).** In an interactive main session this skill is never run inline.
> 1. The main session dispatches the WHOLE skill to ONE sub-agent (Agent tool): this file plus the invocation arguments. It relays only that agent's final output - the line(s) this skill names as its chat output, nothing when it names none - with no narration around it.
> 2. No quick-read or trivial-edit exception in the main thread; this supersedes any "may inline" line in this file. Its Bash / PowerShell / Read / Edit / Write / Grep / Glob / NotebookEdit calls meet the kit PreToolUse hook `ops/fleet_kit/fleet_subagent_first.py` (gitignored mode file `ops/loop/control/subagent_first.mode`: log first, then deny).
> 3. The dispatched sub-agent, and a headless run (the kit's `spawn()` sets `FLEET_SUBAGENT_FIRST=off`), execute this skill directly and never re-dispatch the whole of it.

> **RACE GUARDS (FLEET-KIT v12, FLEET-COMMON item 16; MAIN 2026-10-08 2031 ORDER step 5).** Enforced by the kit hook `ops/fleet_kit/fleet_claims.py` (PreToolUse + SubagentStop in the project settings), not by this text.
> 1. Every `git commit` / `git push` runs through the tree's git lock: `python ops/fleet_kit/fleet_gitlock.py run --owner <id> -- git commit -F <tmpfile>` (same shape for `git push ...`). Python code uses `fleet_gitlock.git_lock(dir, owner)`. A bare commit or push is denied.
> 2. A WHOLE suite (pytest naming no test file) runs through the machine-wide gate: `python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- <suite cmd>`. A slice that names its test files needs no gate.
> 3. `<id>` is your own claims owner id, `<session_id>.<agent_id>` (`.main` in a main thread); a deny reason names it. The hook also denies an edit, a redirect or a `git add` of a file another live agent holds - leave that file to its agent.

> **SCRATCH (CLAUDE.md SCRATCH ROOT, MAIN ORDER 2026-11-16 2145).** Put every scratch / temp / probe / tmpfile under `<scratch>` (`python ops/loop/scratch_root.py`) or the session scratchpad; absolute paths only; never `..` out of a worktree; never write at a drive root or through `/mnt/<x>/`; MSYS paths keep their leading slash.

The person reading this is in a game, so a tick is short or silent.

## Tick

1. Probe the state first.

  CONTRACT: Check `https://127.0.0.1:8888/api/state` (skip cert verify; it's mkcert self-signed).

2. If `mode_key` is not one of `sr`, `arena`, `aram`, `tft`, `brawl`, or `liveclient` is empty, no game is running: print nothing and stop.
3. Get the live frame: GET `http://127.0.0.1:8889/latest-frame` over plain HTTP with the header `X-RC-Token` from `core.vision_token.get_vision_token()`. It is the frame the coaches read. If it is missing or stale, take a desktop screenshot instead.
4. Compare the dashboard with `liveclient` (game_time, cs, level, kda, hp, gold, owned_items) and with `coach` (action, immediate, next, fight_rule, watch, target, objective).
5. Report in 3 to 5 lines:
   - the active coach action with its key timing (next drake, baron or respawn);
   - any value the dashboard shows differently from `/api/state`;
   - the next objective from `coach.next` or `coach.objective`.

When nothing is actionable, print `tick OK`. Interrupt a fight only for danger, such as low HP in a fight or a dragon contest with most enemies missing.

## :8889 frame probe - failure table

Resolve the token once per shell, from the repo root (never echo or paste the value):

```bash
TOK=$(python -c 'from core.vision_token import get_vision_token as g; print(g())')
```

| Symptom | Cause | Check | Fix |
|---|---|---|---|
| curl status `000` on every :8889 path, http included | Dead relay: nothing listening on :8889 (a detached child; RC respawns it only at startup when the port is down) | `curl -s -o /dev/null -w "%{http_code}" -H "X-RC-Token: $TOK" http://127.0.0.1:8889/health` prints `000` | `echo restart > restart_trigger.txt`; if the port listens on old code, taskkill the listener PID first (memory `reference_vision_server_restart_does_not_redeploy`) |
| curl status `000` or an empty body, yet `/health` over http answers 200 | Wrong scheme: `https://` against the plain-HTTP relay | `curl -s -o /dev/null -w "%{http_code}" -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-frame/meta` answers where the https form gave `000` | Use `http://`, never `https://` or `-k`, on :8889 (memory `reference_vision_relay_probe_needs_http_and_token`) |
| HTTP `401` with `{"error": "unauthorized"}` | Missing token: no `X-RC-Token` header, or one the listener does not hold | `curl -s -o /dev/null -w "%{http_code}" -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-frame/meta` is 200 with the resolved `$TOK` | Send the header from `core.vision_token.get_vision_token()`, never a pasted value; 401 WITH the resolved token means a rotation the listener missed (memory `reference_vision_token_canonical`) |
| 200 and a frame, but the pixels disagree with `liveclient` | Stale frame: `/latest-frame` serves the LAST frame (load screen, alt-tab) | `curl -s -H "X-RC-Token: $TOK" http://127.0.0.1:8889/latest-frame/meta` and compare its `ts` with now and with `liveclient` game_time | Re-capture once the frame is fresh, else escalate to a desktop screenshot; never tick on an untimed frame (memory `feedback_capture_artifact_staleness`) |
