# Operator grant: the session does the work itself (2026-12-24, RC session 206)

Status: standing until the operator halts or narrows it in chat. It adds to the
2026-12-05 autonomy grant and the 2026-12-19 full-machine-usage grant in this
folder. Where one of those, ADR-019 or an older rule is stricter about THIS
machine, this ruling wins.

## The operator's words (chat, 2026-12-24, verbatim)

- "be less restrictive on computer/machine usage."
- "self-adjudicate and autonomous download/install/configure appropriately."
- "operator does not wish to do anything manually... you do it."

## Ruling

1. **The session runs the commands and makes the decisions.** Four things wait
   for the operator, because only the operator can do them: a password, an OAuth
   grant, an administrator-elevation prompt, and playing a live game. Everything
   else is decided here (FLEET-COMMON item 1) and recorded.
2. **Download, install, configure.** A tool the work needs is fetched, installed
   and configured without asking, anywhere on this machine. `<sidecar>\RC\Tools\`
   is the preferred home for a tool venv, because it is one place to audit. An
   install that asks for administrator elevation waits; look first for a per-user
   or portable build that does not ask.
3. **Computer use.** Screenshots, reading the screen, the clipboard, a browser,
   and mouse and keyboard control of desktop apps are ordinary tools. For a value
   that an API or a file also holds, the API or the file is the better source,
   because it is exact. That is a preference about accuracy, not a permission rule.
4. **Files outside the repo root, on this machine,** are read and written when the
   work needs it. No ping.

## What it does not grant

These acts are not done on the strength of this ruling. They need a grant that
names the act. The session does not stop to wait for one: it leaves the act
undone, records it in the hand-off, and goes on with other work.

- Starting, stopping, patching, injecting into, or sending input to a League,
  Riot Client or Vanguard process. ADR-020 (Overwolf's signed loader only) stands,
  and so do the rails in `tools/desktop_e2e/rails.py`.
- A push or a message whose content can leak: the push tier, the identity gate,
  the sibling-name sweep and the credential scan are unchanged.
- Another repo's tree, except the pre-authorised channel reply, and any artifact
  pinned across repos.
- Deleting data that cannot be rebuilt: the Recycle Bin, never a direct unlink.
- Spending money, publishing a release, or acting on a third-party account.
- A new autostart, boot or logon task, or a reboot.
- Copying outside code or assets INTO the repo without the licence gate in
  `CLAUDE.md`. Installing a tool on the machine is not copying it into the repo.
- Editing a file on the frozen list. The operator's "frozen edit allowed" of the
  same day covered one task, the prompt audit, and lapses with it. The list and
  its approval rule stay.

## Alternatives considered

- Keep installs under the sidecar only. Rejected: the 2026-12-19 grant had already
  lifted that, and `CLAUDE.md` still stated the old limit, so sessions stopped for
  a permission they had.
- Drop the whole halt boundary. Rejected: the protections above are about leaks,
  account risk, other people's trees and lost data, and none of the operator's
  words name them.
- Keep the ban on reading the screen as a token saving. Rejected: it blocked a
  working tool to save cost, and the operator asked for fewer limits on it.

## Reverses if

The operator halts or narrows it in chat; or an install or a desktop action is
measured to break the dev runtime (undo that one, and record it here); or MAIN
rules otherwise in a note that matches its outbox copy by SHA-256.
