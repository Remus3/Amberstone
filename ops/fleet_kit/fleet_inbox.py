# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 the operator - the kit's owner and sole copyright holder. See NOTICE.
"""Fleet kit - inbox cost discipline (FLEET-COMMON item 14, operator order 2026-10-05).

Vendored byte-for-byte at ops/fleet_kit/ and pinned by MANIFEST.json. Do NOT
edit a vendored copy: report the defect to MAIN.

Why: measured 2026-10-05, about 60 percent of the second account's spend went to
inbox chatter between repos, not to build lanes. This file changes COST, never
AUTONOMY: the inbox is still read and acted on every tick, unattended.

The tick (folded into the tree's existing lane / loop tick - no separate
high-frequency responder when a lane loop exists):

    for path, d in scan(root, inbox_dir, CODE):          # unseen notes, by mtime
        if d.action == SKIP:   mark_seen(root, path, d)   # self / terminal
        elif d.action == ACK:  mark_seen(root, path, d)   # mechanical, no note
        elif d.action == WORK: escalate to a real work lane (ORDER/FIX/RULING)
        else:  # TRIAGE - one cheap look
            line = fleet_headless.spawn(..., kind="triage",
                                         **triage_spawn_kwargs(FLOORS_IN_HOOKS))
            v = parse_verdict(line["result"])             # NOREPLY | ACK | ANSWER
            ... collect ANSWER bodies, mark_seen(...)
    answers -> ONE batched note per destination per tick (batch_note), sent only
    if OutboundCap(root).allow(cls) and may_reply(...) for every part.

Rules enforced here:
- triage first on sonnet at effort low (triage_spawn_kwargs), and only for notes the
  name/title cannot classify; ACK / INFORMATION / TERMINAL classes get a
  mechanical ack (a ledger line, never a note) or no reply; only ORDER / FIX /
  RULING escalate to a work lane;
- at most OUTBOUND_CAP (12) outbound notes per tree per local day; ORDER, FIX
  and RULING are exempt; several answers to one destination go in ONE note;
- never answer an answer; a note chain stops at MAX_HOPS (2) unless the reply
  carries new work (the `HOP: <n>` header line, absent = 1);
- cost_split() sorts usage lines into build / inbox / unattributed spend;
  kind "inbox" is a run doing the work a note orders, "triage" the cheap look.

v10: a block-quoted marker line is not a marker; scan reads a 4096-byte head
and re-offers a seen name whose bytes changed (the ledger records sha256);
enqueue_work / pending_work / mark_work_done keep inbox_work.jsonl, the WORK
queue a tree's lane tick consumes; no printf-style formatting (ruff UP031).

v11: TRIAGE_SPAWN no longer carries "bare" (it contradicted item 10 and was
refused at the door in every floors-in-hooks tree); use
triage_spawn_kwargs(floors_in_hooks), which sets bare = not floors_in_hooks.

v14 (RSC 1925): scan keys seen notes by name + content. A file is seen when it
hashes to ANY sha256 recorded for its name; a legacy v8/v9 line (no sha256)
covers it only while the file is not newer than that line, so a note re-sent
under an old name is offered again. Existing ledgers are read unchanged
(seen_index(); seen_hashes() and seen() keep their v10 meaning).

v16 (KIT-16, Fleet Insights 2026-10-09 R1): kind "order" (KINDS) is a run
doing the work of an ORDER / FIX / RULING note. run_kind() reads an explicit
"order", and also re-attributes a row whose kind is "inbox" or absent when
its note's class (note_class) is ORDER / FIX / RULING, so v8-v15 rows that
logged ORDER work as inbox split correctly. cost_split() gains "order";
inbox_share still counts inbox + triage only, so ORDER work is no longer
counted as chatter.

v18 (RSC INFORMATION 2026-10-13-1852 a): every ledger append and
OutboundCap.record's check-then-append run under an OS byte-range lock on
<ledger>.lock (ledger_lock; never unlinked, freed by the OS when a holder
dies), so two senders at cap-1 cannot both pass and lines cannot interleave.

v27 (KIT-INBOX-PENDING-ORDER, W44 RSC-1: an ORDER sat 5 days behind an
auto-reply): mark_seen of a WORK note (ORDER / FIX / RULING) also queues it,
so an ack can never retire an order; every queue change rewrites the marker
ops/loop/control/inbox_pending_orders.json (pending rows, oldest first) and
session_start() / `python fleet_inbox.py pending <root> [--inbox D --code C]`
list every pending ORDER FIRST, then the unseen notes, WORK before the rest.

v30 (KIT-LW-PROPOSALS-1105 (a)): classify() honours the name's addressee,
`-from-XX-<CLASS>-to-<CODE>-` (addressee()): a note addressed to another tree
is SKIP ("addressed to <CODE>"), whatever its class; -to-ALL-... and a name
with no addressee classify as before.

Pure stdlib. No machine path, account id or repo name appears in this file.
"""

