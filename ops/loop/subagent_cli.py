"""RM-2222 - the one home of the subagent prompt flag and its CLI pin.

`FLAG` is UNDOCUMENTED, so a CLI update can drop it with no error and RC's
standing rules stop reaching the subagents in silence. `PINNED_CLI` is the last
CLI version the RM-684 controls passed on. Three readers share it:

  ops/loop/executor.py                  passes FLAG, then logs a WARNING when
                                        the cycle's run was on another CLI
  tests/test_subagent_prompt_flag.py    goes red when the installed CLI moved
  tools/repin_subagent_cli.py           rewrites the PINNED_CLI line below, and
                                        only after all four controls passed

Never edit PINNED_CLI by hand: run `python tools/repin_subagent_cli.py`. The
tool finds the line by its exact shape and adds a dated record above it, so
keep it a single literal assignment, and keep this file 7-bit ASCII with LF.

The executor warns and does not refuse (RM-2222, 2026-12-18): the CLI updates
itself, so a refusal would stop the loop on every update, and every version
pinned below passed the controls. Reverses if: a canary shows a CLI that accepts
the flag and delivers nothing.

Stdlib only. The loop controller loads its modules by file path and watches
this file (CODE_FILES), so a re-pin reaches a running loop at the next cycle.
"""
from __future__ import annotations

FLAG = "--append-subagent-system-prompt"

