# Operator grants: frozen files, session 203 (2026-12-20, chat)

Two grants, given in chat on the same day. They lapse at session 203's /done.

## The operator's words (verbatim)

1. Asked "may I edit the frozen file `ops/rc_supervisor.py`, this once" for
   RM-2246, RM-2248 and RM-2249 (d) and (e), the operator answered:
   "yes edit frozen".
2. Later the same day:
   "autonomous full machine all tools - frozen allowed - self-adjudication -"

## Grant 1: scope

One file, `ops/rc_supervisor.py`, for the named rows only.

## Grant 2: the session's reading (an interpretation, not the operator's words)

- For the rest of session 203 only, a frozen file may be edited where a queued
  row truly needs it. The edit is the smallest one that closes the row.
- Each edit is tested (failing test first) and independently verified before it
  is called done. Its commit cites this file.
- "Self-adjudication" means a blocked decision goes to a distinct adjudicator
  agent and its call is recorded (FLEET-COMMON item 1). The producer never rules
  on its own work.
- "Full machine all tools" repeats the 2026-12-19 grant
  (`docs/rulings/2026-12-19-full-machine-usage-grant.md`) and is read with the
  same limits, except its "Frozen files: NOT GRANTED" line, which this grant
  replaces for this session.

## What it does not lift

The halt boundary, MAIN's rulings, the licence gates, credentials, spending,
history rewrites (a MAIN ORDER only), and the lanes being off.

## Rows that use it

- RM-2246, RM-2248, RM-2249 (d) and (e): `ops/rc_supervisor.py`, under grant 1.
- RM-827: the key-file read in `main.py` and in `_try_read_api_key` in
  `app/_game_lifecycle.py`, nothing else in either file, under grant 2.

A later row in this session that edits a frozen file cites this file in its
commit message.

## Alternatives considered

- Read grant 2 as standing, like the 2026-12-05 autonomy grant. Rejected: it
  names no duration, and a frozen grant is scoped (the s135 lesson).
- Read it as covering only grant 1's file. Rejected: "frozen allowed" names no
  file and came after grant 1 had already been answered.

## Reverses if

The operator halts, narrows or extends either grant in chat; MAIN rules
otherwise in a note that matches its outbox copy by SHA-256; or session 203's
/done runs, after which a frozen edit needs a new approval.