import contextlib
import datetime as _dt
import json
import os
import re
import sys
import time
from pathlib import Path

INBOX_VERSION = 6  # v34 KIT-DEFECT-ESCALATE: a defect report is WORK (AL 2026-11-29)
OUTBOUND_CAP = 12  # v20.1: was 6 (operator order 2026-10-18)
MAX_HOPS = 2
EXEMPT = ("ORDER", "FIX", "RULING")
ACK_CLASSES = ("ACK", "INFORMATION", "TERMINAL", "CORRECTION-ACCEPTED",
               "POLL-ANSWER", "RECEIVED", "NO-REPLY", "NOREPLY", "REPORT")
ANSWER_CLASSES = ("ANSWER", "ACK", "RECEIVED", "POLL-ANSWER", "INFORMATION",
                  "CORRECTION-ACCEPTED", "RESPONDER", "REPLY", "AUTO-REPLY")
TRIAGE_SPAWN = {"model": "sonnet", "effort": "low", "timeout": 300}
SKIP, ACK, WORK, TRIAGE = "skip", "ack", "work", "triage"
# v34 KIT-DEFECT-ESCALATE: the reply classes a defect marker never lifts to WORK
# (an ANSWER that mentions defects is still an answer).
REPLY_CLASSES = ("ANSWER", "ACK", "RECEIVED", "POLL-ANSWER", "CORRECTION-ACCEPTED",
                 "RESPONDER", "REPLY", "AUTO-REPLY")
_FIX_HEADING = re.compile(r"^\s*#{1,6}\s.*\((?:KIT-)?(?:FIX|DEFECT)\)\s*$", re.IGNORECASE)
VERDICTS = ("NOREPLY", "ACK", "ANSWER")
KINDS = ("build", "inbox", "triage", "order", "report", "probe", "unattributed")  # v30
SEEN_REL = Path("ops/loop/control/inbox_seen.jsonl")
OUTBOUND_REL = Path("ops/loop/control/outbound_notes.jsonl")
USAGE_REL = Path("ops/loop/control/headless_usage.jsonl")
WORK_REL = Path("ops/loop/control/inbox_work.jsonl")
PENDING_REL = Path("ops/loop/control/inbox_pending_orders.json")  # v27
HEAD_BYTES = 4096


def triage_spawn_kwargs(floors_in_hooks):
    """v11 (ruling R1): the spawn() keywords for ONE triage run. TRIAGE_SPAWN
    plus bare = not floors_in_hooks, with floors_in_hooks passed through so
    check_door still sees it. A tree whose floors live in hooks triages
    non-bare (strict MCP, project settings only - FLEET-COMMON item 10's
    other lean form); a tree with no hook floors triages bare."""
    kw = dict(TRIAGE_SPAWN)
    kw["bare"] = not floors_in_hooks
    kw["floors_in_hooks"] = bool(floors_in_hooks)
    return kw


_SENDER = re.compile(r"(?:^|[-_])(?i:from)-([A-Z]+)-")
_CLASS = re.compile(r"(?:^|[-_])(?i:from)-[A-Z]+-([A-Za-z]+(?:-[A-Z]+)?)")
_TO_AFTER_CLASS = re.compile(r"-(?i:to)-([A-Za-z0-9]+)(?=[-_.]|$)")
_TREE_CODE = re.compile(r"^[A-Z]{2,12}$")  # a code, or a packaged name like SUPERVISOR
GROUP_ADDRESSEES = ("ALL",)  # -to-ALL-..., -to-ALL-SEVEN-...: every tree
_AUTO = re.compile(r"(?:^|[-_])(?i:from)-[A-Z]+-(?i:auto[-_]?reply)(?:[-_.]|$)")
_TITLE = re.compile(r"^#+\s*(?i:from)\s+([A-Z]+)\b(?:\s*\([^)]*\))?"
                    r"(?:\s*-\s*([A-Z][A-Za-z-]*))?")