# Measured 2026-08-01; re-measured 2026-09-01 on 2.1.251 after Legion's CLI
# upgraded 2.1.220 -> 2.1.251. Canary + negative control BOTH passed: a codeword
# placed only in --append-subagent-system-prompt reached a spawned subagent, and
# the same prompt without the flag did not carry it. Re-measure on any change.
#
# RE-MEASURED 2026-10-01 on 2.1.285 (NOW-5). THREE controls, all passing, which
# is one more than the 2026-09-01 round ran:
#   1. CANARY: a codeword placed only in --append-subagent-system-prompt came
#      back inside a spawned subagent's own hand-back body. Proven to be a REAL
#      spawn by a stream-json run showing a single `Agent` tool_use and the
#      subagent reporting `tool_uses: 0` - so the codeword came from its system
#      prompt, not from a file read or a parent relay.
#   2. NEGATIVE CONTROL: the byte-identical invocation WITHOUT the flag returned
#      NO-CANARY and the codeword appears zero times in the transcript.
#   3. TOP-LEVEL LEAK CONTROL (new this round): flag present, NO spawn, top
#      level asked to read its OWN system prompt -> NO-CANARY. This closes the
#      ambiguity the header warns about, where a canary could be satisfied by
#      the parent reading its own prompt rather than by propagation.
# Still UNDOCUMENTED on 2.1.285: a `subagent` grep of `claude --help` returns
# only `--forward-subagent-text`, and the binary still accepts the flag (exit 0,
# against exit 1 for a genuinely unknown option). Re-measure on any change - do
# NOT bump this constant without re-running all three controls, because a bump
# alone converts a live wire-check into a constant that proves nothing.
#
# RE-MEASURED 2026-10-12 on 2.1.296 (RM-684, session 111). All three controls
# re-run BEFORE the bump, each a real `claude -p` started through the fleet
# kit's spawn() (URL from ops/loop/headless_env, stream-json via log_path),
# sonnet / effort low, one random codeword placed only in the flag value:
#   0. UNKNOWN-OPTION control: `--definitely-not-a-flag` -> exit 1, "unknown
#      option"; the canary run with the real flag -> exit 0.
#   1. CANARY: one top-level `Agent` tool_use, the codeword absent from its
#      input, the subagent's totalToolUseCount 0, and the codeword came back
#      first in the subagent's hand-back -> final result CANARY=<codeword>.
#   2. NEGATIVE CONTROL: byte-identical prompt, no flag, same real spawn shape
#      -> NO-CANARY, codeword count 0 in the stream.
#   3. TOP-LEVEL LEAK CONTROL: flag present, no spawn, top level reads its OWN
#      prompt -> NO-CANARY, codeword count 0.
# Still UNDOCUMENTED on 2.1.296: a `subagent` grep of `claude --help` returns
# only `--forward-subagent-text`. Before the bump this test failed on
# '2.1.296 (Claude Code)' against 2.1.285, so the tripwire still fires.
#
# RE-MEASURED 2026-10-19 on 2.1.304 (F1, session 124). The same RM-684 harness
# (four real `claude -p` runs through the fleet kit's spawn(), sonnet / effort
# low, a FRESH random codeword placed only in the flag value; the stream-json
# init of each of the three model runs (1-3) reports claude_code_version
# 2.1.304, while run 0 exits at argv parsing with an empty stream) re-run
# BEFORE the bump:
#   0. UNKNOWN-OPTION control: `--definitely-not-a-flag` -> exit 1, "unknown
#      option"; the canary run with the real flag -> exit 0.
#   1. CANARY: one top-level `Agent` tool_use, the codeword absent from its
#      input, the subagent's totalToolUseCount 0, and the codeword's FIRST
#      appearance in the stream is the subagent's completion (its
#      task_notification summary, then its hand-back) -> final result
#      CANARY=<codeword>.
#   2. NEGATIVE CONTROL: byte-identical prompt, no flag, same real spawn shape
#      -> NO-CANARY, codeword count 0 in the stream.
#   3. TOP-LEVEL LEAK CONTROL: flag present, no spawn, top level reads its OWN
#      prompt -> NO-CANARY, codeword count 0.
# Still UNDOCUMENTED on 2.1.304: a `subagent` grep of `claude --help` returns
# only `--forward-subagent-text`. Before the bump this test failed on
# '2.1.304 (Claude Code)' against 2.1.296, so the tripwire still fires.
#
# RE-MEASURED 2026-10-20 on 2.1.305 (session 125, after the CLI auto-updated
# 2.1.304 -> 2.1.305 and this test went red in the gated suite, LEDGER 1748).
# The same RM-684 harness (four real `claude -p` runs through the fleet kit's
# spawn(), sonnet / effort low, a FRESH random codeword placed only in the
# flag value; the stream-json init of each of runs 1-3 reports
# claude_code_version 2.1.305, while run 0 exits at argv parsing with an empty
# stream) re-run BEFORE the bump:
#   0. UNKNOWN-OPTION control: `--definitely-not-a-flag` -> exit 1, "unknown
#      option"; the canary run with the real flag -> exit 0.
#   1. CANARY: one top-level `Agent` tool_use, the codeword absent from its
#      input, the subagent's totalToolUseCount 0, and the codeword's FIRST
#      appearance in the stream is the subagent's completion (its
#      task_notification summary, then its hand-back) -> final result
#      CANARY=<codeword>.
#   2. NEGATIVE CONTROL: byte-identical prompt, no flag, same real spawn shape
#      -> NO-CANARY, codeword count 0 in the stream.
#   3. TOP-LEVEL LEAK CONTROL: flag present, no spawn, top level reads its OWN
#      prompt -> NO-CANARY, codeword count 0.
# Still UNDOCUMENTED on 2.1.305: a `subagent` grep of `claude --help` returns
# only `--forward-subagent-text` (the whole --help text is byte-identical to
# 2.1.304's). Before the bump this test failed on '2.1.305 (Claude Code)'
# against 2.1.304, so the tripwire still fires.
#
# RE-MEASURED 2026-10-22 on 2.1.308 (session 126, after the CLI auto-updated
# 2.1.305 -> 2.1.308 and this test went red in the s126 gated suite). The same
# RM-684 harness (four real `claude -p` runs through the fleet kit's spawn(),
# sonnet / effort low, a FRESH random codeword placed only in the flag value;
# the stream-json init of each of runs 1-3 reports claude_code_version
# 2.1.308, while run 0 exits at argv parsing with an empty stream) re-run
# BEFORE the bump:
#   0. UNKNOWN-OPTION control: `--definitely-not-a-flag` -> exit 1, "unknown
#      option"; the canary run with the real flag -> exit 0.
#   1. CANARY: one top-level `Agent` tool_use, the codeword absent from its
#      input, the subagent's totalToolUseCount 0, and the codeword's FIRST
#      appearance in the stream is the subagent's completion (its
#      task_notification summary, then its hand-back) -> final result
#      CANARY=<codeword>.
#   2. NEGATIVE CONTROL: byte-identical prompt, no flag, same real spawn shape
#      -> NO-CANARY, codeword count 0 in the stream.
#   3. TOP-LEVEL LEAK CONTROL: flag present, no spawn, top level reads its OWN
#      prompt -> NO-CANARY, codeword count 0.
# Still UNDOCUMENTED on 2.1.308: a `subagent` grep of `claude --help` returns
# only `--forward-subagent-text` (the whole --help text is byte-identical to
# 2.1.305's). Before the bump this test failed on '2.1.308 (Claude Code)'
# against 2.1.305, so the tripwire still fires.
#
# RE-MEASURED 2026-10-22 on 2.1.309 (slice W2-F, after the CLI auto-updated
# 2.1.308 -> 2.1.309 and this test went red in the gated suite on main
# 915300765). The same RM-684 harness (four real `claude -p` runs through the
# fleet kit's spawn(), sonnet / effort low, a FRESH random codeword placed only
# in the flag value; the stream-json init of each of runs 1-3 reports
# claude_code_version 2.1.309, while run 0 exits at argv parsing with an empty
# stream; one kit usage line per run) re-run BEFORE the bump:
#   0. UNKNOWN-OPTION control: `--definitely-not-a-flag` -> exit 1, "unknown
#      option"; the canary run with the real flag -> exit 0.
#   1. CANARY: one top-level `Agent` tool_use, the codeword absent from its
#      input, the subagent's totalToolUseCount 0, and the codeword's FIRST
#      appearance in the stream is the subagent's completion (its
#      task_notification summary, then its hand-back) -> final result
#      CANARY=<codeword>.
#   2. NEGATIVE CONTROL: byte-identical prompt, no flag, same real spawn shape
#      -> NO-CANARY, codeword count 0 in the stream.
#   3. TOP-LEVEL LEAK CONTROL: flag present, no spawn, top level reads its OWN
#      prompt -> NO-CANARY, codeword count 0.
# Still UNDOCUMENTED on 2.1.309: a `subagent` grep of `claude --help` returns
# only `--forward-subagent-text` (the whole --help text is byte-identical to
# 2.1.305's, as 2.1.308's was). Before the bump this test failed on
# '2.1.309 (Claude Code)' against 2.1.308, so the tripwire still fires.
# RE-MEASURED 2026-10-24 on 2.1.310 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.310), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.309.
# RE-MEASURED 2026-10-26 on 2.1.311 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.311), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.310.
# RE-MEASURED 2026-10-27 on 2.1.312 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.312), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.311.
# RE-MEASURED 2026-10-30 on 2.1.314 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.314), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.312.
# RE-MEASURED 2026-10-31 on 2.1.316 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.316), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.314.
# RE-MEASURED 2026-11-04 on 2.1.318 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.318), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.316.
# RE-MEASURED 2026-11-07 on 2.1.319 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.319), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.318.
# RE-MEASURED 2026-11-10 on 2.1.322 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.322), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.319.
# RE-MEASURED 2026-11-13 on 2.1.323 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.323), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.322.
# RE-MEASURED 2026-11-26 on 2.1.332 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.332), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.323.
# RE-MEASURED 2026-12-01 on 2.1.334 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.334), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.332.
# RE-MEASURED 2026-12-03 on 2.1.335 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.335), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.334.
# RE-MEASURED 2026-12-03 on 2.1.336 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.336), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.335.
# RE-MEASURED 2026-12-05 on 2.1.337 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.337), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.336.
# RE-MEASURED 2026-12-11 on 2.1.346 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.346), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.337.
# RE-MEASURED 2026-12-15 on 2.1.348 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.348), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.346.
# RE-MEASURED 2026-12-17 on 2.1.351 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.351), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.348.
# RE-MEASURED 2026-12-18 on 2.1.352 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.352), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.351.
# RE-MEASURED 2026-12-19 on 2.1.353 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.353), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.352.
# RE-MEASURED 2026-12-21 on 2.1.354 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.354), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.353.
# RE-MEASURED 2026-12-23 on 2.1.357 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.357), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.354.
# RE-MEASURED 2026-12-24 on 2.1.358 by tools/repin_subagent_cli.py (RM-795):
# the four RM-684 controls, each a real headless run through the fleet
# kit's spawn() (sonnet / effort low, a FRESH codeword only in the flag
# value; the stream-json init of runs 1-3 reports claude_code_version
# 2.1.358), all passed BEFORE this pin was written: 0. unknown option
# exit 1; 1. CANARY=<codeword>, first seen in the subagent's
# completion, one Agent spawn, subagent tool uses 0; 2. negative control
# NO-CANARY, codeword count 0; 3. top-level leak control NO-CANARY,
# codeword count 0. Previous pin 2.1.357.
PINNED_CLI = "2.1.358"


def drift_reason(version: str | None) -> str | None:
    """Return why a run on CLI ``version`` is not covered by the pin, else None."""
    if version == PINNED_CLI:
        return None
    seen = (f"ran on CLI {version}, not the pinned {PINNED_CLI}" if version
            else f"reported no CLI version (pinned {PINNED_CLI})")
    return (f"the run {seen}; {FLAG} is undocumented and unproven there, so the "
            "standing rules may not reach its subagents - run "
            "`python tools/repin_subagent_cli.py`")
