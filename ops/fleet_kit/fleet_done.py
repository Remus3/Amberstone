# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 the operator - the kit's owner and sole copyright holder. See NOTICE.
"""Fleet kit v9 - the /done marker (FLEET-COMMON item 15; UI/UX standard section 2).

Vendored byte-for-byte at ops/fleet_kit/ and pinned by MANIFEST.json. Do NOT
edit a vendored copy: report the defect to MAIN.

Why: the operator wants a sure-fire "/done complete, safe to clear" that is
verified, persistent, and cleared only by the operator's next act - never by a
timer and never by parsing chat. The marker is the signal of record; the chat
line `Done ritual complete, safe to clear` stays as the human receipt.

    python fleet_done.py mark --session N --status done|failed [--reason TEXT] [--bg N]
        The LAST act of every tree's /done, after the commit and the hand-off
        are READ BACK, immediately before the chat line. A failed step still
        calls it with --status failed --reason "<the step that stopped it>".
        It reads HEAD and hashes the hand-off ITSELF (never takes them as
        arguments) and reads CLAUDE_CODE_SESSION_ID and CONSOLE_PANE from env.
        Writes <main checkout>/ops/loop/control/session_done.json atomically.
    python fleet_done.py validate [--session-id ID | --pane P]
        Prints DONE / FAIL / none with the reason; exit 0 only on DONE.
    python fleet_done.py stop-hook
        The kit Stop hook. Reads the Stop input on stdin; when the marker
        validates for this session it emits ONE terminalSequence: OSC 2 tab
        title `<CODE> DONE S<n> - safe to clear` plus one OSC 9 notification,
        once per marker (dedupe on `at`), only when background_tasks and
        session_crons are both empty; otherwise the title
        `<CODE> S<n> done, waiting <N> bg` and no notification. Silent (no
        bytes) otherwise. Never blocks, never exits 2, never writes
        additionalContext or systemMessage.

Validation (every client; all must hold, else show nothing):
  1. status done and safe_to_clear true (status failed -> FAIL, same rules 2-3);
  2. binding: session_id equals the client's session id (CLI), or pane equals
     the pane id (Console);
  3. repo HEAD equals `commit` and the sha256 of the hand-off on disk equals
     `handoff_sha256` (any later commit or hand-off edit = work after /done).

v16 (KIT-16):
    mark WARNS (never fails) when the hand-off is over HANDOFF_WARN_BYTES
        (30 KB): a second stdout line `warn: hand-off <N> KB > 30 KB; run
        fleet_done.py archive`. The marker's keys, the exit code and
        validation are unchanged.
    v18 (Fleet Insights 2026-10-16 item 5): the warning became a FAIL MODE.
        `mark --status done` on a hand-off over 30 KB writes the marker as
        status failed with the reason `hand-off <N> KB > 30 KB; archive closed
        blocks (fleet_done.py archive --apply)` - it can never validate - and
        exits 1; the second stdout line reads `fail: ...` with the same text.
        A `--status failed` mark is unchanged (exit 0, the size line printed).
    v30 (CARRY-7): at HANDOFF_SOON_BYTES (90 percent of the cap, 27648) and up
        to the cap, mark prints a second line `warn: ...` naming the largest
        closed block archive would move. Status, marker and exit are unchanged.
    python fleet_done.py archive [--apply] [--keep N] [--root R]
        Moves CLOSED blocks out of the hand-off into
        docs/handoff-archive/<CODE>-<YYYY-MM-DD>.txt (appended when it
        exists). DRY-RUN by default: prints what it would move and changes
        nothing; --apply writes. A CLOSED BLOCK (conservative on purpose):
          - a FRAMED HEADING: a rule line (20 or more "=" and nothing else),
            then one heading line that is either followed by a second rule
            or is a starred banner `*** ... ***`; the block runs from the
            first rule to the line before the next framed heading's first
            rule (or the end of the file);
          - its heading, stripped of '*' and spaces and upper-cased, STARTS
            WITH "CLOSED" or contains " - CLOSED" (e.g. `CLOSED THIS SESSION`,
            `*** SESSION 4 (...) - CLOSED, WITH WHAT WAS READ BACK ***`);
          - its body has no line that says work is still open: NOT CLOSED,
            STILL OPEN, OPEN ITEM(S), CARRIED, CARRY FORWARD, TODO, NEXT
            ACTION, WAITING, BLOCKED, PENDING (whole words, any case). Such a
            block is listed as kept with the word that kept it;
          - the newest --keep closed blocks (default 1, the first ones in the
            file) stay, so the last session's read-back record is never moved.
        Each moved block leaves one line in its place:
        `(closed block "<heading>" archived to docs/handoff-archive/<file>)`.
        The archive is written and READ BACK before the hand-off is rewritten
        (atomic replace); nothing is deleted. A hand-off with no framed
        headings has nothing to archive.

v31 (FI-A15 / KIT-HANDOFF-ARCHIVE; ruling 2026-11-14-s76-model-effort D4):
    archive also moves every STATE OBSERVED block older than the newest. A
        STATE OBSERVED BLOCK is a line starting at column 0 with "STATE
        OBSERVED" plus the indented, non-blank lines straight after it; the
        first one in the file is the newest and always stays (--keep does
        not touch it). One inside a closed block that moves goes with it.
        Its place keeps one line `(state block "<heading>" archived to
        docs/handoff-archive/<file>)`.
    python fleet_done.py archive --auto [--root R]
        The /done step: applies the archive only when the hand-off is at
        HANDOFF_SOON_BYTES (27648) or more, else prints `archive skipped`
        and changes nothing. Run it before the /done commit.
    archive output: when the hand-off is still at 27648 B or more after the
        step, up to five `  section: "<name>" <N> B` lines name the largest
        sections (a section starts at a column-0 line after a blank line or
        at a framed heading), so the next relocation is chosen by size.

v38 (KIT-HANDOFF-ARCHIVE remainder; AL at the cap, W50):
    archive --auto also TRIMS: when the hand-off is still at
        HANDOFF_SOON_BYTES (27648, under 28 KB) or more after the closed and
        STATE OBSERVED moves, it moves DATED RECORDS, oldest session first,
        one at a time until the hand-off is under 27648 B or none is left.
        A DATED RECORD is a column-0 line starting `NOTE`, `Do NOT redo`,
        `Status`, `In flight` or `Read back` whose first 48 characters name
        `session <n>` (e.g. `NOTE (session 68, 2026-12-11): ...`,
        `Status (session 74 /done): ...`), plus the indented non-blank lines
        after it. NEVER moved (carried-forward items are never dropped):
        a record of the newest session named by any record; a record whose
        text has an open word (the closed-block list above); a record inside
        a CARRIED SPAN - from a column-0 line whose head (to its first colon)
        has an open word, e.g. `Carried forward (not acted on yet):`, to the
        next blank line, or a framed block whose heading has one; and every
        line that is not a record (bullets, Next action, operator records).
        Its place keeps one line `(record "<head>" archived to
        docs/handoff-archive/<file>)`. archive(target=N) runs the same trim
        to N bytes; a plain `archive --apply` does not trim.

v22 (KIT-V22-REAP):
    python fleet_done.py reap [--apply] [--root R]
        Lists every LINKED worktree of the tree and, with --apply, removes
        the ones where nothing can be lost: under a fleet worktree root
        (<tree>/.claude/worktrees, <parent>/<code>-worktrees, a sidecar
        <CODE>/Worktree), not a lane worktree (a name with a `lane` word -
        fleet_lanes lane-<i> or a tree's own lane launcher - or named in a
        lane lock: always kept), no live fleet_claims owner holding a file
        in it, not the current directory, its lock's owner pid (`claude
        agent ... (pid N)`) dead or no lock, `git status --porcelain
        --untracked-files=all` empty, and every commit on the main
        checkout's branch by patch content (`git cherry <base> <tip>` has no
        '+' line). With --apply a rename probe must succeed (no process
        holds the directory), then `git worktree unlock` (dead owner only),
        `git worktree remove` (never --force) and `git branch -d` of the
        branch checked out there (never -D: a patch-only landing keeps its
        branch). Everything else is LISTED with its reason, never removed.
        Dry-run by default. /done runs it with --apply before its commit.

Pure stdlib. No machine path, account id or repo name appears in this file.
"""