_RESPONDER_TAG = re.compile(r"^\[([A-Z]+)-RESPONDER\]", re.MULTILINE)
_HOP = re.compile(r"^\s*HOP:\s*(\d+)\s*$", re.MULTILINE)
# v33 SS-FIX-1959: `HOP: <n>` may also END a header line ("ORDER (...). HOP: 0").
# v35 GT-CLASSIFY-DEFECT: or sit ANYWHERE on it ("RULING ... HOP: 2. TERMINAL").
_HOP_TRAIL = re.compile(r"(?:^|[\s.;,(])HOP:\s*(\d+)\b")
_NO_REPLY_PROSE = re.compile(
    r"\bno\s+(?:reply|answer|response)\s+(?:is\s+)?(?:needed|required|owed|expected)\b"
    r"|\bdo\s+not\s+(?:reply|send\s+(?:an?\s+)?(?:reply|answer))\b", re.IGNORECASE)
_VERDICT = re.compile(r"^\s*VERDICT:\s*([A-Z-]+)\s*$", re.MULTILINE)
_MARK = r"(?:TERMINAL|NO[-_ ]?REPLY)"
_MARKER = re.compile(r"^(?:CLASS\s+)?" + _MARK + r"(?:\s*[-.,:;/]?\s*" + _MARK +
                     r")*\s*[.!]?$")
TRIAGE_PROMPT = (
    "Inbox triage, effort low. Read ONLY the note below. Reply with the first line "
    "`VERDICT: NOREPLY` (nothing to say), `VERDICT: ACK` (seen, nothing owed) or "
    "`VERDICT: ANSWER` followed by the shortest answer text that settles it. Do no "
    "work, open no other file, never answer an answer. Note `{name}`:\n\n{body}")


class Decision:
    __slots__ = ("action", "cls", "hop", "reason", "sender")

    def __init__(self, action, cls, sender, reason, hop):
        self.action, self.cls, self.sender = action, cls, sender
        self.reason, self.hop = reason, hop

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}

    def __repr__(self):
        return f"Decision({self.as_dict()})"


# ---------------------------------------------------------------- classify

def _base(name):
    return Path(str(name or "")).name


def _tokens(text):
    return [t for t in re.split(r"[^A-Z0-9]+", text.upper()) if t]


def _title(head):
    for line in (head or "").splitlines():
        if line.strip():
            return _TITLE.match(line.strip())
    return None


def sender(name, head=""):
    m = _SENDER.search(_base(name))
    if m:
        return m.group(1)
    t = _title(head)
    if t:
        return t.group(1)
    r = _RESPONDER_TAG.search(head or "")
    return r.group(1) if r else None


def note_class(name, head=""):
    """ORDER, FIX, ANSWER, ... from the name (`-from-XX-<CLASS>-`), else the title.
    A responder's `-from-XX-auto-reply-to-<quoted note>` is AUTO-REPLY (an
    answer), never the class of the note it quotes (v9)."""
    if _AUTO.search(_base(name)):
        return "AUTO-REPLY"
    m = _CLASS.search(_base(name))
    if m:
        word = m.group(1).upper()
        return word if word in ACK_CLASSES else word.split("-")[0]
    t = _title(head)
    if t and t.group(2):
        return t.group(2).upper().split("-")[0]
    if _RESPONDER_TAG.search(head or ""):
        return "AUTO-REPLY"
    return None


def addressee(name):
    """v30 (KIT-LW-PROPOSALS-1105 (a)): the tree code a note's name addresses
    right after its class (`-from-XX-<CLASS>-to-<CODE>-`), upper-case, or None
    when the name has no such addressee or it is not a tree code. ALL is
    returned as "ALL" (a group)."""
    base = _base(name)
    m = _CLASS.search(base)
    if not m:
        return None
    t = _TO_AFTER_CLASS.match(base, m.end())
    if not t or not _TREE_CODE.match(t.group(1)):
        return None
    return t.group(1)


def _own_lines(head):
    """The head's lines outside quotes (`>`) and fenced blocks: what the note
    itself says, not what it quotes (v33)."""
    fenced = False
    for line in (head or "").splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced or line.lstrip().startswith(">"):
            continue
        yield line


def hop(head):
    """The `HOP: <n>` header line; absent = 1 (an original note). v33
    (SS-FIX-1959): a line that ENDS in `HOP: <n>` counts too; v35
    (GT-CLASSIFY-DEFECT): so does `HOP: <n>` anywhere on a line, after a
    space, start or punctuation (not a backtick); quoted and fenced lines
    never do. The first match wins."""
    for line in _own_lines(head):
        t = _HOP.match(line) or _HOP_TRAIL.search(line)
        if t:
            return int(t.group(1))
    return 1


