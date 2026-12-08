# Operator autonomy grant (2026-12-05, RC session 181)

Status: standing until the operator halts or narrows it in chat.

## The operator's words (chat, verbatim; the sibling name is redacted)

"continue and autonomously like the repo <sibling>"

Second order (chat, 2026-12-05 s181, verbatim): "it is fine to do auto work while the game is running"

Meaning of the second order: autonomous work, including suites and browser test slices,
continues during a live game. The only limit is the machine's own memory admission
(suite gate, RAM). There is no self-imposed pause for a game.

## Meaning

- Continue headless, in the background and quiet, until the operator halts.
- Self-adjudicate every blocked decision (FLEET-COMMON item 1): a distinct adjudicator
  agent decides, the call is taken now and recorded (decision, alternatives, why).
- The work queue is `ops/loop/control/backlog.md` (local, gitignored: the whole
  `ops/loop/control/` directory is ignored). The session feeds it; the hand-off
  `Mode:` line in `RC-NEXT-SESSION.txt` points at this record and at the queue.
- When the queue is empty: research, features, audits, hardening and self-test.
- BLOCKED means only a password, an OAuth grant, a physical act or a reboot. A missing
  tool is never a block: install or build it locally.
- There is no Stop-hook auto-continuation and no loop. Continuity is the hand-off file.

## RC limits that still bind (this grant lifts none of them)

- The CLAUDE.md halt boundary: no byte leaves the tree except the pre-authorised channel
  reply; the push half gates on diff content, not destination.
- The push tier in CLAUDE.md (/done plus at most one mid-session push per hour).
- Frozen files (CLAUDE.md "Frozen files").
- The smart-quote retro-sweep gate (operator-gated).
- The RM-501 repair gate.
- Licence rulings (the third-party licence gate).
- No reboot. Never Stop-Process (use taskkill /F /PID).

## Reverses if

The operator halts or narrows this grant in chat.