import argparse
import contextlib
import datetime as _dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

DONE_VERSION = 2
SCHEMA = 1
STATUSES = ("done", "failed")
MARKER_REL = Path("ops/loop/control/session_done.json")
SEEN_REL = Path("ops/loop/control/session_done.seen")
HANDOFF_SUFFIX = "-NEXT-SESSION.txt"
CHAT_LINE = "Done ritual complete, safe to clear"
REASON_MAX = 200
HANDOFF_WARN_BYTES = 30 * 1024
HANDOFF_SOON_BYTES = HANDOFF_WARN_BYTES * 9 // 10  # v30 CARRY-7
ARCHIVE_REL = Path("docs/handoff-archive")
_RULE = re.compile(r"^={20,}\s*$")
_STATE = re.compile(r"^STATE OBSERVED\b")  # v31 FI-A15
# v38 KIT-HANDOFF-ARCHIVE: a dated record line (the trim tier of archive --auto)
_RECORD = re.compile(r"^(?:NOTE|Do NOT redo|Status|In flight|Read back)\b")
_RECORD_SESSION = re.compile(r"\bsession\s+(\d+)\b", re.IGNORECASE)
RECORD_HEAD_CHARS = 48
_OPEN_WORDS = re.compile(r"\b(NOT CLOSED|STILL OPEN|OPEN ITEMS?|CARRIED|CARRY FORWARD|TODO|"
                         r"NEXT ACTION|WAITING|BLOCKED|PENDING)\b", re.IGNORECASE)
# v11: three git calls at most per stop-hook run, so 3 x 10 s stays under the
# 45 s Stop hook timeout (v9-v10 used 15 s each = exactly 45 s).
GIT_TIMEOUT = 10
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


# ---------------------------------------------------------------- repo facts