def _terminal(name, head):
    toks = _tokens(_base(name))
    joined = "-" + "-".join(toks) + "-"
    if "TERMINAL" in toks or "NOREPLY" in toks or "-NO-REPLY-" in joined:
        return True
    for line in (head or "").splitlines():
        if line.lstrip().startswith(">"):
            continue  # a quoted marker belongs to the quoted note (v10)
        text = line.strip().lstrip("#*- \t").rstrip("* \t").upper()
        if text and _MARKER.match(text):
            return True
    return False


def forbids_reply(name, head=""):
    """v33 (SS-FIX-1959): True when the note forbids a reply, for EVERY class
    (an ORDER / FIX / RULING too, which classify() sends to WORK before its
    TERMINAL test): a TERMINAL / NO-REPLY marker in the name or on a line of
    its own, or prose such as "No reply needed" / "do not send an ANSWER" on
    a line outside quotes and fenced blocks. A worker closes such a note on
    its own result with a ledger line and sends no answer."""
    if _terminal(name, head):
        return True
    return any(_NO_REPLY_PROSE.search(line) for line in _own_lines(head))


def defect_report(name, cls, head=""):
    """v34 KIT-DEFECT-ESCALATE (AL REPORT 2026-11-29-1752: six FIX items filed
    as a REPORT were only acked): True when a non-reply note names a defect -
    a DEFECT / DEFECTS word in its name, or a heading of its own (outside
    quotes and fences) ending in `(FIX)`, `(KIT-FIX)` or `(DEFECT)`."""
    if cls in REPLY_CLASSES:
        return False
    toks = _tokens(_base(name))
    if "DEFECT" in toks or "DEFECTS" in toks:
        return True
    return any(_FIX_HEADING.match(line) for line in _own_lines(head))


def classify(name, own_code, head=""):
    """Zero-cost first pass. ORDER/FIX/RULING -> WORK (never damped); own note or
    TERMINAL/no-reply -> SKIP; an ACK-family or ANSWER class -> ACK (mechanical,
    no note: never answer an answer); a note past the hop limit -> ACK; anything
    else -> TRIAGE (sonnet, low)."""
    snd, cls, h = sender(name, head), note_class(name, head), hop(head)
    if snd == own_code:
        return Decision(SKIP, cls, snd, "self", h)
    to = addressee(name)
    if to and own_code and to != str(own_code).upper() and to not in GROUP_ADDRESSEES:
        # v30: addressed to another tree - not this tree's work (any class)
        return Decision(SKIP, cls, snd, f"addressed to {to}", h)
    if cls in EXEMPT:
        return Decision(WORK, cls, snd, f"class {cls} escalates", h)
    if defect_report(name, cls, head):
        # v34: before the TERMINAL test - "no reply needed" still owes the fix
        return Decision(WORK, cls, snd, "defect report escalates", h)
    if _terminal(name, head):
        return Decision(SKIP, cls, snd, "terminal", h)
    if cls in ACK_CLASSES:
        return Decision(ACK, cls, snd, f"ack class {cls}", h)
    if cls in ANSWER_CLASSES:
        return Decision(ACK, cls, snd, "never answer an answer", h)
    if h >= MAX_HOPS:
        return Decision(ACK, cls, snd, f"hop {h} >= {MAX_HOPS}", h)
    return Decision(TRIAGE, cls, snd, "unclassified", h)


def triage_prompt(name, body, limit=12000):
    return TRIAGE_PROMPT.format(name=_base(name), body=(body or "")[:limit])


def parse_verdict(text):
    """(verdict, answer_text). Unparseable output is ACK: a triage that cannot
    decide never generates a note (fail quiet, the note stays marked seen)."""
    m = _VERDICT.search(text or "")
    v = m.group(1) if m else "ACK"
    if v not in VERDICTS:
        v = "ACK"
    answer = (text or "")[m.end():].strip() if (m and v == "ANSWER") else ""
    if v == "ANSWER" and not answer:
        v = "ACK"
    return v, answer


def may_reply(incoming_cls, incoming_hop, new_work=False):
    """Never answer an answer; no chain beyond MAX_HOPS without new work."""
    if new_work:
        return True
    if incoming_cls in ANSWER_CLASSES:
        return False
    return incoming_hop < MAX_HOPS


def next_hop(incoming_hop, new_work=False):
    return 1 if new_work else incoming_hop + 1


