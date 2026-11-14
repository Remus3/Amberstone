# Adjudicator swap - Gemini to local Claude (finished; the swap seam is gone)

The autonomous headless loop has an external "brain" that does two jobs each
cycle: DIRECTOR (reads repo state, writes the next directive) and AUDITOR
(reads the cycle's diff, returns `VERDICT: CLEAN` or `VERDICT: REGRESS`).

History in one paragraph. The brain was hard-wired to the Gemini CLI. On
2026-07-21 it became a pluggable ADJUDICATOR with two backends and an automatic
failover (LEDGER 993), so losing Gemini credits was a config event rather than a
rebuild. On 2026-08-01 the operator ruled the loop one-vendor and
self-adjudicating, and the second backend and ALL of its machinery were deleted.
This page used to describe the failover as live; it is not. What is below is
the current state, plus what was removed so nobody rebuilds it from a stale
doc.

The brain never writes files. It DECIDES and DIRECTS; the Claude executor cycle
does every write. The read-only guarantee is the CLI's own
`--permission-mode plan` (paired with `-p/--print`), not a different vendor.

## What exists today

`ops/loop/adjudicator.py` holds one backend, `ClaudeAdjudicator`, reached through
`resolve(cfg)`. The fleet kit's `spawn()` starts the child (the only path that
starts `claude`), with the prompt body on stdin. A refused route or an empty
answer returns `None`, which the controller treats as "no adjudication this
time" and never as a usable answer.

An `adjudicator` key naming anything other than `claude` is IGNORED with a log
line (`the loop is claude-only since 2026-08-01; using claude`), never honoured.
`Adjudicator` is only a thin wrapper that carries the spend accounting across
the controller's per-call rebuilds.

## What was removed (do not rebuild)

- the backend registry and the Gemini backend;
- the exhaustion-signature matcher (`quota`, `exhausted`, `429`,
  `RESOURCE_EXHAUSTED` and the rest) and the automatic failover with its
  `ADJUDICATOR FAILOVER` log line and the `adjudicator_active.txt` state file
  (`err_summary()` still filters stderr on a few of those words, but only to
  build a log line, and `launch_loop.ps1` still deletes a leftover marker of
  that name; neither swaps anything);
- the `ceiling_usd` spend ceiling and `claude_adjudicator.count_against_ceiling`;
- the `adjudicator_fallback` and `adjudicator_failover` keys;
- the `gemini_usd` budget key.

The reasons not to bring a second vendor back are
`docs/CONCURRENT_HEADLESS_CONTRACT.md` section 9. There is no one-key rollback
any more: restoring a second vendor means restoring the code.

## Why Claude adjudicator spend is not capped

The operator has declared Claude spend uncapped (a subscription, not billed
dollars). `ceiling_usd` was a runaway backstop on the METERED vendor; once that
vendor went, leaving it in would have inverted it into a cap on exactly the
spend policy says must never be capped. `max_cycles` and `cycle_deadline_sec`
are the loop's real limiters.

## Config keys

Per-key history lives in `docs/LOOP_CONFIG_NOTES.md`.

| key | default | meaning |
|---|---|---|
| `adjudicator` | `claude` | the only backend; any other value is ignored with a log line |
| `claude_adjudicator.cmd` | removed (RM-511) | not read since FLEET-KIT-v1; the kit resolves the CLI binary |
| `claude_adjudicator.model` | `claude-sonnet-5-5` | pricing fallback only; the kit picks the model (sonnet, writes_code=False) and its usage line's model wins |
| `claude_adjudicator.timeout_sec` | `300` | per-call timeout in seconds; a value outside 1..86400 or a non-number falls back to 300 with a log line |

## Bridge liveness

The AutoHotkey bridge rewrites `ops/loop/control/ahk_heartbeat.txt` with a bare
unix-epoch-seconds integer roughly once per second, temp-then-move so a
mid-write read yields the previous value and never a truncated one. The
heartbeat continues mid-directive, chunked into sub-second slices, so a long
directive does not read as a dead bridge.

The controller treats a heartbeat older than 60 seconds as stale and logs
`AHK BRIDGE STALE (<n>s)` (or `AHK BRIDGE STALE (missing)` when the file is
absent or unreadable) immediately, instead of burning the full
`cycle_deadline_sec` of 5400 seconds - 90 minutes of dead air per hang. It is
advisory: the deadline logic still decides when to stop. `launch_loop.ps1`
pre-cleans the heartbeat so a stale one from a prior run cannot read as a live
bridge.

## Verify a run

1. `ops/loop/control/controller.log` shows a per-cycle
   `adjudicator=claude est=$<n>` line (an estimate, uncapped).
2. The next `ops/loop/control/directive.md` is well-formed and ends with the
   FINAL STEP line for its channel: on the `ahk` channel the `done_sentinel.py`
   command, on the shipped `sdk` channel an instruction NOT to run it and to
   return the structured JSON result instead (`final_step_instruction()` in
   `ops/loop/executor.py`). A malformed directive is the first symptom of a
   brain whose prompt contract is not being honored.
3. `ops/loop/control/budget.json` carries `adjudicator`, `adjudicator_usd` and
   `claude_usd_info`, plus `executor_usd` on the sdk channel.

## What did NOT change

Director and auditor prompt contracts, and the output-token contracts (a
directive or the literal `NO_WORK`; a `VERDICT:` first line), and the rule that
an empty output is never a usable answer.