def find_git(environ=None, cwd=None):
    """Absolute path of git from PATH, never a bare name and never from the
    working directory (v11, CS 1623 item 6; the same rule as fleet_lanes).
    Empty, relative and cwd-equal PATH entries are skipped; None if absent."""
    env = os.environ if environ is None else environ
    try:
        here = os.path.normcase(Path(cwd or Path.cwd()).resolve())
    except OSError:
        here = None
    exts = [""]
    if sys.platform == "win32":
        exts = [e for e in env.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
    for entry in env.get("PATH", "").split(os.pathsep):
        d = entry.strip().strip('"')
        if not d or not Path(d).is_absolute():
            continue
        try:
            if os.path.normcase(Path(d).resolve()) == here:
                continue
        except OSError:
            continue
        for ext in exts:
            f = Path(d) / ("git" + ext)
            if f.is_file() and (sys.platform == "win32" or os.access(f, os.X_OK)):
                return str(f)
    return None


def _git(root, *args):
    exe = find_git()
    if not exe:
        return None
    try:
        # v26 RM-831: decode as UTF-8 with replacement, like _gitr - a cp1252
        # locale raised an uncaught UnicodeDecodeError on bytes 0x81 / 0x8D ...
        r = subprocess.run([exe, "-C", str(root), *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=GIT_TIMEOUT, creationflags=_NO_WINDOW, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def main_checkout(path):
    """The MAIN working tree for path, even from a linked (lane) worktree."""
    common = _git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common:
        p = Path(common)
        if p.name == ".git":
            return p.parent
    top = _git(path, "rev-parse", "--show-toplevel")
    return Path(top) if top else Path(path).resolve()


def head(root):
    out = _git(root, "rev-parse", "HEAD")
    return out if out and _HEX40.match(out) else None


def find_handoff(root):
    """The one `<CODE>-NEXT-SESSION.txt` at the tree root, else None."""
    try:
        names = sorted(p.name for p in Path(root).iterdir()
                       if p.is_file() and p.name.endswith(HANDOFF_SUFFIX))
    except OSError:
        return None
    return names[0] if len(names) == 1 else None


def tree_code(handoff):
    return handoff[:-len(HANDOFF_SUFFIX)] if handoff else None


def sha256_file(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _utc(epoch):
    return _dt.datetime.fromtimestamp(epoch, _dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _one_line(text):
    if text is None:
        return None
    line = " ".join(str(text).split())
    line = line.encode("ascii", "replace").decode("ascii")
    return line[:REASON_MAX] or None


def _atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="ascii", newline="\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- mark

def mark(root, session, status, reason=None, bg=0, env=None, clock=None):
    """Write the marker. A done mark whose HEAD or hand-off cannot be read is
    written as failed (it could never validate), with the reason."""
    import time
    env = os.environ if env is None else env
    now = (clock or time.time)()
    if status not in STATUSES:
        raise ValueError(f"status {status!r} not in {STATUSES}")
    session = int(session)
    bg = max(0, int(bg or 0))
    root = Path(root)
    handoff = find_handoff(root)
    commit = head(root)
    digest = sha256_file(root / handoff) if handoff else None
    reason = _one_line(reason)
    too_big = size_reason(handoff_bytes(root / handoff)) if handoff else None
    if status == "done" and not handoff:
        status, reason = "failed", "hand-off file not found at the tree root"
    elif status == "done" and not commit:
        status, reason = "failed", "HEAD could not be read"
    elif status == "done" and too_big:
        status, reason = "failed", too_big
    if status == "failed" and not reason:
        reason = "unspecified step failed"
    if status == "done":
        reason = None
    doc = {"schema": SCHEMA, "tree": tree_code(handoff),
           "session": session,
           "session_id": env.get("CLAUDE_CODE_SESSION_ID") or None,
           "pane": env.get("CONSOLE_PANE") or None,
           "status": status,
           "safe_to_clear": status == "done" and bg == 0,
           "reason": reason, "commit": commit, "handoff": handoff,
           "handoff_sha256": digest, "background_tasks": bg,
           "at": _utc(now), "next_session": session + 1}
    _atomic_write(root / MARKER_REL, json.dumps(doc, indent=1) + "\n")
    return doc


def handoff_bytes(path):
    try:
        return Path(path).stat().st_size
    except OSError:
        return None


def size_reason(size, limit=HANDOFF_WARN_BYTES):
    """Why an oversized hand-off fails mark (v18), else None."""
    if size is None or size <= limit:
        return None
    return (f"hand-off {(size + 1023) // 1024} KB > {limit // 1024} KB; archive closed blocks "
            "(fleet_done.py archive --apply)")


def size_warning(size, limit=HANDOFF_WARN_BYTES):
    """The one-line stdout line for an oversized hand-off, else None (v16;
    v18: `fail:` - mark fails on it)."""
    why = size_reason(size, limit)
    return "fail: " + why if why else None


def soon_warning(path, limit=HANDOFF_WARN_BYTES, soon=HANDOFF_SOON_BYTES):
    """v30 CARRY-7: the one-line warning for a hand-off from `soon` up to
    `limit` bytes, else None. Never raises."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None
    if not soon <= len(raw) <= limit:
        return None
    text = raw.decode("ascii", "replace")
    lines = text.split("\n")
    sized = [(len("\n".join(lines[s:e])), h) for s, e, h in plan_archive(text)[0]]
    head = f"warn: hand-off {len(raw)} B is over 90 percent of the {limit // 1024} KB cap; "
    if not sized:
        return head + "archive would move no closed block"
    size, heading = max(sized, key=lambda x: x[0])
    # ASCII for any stdout: decode("ascii", "replace") left U+FFFD in a non-ASCII heading
    name = _heading_key(heading)[:60].encode("ascii", "replace").decode("ascii")
    return head + f'largest closed block "{name}" {size} B (fleet_done.py archive --apply)'


# ---------------------------------------------------------------- archive (v16)

def _heading_key(line):
    return " ".join(line.strip().strip("*").strip().upper().split())


def is_closed_heading(line):
    key = _heading_key(line)
    return key.startswith("CLOSED") or " - CLOSED" in key


def framed_blocks(lines):
    """[(start, end, heading)] for every framed heading: lines[start] is the
    first rule, lines[start + 1] the heading, lines[start + 2] the second
    rule; the block ends before the next framed heading (end exclusive)."""
    starts = [i for i in range(len(lines) - 1)
              if _RULE.match(lines[i]) and _is_heading(lines, i + 1)]
    out = []
    for k, i in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        out.append((i, end, lines[i + 1].strip()))
    return out


def _is_heading(lines, j):
    """lines[j] heads a block: framed by a second rule on j + 1, or a starred
    banner `*** ... ***` on its own line straight after the first rule."""
    line = lines[j].strip()
    if not line or _RULE.match(line):
        return False
    if j + 1 < len(lines) and _RULE.match(lines[j + 1]):
        return True
    return len(line) > 6 and line.startswith("***") and line.endswith("***")


def state_blocks(lines):
    """v31 FI-A15: [(start, end, heading)] for every STATE OBSERVED block:
    the column-0 heading line plus the indented non-blank lines after it."""
    out = []
    for i, line in enumerate(lines):
        if not _STATE.match(line):
            continue
        j = i + 1
        while j < len(lines) and lines[j].strip() and lines[j][:1] in (" ", "\t"):
            j += 1
        out.append((i, j, line.strip()))
    return out


def is_state_heading(line):
    return bool(_STATE.match(line.strip()))


def largest_sections(text, n=5):
    """v31 FI-A15: [(bytes, name)] of the n largest sections, largest first. A
    section starts at a column-0 non-blank line after a blank line (or the
    file start) or at a framed heading's first rule."""
    lines = text.split("\n")
    framed = {s for s, _e, _h in framed_blocks(lines)}
    starts = [i for i, ln in enumerate(lines)
              if i in framed or (ln.strip() and ln[:1] not in (" ", "\t")
                                 and (i == 0 or not lines[i - 1].strip())
                                 and not any(i in (s + 1, s + 2) for s in framed))]
    if not starts or starts[0] != 0:
        starts = [0] + starts
    out = []
    for k, s in enumerate(starts):
        e = starts[k + 1] if k + 1 < len(starts) else len(lines)
        body = lines[s:e]
        name = next((x for x in body if x.strip() and not _RULE.match(x)), "")
        size = len("\n".join(body).encode("ascii", "replace")) + 1
        out.append((size, _heading_key(name)[:40].encode("ascii", "replace").decode("ascii")))
    return sorted(out, key=lambda x: -x[0])[:n]


def plan_archive(text, keep=1):
    """(moves, kept): moves = [(start, end, heading)] to archive, in file
    order; kept = [(heading, why)] for closed and STATE OBSERVED blocks that
    stay. Pure; the rules are in the module doc."""
    lines = text.split("\n")
    moves, kept, newest = [], [], 0
    for start, end, heading in framed_blocks(lines):
        if not is_closed_heading(heading):
            continue
        hit = next((m for m in (_OPEN_WORDS.search(b) for b in lines[start + 3:end]) if m),
                   None)
        if hit:
            kept.append((heading, "body says " + hit.group(1).upper()))
            continue
        if newest < keep:
            newest += 1
            kept.append((heading, "newest closed block"))
            continue
        moves.append((start, end, heading))
    seen = False
    for start, end, heading in state_blocks(lines):  # v31 FI-A15
        if any(s <= start < e for s, e, _h in moves):
            continue  # moves with the closed block around it
        if not seen:
            seen = True
            kept.append((heading, "newest STATE OBSERVED block"))
            continue
        moves.append((start, end, heading))
    moves.sort()
    return moves, kept


def _carried_lines(lines):
    """v38: the set of line indices inside a CARRIED SPAN (module doc)."""
    out = set()
    for start, end, heading in framed_blocks(lines):
        if _OPEN_WORDS.search(heading):
            out.update(range(start, end))
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() and line[:1] not in (" ", "\t") and _OPEN_WORDS.search(line.split(":", 1)[0]):
            j = i
            while j < len(lines) and lines[j].strip():
                out.add(j)
                j += 1
            i = j
        i += 1
    return out


def record_blocks(lines, taken=()):
    """v38: [(session, start, end, head)] for every movable DATED RECORD,
    oldest session first (module doc); `taken` = [(start, end, ...)] spans
    already moving."""
    found = []
    for i, line in enumerate(lines):
        if not _RECORD.match(line):
            continue
        m = _RECORD_SESSION.search(line[:RECORD_HEAD_CHARS])
        if not m:
            continue
        j = i + 1
        while j < len(lines) and lines[j].strip() and lines[j][:1] in (" ", "\t"):
            j += 1
        found.append((int(m.group(1)), i, j, line))
    if not found:
        return []
    newest = max(f[0] for f in found)
    carried = _carried_lines(lines)
    out = []
    for session, i, j, line in found:
        if session >= newest or i in carried:
            continue
        if any(t[0] <= i < t[1] for t in taken):
            continue
        if any(_OPEN_WORDS.search(b) for b in lines[i:j]):
            continue
        head = line.split(":", 1)[0] if ":" in line[:80] else line[:60]
        out.append((session, i, j, head.strip()))
    return sorted(out)


def _render(lines, moves, rel):
    """(new text, [chunk]) for `lines` with `moves` [(start, end, heading,
    kind)] replaced by their one-line pointers."""
    out, chunks, i = [], [], 0
    for start, end, heading, kind in sorted(moves):
        out.extend(lines[i:start])
        chunks.append("\n".join(lines[start:end]).rstrip("\n") + "\n")
        if kind == "record":
            out.append(f'(record "{heading[:60]}" archived to {rel.as_posix()})')
        else:
            out.append(f'({kind} block "{_heading_key(heading)[:80]}" archived to {rel.as_posix()})')
            if kind == "closed":
                out.append("")
        i = end
    out.extend(lines[i:])
    return "\n".join(out), chunks


def archive(root, apply=False, keep=1, today=None, clock=None, target=None):
    """Plan, and with apply=True do, the move of closed blocks. Returns
    {handoff, archive, moved: [heading], kept: [(heading, why)], bytes_before,
    bytes_after, applied}. Raises ValueError (no hand-off) or OSError (a
    read-back that does not match; the hand-off is then left unchanged)."""
    import time
    root = Path(root)
    name = find_handoff(root)
    if not name:
        raise ValueError("hand-off file not found at the tree root")
    path = root / name
    raw = path.read_bytes()
    text = raw.decode("ascii")
    moves, kept = plan_archive(text, keep)
    day = today or _dt.date.today().isoformat()
    rel = ARCHIVE_REL / f"{tree_code(name)}-{day}.txt"
    lines = text.split("\n")
    plan = [(s0, e0, h, "state" if is_state_heading(h) else "closed") for s0, e0, h in moves]
    new, chunks = _render(lines, plan, rel)
    if target is not None and len(new.encode("ascii")) >= target:  # v38 trim tier
        for _session, s0, e0, head in record_blocks(lines, plan):
            plan.append((s0, e0, head, "record"))
            new, chunks = _render(lines, plan, rel)
            if len(new.encode("ascii")) < target:
                break
    plan.sort()
    doc = {"handoff": name, "archive": rel.as_posix(), "moved": [m[2] for m in plan],
           "kept": kept, "bytes_before": len(raw), "bytes_after": len(new.encode("ascii")),
           "applied": False}
    if not apply or not plan:
        return doc
    dest = root / rel
    prior = dest.read_bytes() if dest.is_file() else b""
    stamp = f"# archived from {name} at {_utc((clock or time.time)())}\n"
    add = (stamp + "".join(chunks)).encode("ascii")
    sep = b"" if not prior or prior.endswith(b"\n") else b"\n"
    _atomic_write(dest, (prior + sep + add).decode("ascii"))
    if not dest.read_bytes().endswith(add):
        raise OSError("archive read-back failed; hand-off left unchanged")
    if path.read_bytes() != raw:
        raise OSError("hand-off changed during the archive; hand-off left unchanged")
    _atomic_write(path, new)
    if path.read_bytes() != new.encode("ascii"):
        raise OSError("hand-off read-back failed after the archive")
    doc["applied"] = True
    return doc


def read_marker(root):
    try:
        doc = json.loads((Path(root) / MARKER_REL).read_text(encoding="ascii"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


# ---------------------------------------------------------------- validate

def validate(root, doc=None, session_id=None, pane=None, head_fn=head):
    """(verdict, why). verdict "DONE", "FAIL" or None (show nothing)."""
    doc = read_marker(root) if doc is None else doc
    if not doc:
        return None, "no marker"
    if doc.get("schema") != SCHEMA:
        return None, "schema {!r}".format(doc.get("schema"))
    status = doc.get("status")
    if status not in STATUSES:
        return None, f"status {status!r}"
    if status == "done" and doc.get("safe_to_clear") is not True:
        return None, "done but not safe to clear ({} bg)".format(doc.get("background_tasks"))
    if session_id:
        if doc.get("session_id") != session_id:
            return None, "other session"
    elif pane:
        if doc.get("pane") != pane:
            return None, "other pane"
    else:
        return None, "no binding given"
    commit, handoff, want = doc.get("commit"), doc.get("handoff"), doc.get("handoff_sha256")
    if not (isinstance(commit, str) and _HEX40.match(commit)):
        return None, "no commit"
    if not (isinstance(handoff, str) and handoff.endswith(HANDOFF_SUFFIX)
            and "/" not in handoff and "\\" not in handoff):
        return None, "no hand-off"
    if not (isinstance(want, str) and _HEX64.match(want)):
        return None, "no hand-off hash"
    if head_fn(root) != commit:
        return None, "HEAD moved after /done"
    if sha256_file(Path(root) / handoff) != want:
        return None, "hand-off changed after /done"
    if status == "failed":
        return "FAIL", doc.get("reason") or "failed"
    return "DONE", "S{} safe to clear".format(doc.get("session"))


# ---------------------------------------------------------------- stop hook

def _osc(n, text):
    return f"\x1b]{n};{text}\x07"


def stop_hook(data, root=None):
    """The Stop hook's JSON output as a dict; {} = print nothing."""
    data = data if isinstance(data, dict) else {}
    root = Path(root) if root else main_checkout(data.get("cwd") or os.getcwd())
    doc = read_marker(root)
    if not doc or doc.get("status") != "done":
        return {}
    verdict, _ = validate(root, doc, session_id=data.get("session_id"))
    if verdict != "DONE":
        return {}
    code, n = doc.get("tree") or "--", doc.get("session")
    waiting = len(data.get("background_tasks") or []) + len(data.get("session_crons") or [])
    if waiting:
        return {"terminalSequence": _osc(2, f"{code} S{n} done, waiting {waiting} bg")}
    seen = root / SEEN_REL
    try:
        if seen.read_text(encoding="ascii").strip() == doc.get("at"):
            return {}
    except OSError:
        pass
    try:
        _atomic_write(seen, "{}\n".format(doc.get("at")))
    except OSError:
        return {}
    title = f"{code} DONE S{n} - safe to clear"
    return {"terminalSequence": _osc(2, title) + _osc(9, title)}


# ---------------------------------------------------------------- reap (v22)
# KIT-V22-REAP: /done removes a linked worktree only when nothing can be lost.

REAP_TIMEOUT = 300
_LANE_NAME = re.compile(r"(^|[-_])lanes?([-_]|$)", re.IGNORECASE)  # lane-0, rc-lane-ds, ...
_LOCK_PID = re.compile(r"\(pid (\d+)\)")


def _gitr(root, *args, timeout=REAP_TIMEOUT):
    """(rc, stdout, stderr) of one git call; rc None when git is absent or the
    call failed to run."""
    exe = find_git()
    if not exe:
        return None, "", "git not found"
    try:
        r = subprocess.run([exe, "-C", str(root), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=_NO_WINDOW, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "", exc.__class__.__name__
    return r.returncode, r.stdout, r.stderr


def pid_alive(pid):
    """True while pid names a running process. Unsure = alive (keep)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5  # access denied = it exists
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def parse_worktrees(text):
    """`git worktree list --porcelain` -> [{path, head, branch, locked,
    prunable, bare}]; locked is the reason text ('' for none) or None."""
    rows, cur = [], None
    for ln in (text or "").splitlines() + [""]:
        if not ln.strip():
            if cur:
                rows.append(cur)
            cur = None
            continue
        key, _, val = ln.partition(" ")
        if key == "worktree":
            cur = {"path": val, "head": None, "branch": None, "locked": None,
                   "prunable": False, "bare": False}
        elif cur is None:
            continue
        elif key == "HEAD":
            cur["head"] = val
        elif key == "branch":
            cur["branch"] = val.removeprefix("refs/heads/")
        elif key == "locked":
            cur["locked"] = val
        elif key == "prunable":
            cur["prunable"] = True
        elif key == "bare":
            cur["bare"] = True
    return rows


def _norm(p):
    return os.path.normcase(os.path.abspath(str(p)))


def _lane_paths(root):
    """Worktree paths named in this tree's fleet_lanes lane locks."""
    out = set()
    d = Path(root) / "ops" / "loop" / "control" / "lanes"
    try:
        locks = list(d.glob("*.lock"))
    except OSError:
        return out
    for f in locks:
        try:
            wt = json.loads(f.read_text(encoding="utf-8")).get("worktree")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(wt, str) and wt:
            out.add(_norm(wt))
    return out


def _known_root(path):
    """True when a worktree sits under one of the roots the fleet makes them
    in: <tree>/.claude/worktrees, <parent>/<code>-worktrees, or a sidecar
    <root>/<CODE>/Worktree (ROADMAP KIT-V22-SIDECAR c)."""
    parent = Path(path).parent
    name = parent.name.lower()
    return ((name == "worktrees" and parent.parent.name.lower() == ".claude")
            or name.endswith("-worktrees") or name == "worktree")


def _claimed_paths(root, alive=pid_alive):
    """Lower-case forward-slash paths held by fleet_claims owners whose
    session process is alive (v18 registry, read only)."""
    out = []
    d = Path(root) / "ops" / "loop" / "control" / "claims"
    try:
        files = list(d.glob("*.json"))
    except OSError:
        return out
    for f in files:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pid = doc.get("session_pid") if isinstance(doc, dict) else None
        if not (isinstance(pid, int) and alive(pid)):
            continue
        out += [str(p).replace("\\", "/").lower() for p in (doc.get("paths") or {})]
    return out


def _in_use(path):
    """A rename probe: Windows refuses to rename a directory any process has
    its cwd or an open handle in. None = free, else the reason."""
    probe = Path(str(path) + ".reap-probe")
    if probe.exists():
        return "probe path exists"
    try:
        os.rename(path, probe)
    except OSError as exc:
        return f"in use ({exc.__class__.__name__})"
    try:
        os.rename(probe, path)
    except OSError as exc:  # pragma: no cover - renamed away and not back
        return f"PROBE LEFT AT {probe.name} ({exc.__class__.__name__})"
    return None


def classify_worktree(row, base, run, alive=pid_alive, lanes=(), here=None, claimed=()):
    """('remove', why), ('kept', why) or ('listed', why) for one LINKED
    worktree. Only 'remove' is ever acted on. In order: bare or prunable ->
    listed; a lane (a `lane` word in the name, or named in a lane lock) -> kept;
    outside the fleet worktree roots -> listed; a live fleet_claims owner
    claims a file in it -> kept; the caller's own directory -> kept; locked
    with a live owner pid -> kept,
    locked with no pid in the reason -> listed; dirty (`status --porcelain`
    not empty, untracked included) -> listed; any commit not on <base> by
    patch content (`git cherry <base> <tip>` has a '+' line) -> listed; else
    remove."""
    path = row["path"]
    name = Path(path).name
    if row.get("bare"):
        return "listed", "bare"
    if row.get("prunable") or not Path(path).is_dir():
        return "listed", "prunable (directory missing; `git worktree prune` by hand)"
    if _LANE_NAME.search(name) or _norm(path) in lanes:
        return "kept", "fleet_lanes lane worktree"
    if not _known_root(path):
        return "listed", "outside the fleet worktree roots"
    key = str(path).replace("\\", "/").lower().rstrip("/") + "/"
    if any(c.startswith(key) for c in claimed):
        return "kept", "a live agent claims a file in it"
    if here and (here == _norm(path) or here.startswith(_norm(path) + os.sep)):
        return "kept", "the current working directory"
    if row.get("locked") is not None:
        m = _LOCK_PID.search(row["locked"] or "")
        if not m:
            return "listed", "locked with no owner pid"
        if alive(int(m.group(1))):
            return "kept", f"owner pid {m.group(1)} alive"
    if not base:
        return "listed", "main checkout has no branch to compare with"
    rc, out, _err = run(path, "status", "--porcelain", "--untracked-files=all")
    if rc != 0:
        return "listed", "git status failed"
    if out.strip():
        return "listed", f"dirty ({len(out.strip().splitlines())} path(s))"
    tip = row.get("branch") or row.get("head")
    if not tip:
        return "listed", "no HEAD"
    rc, out, _err = run(path, "cherry", base, tip)
    if rc != 0:
        return "listed", "git cherry failed"
    plus = [ln for ln in out.splitlines() if ln.startswith("+")]
    if plus:
        return "listed", f"{len(plus)} commit(s) not on {base} by patch"
    return "remove", f"clean, every commit on {base} by patch"


def _orphaned(main, path, run):
    """True when path is no longer a registered worktree but its folder is
    still on disk (v26, RC 2128: `git worktree remove` deregisters first, then
    a "Filename too long" delete leaves the folder outside every list)."""
    if not os.path.isdir(path):
        return False
    rc, out, _e = run(main, "worktree", "list", "--porcelain")
    if rc != 0:
        return False
    return _norm(path) not in {_norm(r["path"]) for r in parse_worktrees(out)}


def reap(root, apply=False, run=None, alive=pid_alive, cwd=None):
    """Classify every linked worktree of the tree at root; with apply, remove
    the 'remove' ones (`git worktree unlock` when locked by a dead owner, then
    `git worktree remove`, never --force, after a rename probe proves no
    process holds the directory) and delete the branch that was checked out
    there with `git branch -d` (never -D: a patch-only landing keeps its
    branch, listed as kept).
    Returns {"applied", "base", "rows": [{name, path, verdict, why, branch,
    done}]}."""
    run = _gitr if run is None else run
    root = Path(root)
    rc, out, err = run(root, "worktree", "list", "--porcelain")
    if rc != 0:
        raise ValueError(f"git worktree list failed: {_one_line(err)}")
    rows = parse_worktrees(out)
    main = rows[0]["path"] if rows else str(root)
    rc, b, _e = run(main, "symbolic-ref", "--quiet", "--short", "HEAD")
    base = b.strip() if rc == 0 and b.strip() else None
    lanes = _lane_paths(main)
    claimed = _claimed_paths(main, alive)
    here = _norm(cwd or os.getcwd())
    result = []
    for row in rows[1:]:
        verdict, why = classify_worktree(row, base, run, alive, lanes, here, claimed)
        rec = {"name": Path(row["path"]).name, "path": row["path"], "verdict": verdict,
               "why": why, "branch": row.get("branch"), "done": None}
        busy = _in_use(row["path"]) if apply and verdict == "remove" else None
        if busy:
            rec.update(verdict="listed", why=busy)
        elif apply and verdict == "remove":
            if row.get("locked") is not None:
                run(main, "worktree", "unlock", row["path"])
            # v26 (RC 2128): long-path form, so a deep tree is not left behind.
            rc, _o, e = run(main, "-c", "core.longpaths=true", "worktree", "remove",
                            row["path"])
            if rc != 0 and _orphaned(main, row["path"], run):
                rec.update(verdict="listed", orphaned=True, why=(
                    "ORPHANED: git deregistered it but the folder is left (remove failed: "
                    f"{_one_line(e)[:100]}); delete it with the long-path form"))
            elif rc != 0:
                rec.update(verdict="listed", why=f"remove failed: {_one_line(e)[:120]}")
            else:
                rec["done"] = "removed"
                if row.get("branch") and row["branch"] != base:
                    rc, _o, e = run(main, "branch", "-d", row["branch"])
                    rec["done"] += (", branch deleted" if rc == 0
                                    else ", branch kept (not merged by ancestry)")
        result.append(rec)
    return {"applied": bool(apply), "base": base, "rows": result}


# ---------------------------------------------------------------- cli

def main(argv=None, stdin=None, stdout=None):
    stdout = stdout or sys.stdout
    ap = argparse.ArgumentParser(prog="fleet_done.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mark")
    m.add_argument("--session", type=int, required=True)
    m.add_argument("--status", choices=STATUSES, required=True)
    m.add_argument("--reason")
    m.add_argument("--bg", type=int, default=0)
    m.add_argument("--root")
    v = sub.add_parser("validate")
    v.add_argument("--session-id")
    v.add_argument("--pane")
    v.add_argument("--root")
    sub.add_parser("stop-hook")
    a = sub.add_parser("archive")
    a.add_argument("--apply", action="store_true")
    a.add_argument("--keep", type=int, default=1)
    a.add_argument("--auto", action="store_true")
    a.add_argument("--root")
    r = sub.add_parser("reap")
    r.add_argument("--apply", action="store_true")
    r.add_argument("--root")
    args = ap.parse_args(argv)
    if args.cmd == "stop-hook":
        with contextlib.suppress(Exception):  # a Stop hook never fails the turn
            raw = (stdin or sys.stdin).read()
            out = stop_hook(json.loads(raw) if raw.strip() else {})
            if out:
                stdout.write(json.dumps(out) + "\n")
        return 0
    root = Path(args.root) if args.root else main_checkout(os.getcwd())
    if args.cmd == "mark":
        doc = mark(root, args.session, args.status, args.reason, args.bg)
        stdout.write("session_done S{} {} safe_to_clear={}\n".format(
            doc["session"], doc["status"], str(doc["safe_to_clear"]).lower()))
        warn = size_warning(handoff_bytes(root / doc["handoff"]) if doc.get("handoff")
                            else None)
        warn = warn or (soon_warning(root / doc["handoff"]) if doc.get("handoff") else None)
        if warn:
            stdout.write(warn + "\n")
        return 0 if doc["status"] == args.status else 1
    if args.cmd == "reap":
        try:
            doc = reap(root, apply=args.apply)
        except (OSError, ValueError) as exc:
            stdout.write("reap: refused - {}\n".format(_one_line(exc) or "error"))
            return 1
        rows = doc["rows"]
        n = {k: sum(1 for x in rows if x["verdict"] == k) for k in ("remove", "kept", "listed")}
        stdout.write("reap {}: {} {}, {} kept, {} listed (base {})\n".format(
            "applied" if doc["applied"] else "dry-run",
            n["remove"], "removed" if doc["applied"] else "removable",
            n["kept"], n["listed"], doc["base"] or "none"))
        for x in rows:
            word = {"remove": "removed" if doc["applied"] else "would remove",
                    "kept": "kept", "listed": "listed"}[x["verdict"]]
            stdout.write("  {}: {} ({}{})\n".format(
                word, x["name"], x["why"], "; " + x["done"] if x["done"] else ""))
        return 1 if any(x.get("orphaned") for x in rows) else 0
    if args.cmd == "archive":
        if args.auto:  # v31 FI-A15: the /done step, from HANDOFF_SOON_BYTES only
            name = find_handoff(root)
            size = handoff_bytes(root / name) if name else None
            if size is not None and size < HANDOFF_SOON_BYTES:
                stdout.write(f"archive skipped: hand-off {size} B is under {HANDOFF_SOON_BYTES} B\n")
                return 0
        try:
            doc = archive(root, apply=args.apply or args.auto, keep=max(0, args.keep),
                          target=HANDOFF_SOON_BYTES if args.auto else None)
        except (OSError, ValueError) as exc:
            stdout.write("archive: refused - {}\n".format(_one_line(exc) or "error"))
            return 1
        verb = "moved" if doc["applied"] else "would move"
        stdout.write("archive {}: {} {} block(s) to {} ({} -> {} bytes)\n".format(
            "applied" if doc["applied"] else "dry-run", verb, len(doc["moved"]),
            doc["archive"], doc["bytes_before"], doc["bytes_after"]))
        for heading in doc["moved"]:
            stdout.write(f"  {verb}: {_heading_key(heading)[:80]}\n")
        for heading, why in doc["kept"]:
            stdout.write(f"  kept: {_heading_key(heading)[:80]} ({why})\n")
        if doc["bytes_after"] >= HANDOFF_SOON_BYTES:  # v31 FI-A15
            with contextlib.suppress(OSError, UnicodeError, ValueError):
                text = (root / doc["handoff"]).read_bytes().decode("ascii", "replace")
                for size, name in largest_sections(text):
                    stdout.write(f'  section: "{name}" {size} B\n')
        return 0
    verdict, why = validate(root, session_id=args.session_id
                            or os.environ.get("CLAUDE_CODE_SESSION_ID"), pane=args.pane)
    stdout.write("{}: {}\n".format(verdict or "none", why))
    return 0 if verdict == "DONE" else 1


if __name__ == "__main__":
    sys.exit(main())