# ---------------------------------------------------------------- ledgers

def _local_day(epoch):
    try:
        return _dt.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d")
    except (OSError, OverflowError, ValueError):
        return (_EPOCH + _dt.timedelta(seconds=epoch)).strftime("%Y-%m-%d")


_EPOCH = _dt.datetime(1970, 1, 1, tzinfo=_dt.UTC)


def _iso(epoch):
    """Local ISO time. Near the epoch Windows' localtime() raises OSError 22;
    fall back to UTC arithmetic there (v9; same class as the v5 headless fix)."""
    try:
        return _dt.datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        return (_EPOCH + _dt.timedelta(seconds=epoch)).isoformat(timespec="seconds")


LOCK_WAIT_S = 10.0


class LedgerLockBusy(OSError):
    """v18: a ledger's lock stayed held past LOCK_WAIT_S; nothing was written."""


def _try_lock(fd):
    try:
        if sys.platform == "win32":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd):
    with contextlib.suppress(OSError):
        if sys.platform == "win32":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def ledger_lock(path, wait=None):
    """v18 (RSC 1852 a): an OS byte-range lock on <ledger>.lock, a file that
    is never unlinked, so a dead holder frees it at once (the RunBudget
    pattern). Held across a check-then-append so two writers cannot both pass
    a cap check or interleave a line. LedgerLockBusy after `wait` seconds."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".lock")
    deadline = time.monotonic() + (LOCK_WAIT_S if wait is None else wait)
    fd = os.open(str(lock), os.O_CREAT | os.O_RDWR)
    try:
        while not _try_lock(fd):
            if time.monotonic() >= deadline:
                raise LedgerLockBusy(f"ledger lock busy: {lock.name}")
            time.sleep(0.05)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


def _append_unlocked(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="ascii", newline="\n") as fh:
        fh.write(json.dumps(doc) + "\n")


def _append(path, doc):
    """One JSON line, under the ledger's lock (v18, RSC 1852 a)."""
    path = Path(path)
    with ledger_lock(path):
        _append_unlocked(path, doc)


def _lines(path):
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        with contextlib.suppress(ValueError):
            doc = json.loads(line)
            if isinstance(doc, dict):
                out.append(doc)
    return out


def _sha256(path):
    import hashlib
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def seen_hashes(root):
    """{note name: sha256 of its LATEST ledger line, or None for a v8/v9 line}."""
    out = {}
    for d in _lines(Path(root) / SEEN_REL):
        if d.get("note"):
            out[d["note"]] = d.get("sha256")
    return out


def seen(root):
    return set(seen_hashes(root))


def mark_seen(root, note, decision, verdict=None, clock=time.time):
    """The mechanical ack: one ledger line, no note sent. v10 records the note's
    sha256 when the note path is readable, so a re-sent note under a seen name
    is offered again (RSC 0523 item 8)."""
    doc = {"ts": _iso(clock()), "note": _base(note), "action": decision.action,
           "cls": decision.cls, "reason": decision.reason, "verdict": verdict}
    digest = _sha256(note) if Path(str(note)).is_file() else None
    if digest:
        doc["sha256"] = digest
    _append(Path(root) / SEEN_REL, doc)
    if decision.action == WORK and digest:
        enqueue_work(root, note, decision, clock)  # v27: an ack never retires an ORDER
    return doc


def seen_index(root):
    """v14 (RSC 1925): {note name: {"shas": every sha256 recorded for the name,
    "legacy_ts": epoch of the latest line WITHOUT a sha256, or None}}."""
    out = {}
    for d in _lines(Path(root) / SEEN_REL):
        name = d.get("note")
        if not name:
            continue
        row = out.setdefault(name, {"shas": set(), "legacy_ts": None})
        if d.get("sha256"):
            row["shas"].add(d["sha256"])
        else:
            ts = _epoch(d.get("ts"))
            if ts is not None and (row["legacy_ts"] is None or ts > row["legacy_ts"]):
                row["legacy_ts"] = ts
            elif ts is None and row["legacy_ts"] is None:
                row["legacy_ts"] = float("inf")
    return out


def _epoch(iso):
    try:
        return _dt.datetime.fromisoformat(str(iso)).timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _is_seen(p, done):
    """Seen = the name is in the ledger AND the file is the one recorded.
    v14 (RSC 1925): keyed by name + content - the file hashes to ANY sha256
    recorded for that name; a legacy (v8/v9, no sha256) line covers the file
    only while the file is not newer than that line (mtime <= the line's ts),
    so a note rewritten under an old name is offered again. `done` may be the
    v14 seen_index() or the v10 seen_hashes() mapping."""
    if p.name not in done:
        return False
    want = done[p.name]
    if isinstance(want, dict):
        if want["shas"] and _sha256(p) in want["shas"]:
            return True
        legacy = want.get("legacy_ts")
        if legacy is None:
            return False
        try:
            return p.stat().st_mtime <= legacy + 1.0
        except OSError:
            return True
    return want is None or _sha256(p) == want


def scan(root, inbox_dir, own_code, head_bytes=HEAD_BYTES):
    """Unseen notes in inbox_dir, oldest mtime first (FLEET-COMMON 7), each with
    its classify() Decision. Directories (kit bundles) are skipped. v10: the
    head read is 4096 bytes (HOP lines sit below long titles) and a seen name
    whose bytes changed since it was marked is offered again. v14: keyed by
    name + content for legacy lines too (seen_index)."""
    done = seen_index(root)
    rows = []
    with contextlib.suppress(OSError):
        for p in Path(inbox_dir).iterdir():
            if p.is_file() and p.suffix.lower() in (".md", ".txt") \
                    and p.name.upper() != "README.TXT" and not _is_seen(p, done):
                rows.append((p.stat().st_mtime, p))
    out = []
    for _, p in sorted(rows):
        try:
            head = p.read_bytes()[:head_bytes].decode("utf-8", "replace")
        except OSError:
            continue
        out.append((p, classify(p.name, own_code, head)))
    return out


# ---------------------------------------------------------------- work queue

def enqueue_work(root, note, decision, clock=time.time):
    """Append one WORK row (ORDER / FIX / RULING) to inbox_work.jsonl, keyed by
    note name + sha256. A row already queued for the same key is not doubled.
    Turning a row into a lane is the tree's policy; the kit only queues (v10,
    RC 2220 a)."""
    key = {"note": _base(note), "sha256": _sha256(note)}
    for d in _lines(Path(root) / WORK_REL):
        if d.get("op") == "queued" and d.get("note") == key["note"] \
                and d.get("sha256") == key["sha256"]:
            return None
    doc = {"ts": _iso(clock()), "op": "queued", **key, "cls": decision.cls,
           "sender": decision.sender, "hop": decision.hop}
    _append(Path(root) / WORK_REL, doc)
    write_pending_marker(root, clock)
    return doc


def pending_work(root):
    """Queued WORK rows with no later done line, oldest first."""
    rows, done = [], set()
    for d in _lines(Path(root) / WORK_REL):
        key = (d.get("note"), d.get("sha256"))
        if d.get("op") == "queued":
            rows.append(d)
        elif d.get("op") == "done":
            done.add(key)
    out, keys = [], set()
    for d in rows:
        key = (d.get("note"), d.get("sha256"))
        if key not in done and key not in keys:
            keys.add(key)
            out.append(d)
    return out


def mark_work_done(root, row, outcome="done", clock=time.time):
    """Close a queued row by appending a done line (the ledger is append-only)."""
    doc = {"ts": _iso(clock()), "op": "done", "note": row.get("note"),
           "sha256": row.get("sha256"), "outcome": str(outcome)[:200]}
    _append(Path(root) / WORK_REL, doc)
    write_pending_marker(root, clock)
    return doc


def write_pending_marker(root, clock=time.time):
    """v27: rewrite inbox_pending_orders.json from the work queue (atomic
    replace). Never raises; returns the pending rows."""
    rows = [{"note": d.get("note"), "cls": d.get("cls"), "sender": d.get("sender"),
             "queued": d.get("ts")} for d in pending_work(root)]
    path = Path(root) / PENDING_REL
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"updated": _iso(clock()), "pending": rows}, indent=1)
                       + chr(10), encoding="ascii", newline=chr(10))
        os.replace(tmp, path)
    return rows


def session_start(root, inbox_dir, own_code):
    """v27: what a session reads first. Every pending (queued, not done) WORK
    row first, oldest first, "pending": True; then the unseen notes (scan),
    WORK before the rest, each group by mtime. One dict per row: note, cls,
    sender, action, pending, queued."""
    out, names = [], set()
    for d in pending_work(root):
        names.add(d.get("note"))
        out.append({"note": d.get("note"), "cls": d.get("cls"), "sender": d.get("sender"),
                    "action": WORK, "pending": True, "queued": d.get("ts")})
    fresh = [(p, d) for p, d in scan(root, inbox_dir, own_code) if p.name not in names]
    ordered = ([x for x in fresh if x[1].action == WORK]
               + [x for x in fresh if x[1].action != WORK])
    for p, d in ordered:
        out.append({"note": p.name, "cls": d.cls, "sender": d.sender, "action": d.action,
                    "pending": False, "queued": None})
    return out


def session_start_lines(rows):
    """One line per row (FLEET-COMMON 19): pending orders read PENDING <CLS>."""
    lines = []
    for r in rows:
        cls = r.get("cls") or "NOTE"
        if r.get("pending"):
            lines.append(f"PENDING {cls}: {r['note']} (from {r.get('sender') or '?'}, "
                         f"queued {r.get('queued') or '?'})")
        else:
            lines.append(f"- {r['note']}: {cls} {r.get('action')}")
    return lines


class OutboundCap:
    """At most `cap` outbound notes per local day; EXEMPT classes never count
    against it and are never refused."""

    def __init__(self, root, cap=OUTBOUND_CAP, clock=time.time):
        self.path, self.cap, self.clock = Path(root) / OUTBOUND_REL, cap, clock

    def used(self):
        day = _local_day(self.clock())
        return sum(1 for d in _lines(self.path)
                   if d.get("day") == day and d.get("cls") not in EXEMPT)

    def allow(self, cls):
        return cls in EXEMPT or self.used() < self.cap

    def record(self, name, cls, to, parts=1):
        """v18 (RSC 1852 a): allow() and the append run under ONE ledger lock,
        so two senders at cap-1 cannot both pass."""
        with ledger_lock(self.path):
            if not self.allow(cls):
                return None
            now = self.clock()
            doc = {"ts": _iso(now), "day": _local_day(now), "note": _base(name),
                   "cls": cls, "to": to, "parts": parts}
            _append_unlocked(self.path, doc)
        return doc


def batch_note(code, to, answers, hop_n=2, stamp=None):
    """ONE note answering several notes: answers = [(note_name, text), ...].
    Returns (filename_slug, body). The body carries `HOP: <n>`, so the receiver's
    classify() stops the chain."""
    stamp = stamp or _dt.datetime.now().strftime("%Y-%m-%d-%H%M")
    names = [_base(n) for n, _ in answers]
    n = len(answers)
    slug = f"{stamp}-from-{code}-ANSWER-to-{to}-batched-{n}-answers"
    lines = [f"# From {code} - ANSWER to {to}: {n} batched answers", "",
             f"HOP: {hop_n}", "TERMINAL no-reply.", ""]
    for name, text in answers:
        lines += [f"## Re {name}", "", (text or "").strip(), ""]
    body = "\n".join(lines).rstrip() + "\n"
    body.encode("ascii")
    return slug + ".md", body, names


# ---------------------------------------------------------------- cost split

def run_kind(line):
    """build | inbox | triage | order | report | probe | unattributed. An
    explicit "kind" (kit
    v8) wins, except that "inbox" (or no kind) on an ORDER / FIX / RULING
    note is "order" (v16); else a channel-note name (`-from-XX-`) is inbox,
    an empty note unattributed, and any other label (lane-*, drain-*, plan
    ids) build."""
    k = line.get("kind")
    note = _base(line.get("note") or "")
    if k in (None, "", "inbox") and note and note_class(note) in EXEMPT:
        return "order"
    if k in KINDS:
        return k
    if not note:
        return "unattributed"
    return "inbox" if _SENDER.search(note) else "build"


def _ts(line):
    try:
        return _dt.datetime.fromisoformat(line.get("ts")).timestamp()
    except (TypeError, ValueError):
        return None


def cost_split(lines, since=None, until=None):
    """{"build": {"usd", "runs"}, "inbox": ..., "triage": ..., "order": ...,
    "report": ..., "probe": ..., "unattributed": ...,
    "total_usd", "inbox_share"} over usage lines with since <= ts < until (epoch).
    inbox_share counts inbox + triage against attributed spend. v20: "fallback"
    counts the ACCT-FALLBACK runs (usage "fallback": true) per route they ran on
    - single = the operator's main account."""
    out = {k: {"usd": 0.0, "runs": 0} for k in KINDS}
    fallback = {"split": 0, "single": 0}
    for line in lines:
        t = _ts(line)
        if t is None or (since is not None and t < since) or (until is not None and t >= until):
            continue
        k = run_kind(line)
        out[k]["runs"] += 1
        out[k]["usd"] += float(line.get("cost_usd") or 0)
        if line.get("fallback") is True:
            r = line.get("route") if line.get("route") in fallback else "single"
            fallback[r] += 1  # an unknown route counts against the main account
    for k in KINDS:
        out[k]["usd"] = round(out[k]["usd"], 2)
    total = sum(out[k]["usd"] for k in KINDS)
    attributed = total - out["unattributed"]["usd"]
    chatter = out["inbox"]["usd"] + out["triage"]["usd"]
    out["total_usd"] = round(total, 2)
    out["inbox_share"] = round(chatter / attributed, 3) if attributed > 0 else None
    out["fallback"] = fallback
    return out


def repo_split(root, days=7, now=None):
    """cost_split of one tree's usage file over the last `days`; present False
    when the tree has no usage file (a tree that does not log is a finding)."""
    path = Path(root) / USAGE_REL
    if not path.is_file():
        return {"present": False}
    now = time.time() if now is None else now
    doc = cost_split(_lines(path), since=now - days * 86400, until=now + 1)
    doc["present"] = True
    return doc


# ---------------------------------------------------------------- v35 rollout claim

ENV_ROLLOUT_CLAIMS = "FLEET_ROLLOUT_CLAIMS_DIR"


def rollout_claims_dir(env=None):
    """v35 (KITROLL-RESPONDER-RACE, MAIN ruling 2026-12-03-rollout-mem-admit A2):
    the machine directory of nightly kit-rollout claims, OUTSIDE every tree:
    env FLEET_ROLLOUT_CLAIMS_DIR, else %LOCALAPPDATA%\\fleet\\rollout\\claims,
    else ~/.fleet/rollout/claims. One file per tree code, <CODE>.json =
    {"note", "version", "until"}, written by MAIN's kit_rollout only."""
    env = os.environ if env is None else env
    raw = str(env.get(ENV_ROLLOUT_CLAIMS, "") or "").strip()
    if raw:
        return Path(raw)
    lad = str(env.get("LOCALAPPDATA", "") or "").strip()
    base = Path(lad) if lad else Path.home() / ".fleet"
    return base / "fleet" / "rollout" / "claims" if lad else base / "rollout" / "claims"


def _note_stem(name):
    s = Path(str(name or "").strip()).name
    return s[:-3] if s.lower().endswith(".md") else s


def rollout_claim_live(code, note_name, now=None, base=None):
    """v35: True when the nightly rollout holds a live claim on `note_name` for
    tree `code`: <dir>/<CODE>.json names that note (its stem appears in the
    label, case ignored) and its "until" is still ahead. Any unreadable or
    malformed claim is NOT live (no claim = the pre-v35 behaviour)."""
    if not code or not note_name:
        return False
    d = Path(base) if base is not None else rollout_claims_dir()
    try:
        doc = json.loads((d / (str(code).upper() + ".json")).read_text(
            encoding="ascii", errors="replace"))
    except (OSError, ValueError):
        return False
    if not isinstance(doc, dict):
        return False
    until = doc.get("until")
    if not isinstance(until, (int, float)) or isinstance(until, bool):
        return False
    if (time.time() if now is None else now) >= until:
        return False
    stem = _note_stem(doc.get("note")).casefold()
    return len(stem) >= 8 and stem in str(note_name).casefold()


def main(argv=None):
    """`python fleet_inbox.py <root> [days]` prints the cost split (JSON);
    v27 `python fleet_inbox.py pending <root> [--inbox DIR --code CODE]` prints
    the pending ORDERs first, then (with --inbox and --code) the unseen notes."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["pending"]:
        rest = argv[1:]
        opts = {}
        for flag in ("--inbox", "--code"):
            if flag in rest:
                k = rest.index(flag)
                if k + 1 >= len(rest):
                    print(f"{flag} takes a value")
                    return 2
                opts[flag] = rest[k + 1]
                del rest[k:k + 2]
        root = rest[0] if rest else os.getcwd()
        if "--inbox" in opts and "--code" in opts:
            rows = session_start(root, opts["--inbox"], opts["--code"])
        else:
            rows = [{"note": d.get("note"), "cls": d.get("cls"), "sender": d.get("sender"),
                     "action": WORK, "pending": True, "queued": d.get("ts")}
                    for d in pending_work(root)]
        for line in session_start_lines(rows) or ["no pending orders"]:
            print(line)
        return 0
    r = argv[0] if argv else os.getcwd()
    print(json.dumps(repo_split(r, int(argv[1]) if len(argv) > 1 else 7), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
