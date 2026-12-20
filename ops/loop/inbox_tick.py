#!/usr/bin/env python
r"""RC's inbox, read on EVERY lane / loop fire (FLEET-KIT v8, FLEET-COMMON 14).

MAIN 2026-10-05 0310 ORDER (operator's standing order, relayed) and 0327 RULING.
The separate high-frequency responder (tools/inbox_responder_runner.py, the
RC-InboxResponder task) bypassed the kit's spawn helper, so the kit's
120-runs-per-24h cap could not count it, and it spent a hop budget of its own.
This module is the replacement: one cheap pass the lane launcher and the loop
controller run at the TOP of every fire, before any build work.

THE PASS (kit `fleet_inbox`, consumed, never edited):
  scan(root, inbox, "RC")         unseen notes, oldest mtime first (FLEET 7)
  SKIP  own / TERMINAL / no-reply  -> mark_seen, nothing else
  ACK   ACK-family / ANSWER / past the hop limit -> mark_seen: the mechanical
        ack is a ledger line, NEVER a note and never a spawn
  WORK  ORDER / FIX / RULING      -> kit enqueue_work queues the row in
        ops/loop/control/inbox_work.jsonl (never triaged, never damped), plus
        ONE "rc-provenance" companion line keyed by the same note + sha256; a
        MAIN note is checked against MAIN's committed outbox copy (kit
        verify_main) and the provenance says main-verified / main-unverified,
        so an unverified "order" never carries MAIN's authority
  TRIAGE anything else            -> ONE kit spawn, kind="triage",
        fleet_inbox.triage_spawn_kwargs(FLOORS_IN_HOOKS) (sonnet, effort low,
        non-bare: RC's floors live in hooks, kit v11 R1); parse_verdict()
        gives NOREPLY / ACK / ANSWER and the note is marked seen either way. A
        FAILED run (rc, error, is_error on its usage line) has no verdict: it is
        a summary error and the note stays unseen; after MAX_TRIAGE_FAILURES
        failed runs of that note it is held, unseen, and spends no further run
  ANSWER parts -> ONE batched note per destination (batch_note, HOP line), only
        when may_reply() holds, the sender is a counterparty, and
        OutboundCap(root).allow("ANSWER"); delivery is the pre-authorised
        channel-REPLY carve-out (CLAUDE.md halt boundary), re-hashed after the
        write. Anything not sent is HELD under ops/loop/control/inbox_held/.

BOUNDS, BECAUSE THIS RUNS INSIDE A FIRE. A triage spawn can take up to its kit
timeout (300 s). At most MAX_TRIAGE_PER_TICK (1) triage spawns run per fire;
further unclassifiable notes stay UNSEEN for the next fire. Free classification
has no bound - it is a file read. Two fires at once cannot both process one
note: the pass holds ops/loop/control/inbox_tick.lock (O_EXCL; a lock older
than LOCK_STALE_S is reclaimed), and a fire that finds it held skips the pass.
RM-691: the reclaim removes the stale lock only while it still holds the bytes
the fire read (rename aside, compare, delete or put back), and a fire drops
only the lock carrying its own claim (pid, ts and a random token), so two fires
breaking one stale lock cannot both hold it, nor delete each other's.

ARMING. Classification, acks and work rows are local ledger lines and always
run - the inbox may never wait for a human (0310 section 0). A SPAWN and an
outbound note need the ONE agreement record (0327 RULING): MAIN a counterparty
plus a MAIN outbox row for the sha256 check, every live participant in, no
retired code, an expiry, and NO hop budget of its own - the kit's 120 / 24 h
is the only budget. Without it triage is deferred (notes stay unseen) and the
summary says `armed: False`. ops/runtime/INBOX_RESPONDER_STOP is passed to the
kit as halt_file, so the existing responder stop flag still stops spawns.

THE OLD RECORD IS NOT READ HERE. tools/inbox_responder_runner.load_agreement
keeps its own (hop-budget) shape and refuses the v8 record (`malformed:
hop_budget`): that responder stays disarmed, which is the ruling's point.

NEVER FAILS A FIRE. `fire_step` swallows every fault into the summary's
`errors` and completes the checklist row; the lane still runs.

THE LIVE STATUS FILE (MAIN 2026-10-08 2246 ORDER section 7, FLEET-COMMON 10).
Every non-dry pass that takes the lock refreshes ops/loop/control/
inbox_status.json through the kit's own fleet_headless.write_status, even a
pass with nothing to do: "running" / "Checking Inbox" once the lock is held,
then "idle" / "Idle" (or "halted" / "Halted" while the STOP flag is present)
in the pass's finally, before the lock is dropped, with next_tick when the
caller names its cadence (`next_tick_s`; the CLI passes TICK_S, the
RC-InboxResponder task's 5-minute repeat). A dry pass writes nothing; a pass
that finds the lock held leaves the holder's status alone; a status-write
fault is a summary error, never a failed tick. Usage rows are the kit's: a
triage spawn goes through fleet_headless.spawn with kind="triage" and the
note name as its label, and a tick that spawns nothing logs no usage row.

THE WORK QUEUE (RM-685). The kit owns inbox_work.jsonl: enqueue_work writes
op "queued", mark_work_done op "done", pending_work reads only those two.
pending(root) = kit pending_work rows with "provenance" joined from the last
rc-provenance line of the same key ("unknown" if none); close(root, note,
outcome) marks every pending row of that note done; migrate_legacy(root)
converts pre-RM-685 rows. CLI: --pending, --done NOTE [--outcome TEXT],
--migrate-legacy (none of them runs a tick). An answering session or lane
closes a row when it answers or finishes an ORDER / FIX / RULING:
  python ops/loop/inbox_tick.py --done <note> --outcome "<answer note + sha>"
The kit has no lock, so the tick lock is the only serialisation for
inbox_work.jsonl (RM-689): --done / close() hold the SAME tick lock around
the pending_work read and the mark_work_done appends, waiting up to
CLOSE_WAIT_S (polled every LOCK_POLL_S) for a pass that holds it; still held
-> LockHeld, nothing written, CLI exit 3 (1 stays "no pending row"). --pending
is read-only and takes no lock; --migrate-legacy takes it and fails fast.

THE STANDARD DELIVERY OF A HAND-WRITTEN NOTE (RM-2118). An interactive session
or agent that authored a note sends it with
  python ops/loop/inbox_tick.py --send <scratch>/<stamp>-from-RC-<CLS>-to-<CODE>-<topic>.md
send_note(root, path) checks the name (destination and class come from it),
ASCII + LF bytes and OutboundCap(root).allow(cls), then delivers through the
SAME _make_deliver seam the tick uses (atomic write, re-hash, one
inbox_deliveries.jsonl row) and records the OutboundCap row. Never a one-off
script and never a hand-appended inbox_deliveries.jsonl line (s164 incident).

Stdlib only; importable as `ops.loop.inbox_tick` or by file path.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import importlib.util
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_KIT = _HERE.parent / "fleet_kit"


def _bind_kit(name: str):
    try:
        return importlib.import_module(f"ops.fleet_kit.{name}")
    except ImportError:
        pass
    modname = f"rc_fleet_kit_{name}"
    if modname in sys.modules:
        return sys.modules[modname]
    spec = importlib.util.spec_from_file_location(modname, _KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


# core/polled_json.py holds the repo's atomic-write contract (the ops/loop
# sibling-writer guard): plain import first, absolute-path bind as fallback.
# remove_if_holds is the shared compare-and-remove lock break (S144-Q-139),
# bound as `_remove_if`, the name ops/loop/loop_controller.py calls.
try:
    from core.polled_json import atomic_write_bytes as _atomic_write_bytes
    from core.polled_json import remove_if_holds as _remove_if
except ModuleNotFoundError:
    _pj_name = "rc_core_polled_json"
    if _pj_name in sys.modules:
        _pj = sys.modules[_pj_name]
    else:
        _pj_spec = importlib.util.spec_from_file_location(
            _pj_name, _HERE.parents[1] / "core" / "polled_json.py")
        _pj = importlib.util.module_from_spec(_pj_spec)
        sys.modules[_pj_name] = _pj
        _pj_spec.loader.exec_module(_pj)
    _atomic_write_bytes = _pj.atomic_write_bytes
    _remove_if = _pj.remove_if_holds

fleet_inbox = _bind_kit("fleet_inbox")
fleet_headless = _bind_kit("fleet_headless")

CODE = "RC"
MAIN = "MAIN"
INBOX_DIR = "moon_sync_inbox"
CONFIG_REL = Path("ops/moon_sync_repos.json")
AGREEMENT_REL = Path("ops/runtime/inbox_responder_agreement.json")
AGREEMENT_SCHEMA = "rc-inbox-agreement-v8"
STOP_REL = Path("ops/runtime/INBOX_RESPONDER_STOP")
WORK_REL = Path("ops/loop/control/inbox_work.jsonl")
LOCK_REL = Path("ops/loop/control/inbox_tick.lock")
LAST_REL = Path("ops/loop/control/inbox_tick_last.json")
HELD_REL = Path("ops/loop/control/inbox_held")
DELIVERIES_REL = Path("ops/loop/control/inbox_deliveries.jsonl")
MAX_TRIAGE_PER_TICK = 1
MAX_TRIAGE_FAILURES = 3
# The RC-InboxResponder task repeats every 5 minutes
# (ops/install_RC_InboxResponder.ps1); the CLI's idle status names that tick.
TICK_S = 300
# RC's commit floors live in hooks, so --bare would skip them (kit v11 ruling R1).
FLOORS_IN_HOOKS = True
LOCK_STALE_S = 900
# RM-689: close() / --done wait this long for a pass holding the tick lock
# (a triage spawn can hold it for minutes), polling every LOCK_POLL_S.
CLOSE_WAIT_S = 30.0
LOCK_POLL_S = 0.5
_BOM = b"\xef\xbb\xbf"
STEP_ID = "I1"
STEP_TASK = "Read the RC inbox (scan, classify, triage)"
PROVENANCE_OP = "rc-provenance"
_UNSET = object()


# ---- small helpers ---------------------------------------------------------

def _iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _write_at_end(path: Path, data: bytes) -> None:
    """Append `data`, first ending a half-written last line (S144-P-1373)."""
    with path.open("a+b") as fh:
        if fh.seek(0, 2):
            fh.seek(-1, 2)
            if fh.read(1) != b"\n":
                data = b"\n" + data
        fh.write(data)


def _end_torn_line(path: Path) -> None:
    """End a half-written last line, under the kit's ledger lock."""
    # close() needs it: the kit's own append does not check, so a done row would
    # join the half and the order would stay open (S144-P-1373). Queueing does
    # not: the kit's mark_seen writes the queued row again when it cannot be read.
    if path.exists():
        with fleet_inbox.ledger_lock(path):
            _write_at_end(path, b"")


def _append(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_at_end(path, (json.dumps(doc) + "\n").encode("ascii"))


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_bytes(path, text.encode("ascii"))


def _jsonl(path: Path) -> list:
    """Tolerant JSONL read: blank, non-JSON and non-dict lines are skipped."""
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        try:
            doc = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(doc, dict):
            out.append(doc)
    return out


def _parse_iso(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _naive(dt: datetime) -> datetime:
    return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt


# ---- configuration ---------------------------------------------------------

def load_roster(root) -> tuple[dict, set]:
    """(participants {code: inbox Path}, retired codes) from the gitignored
    per-host config. Absent / unreadable -> ({}, set()); codes never logged.
    utf-8-sig: a hand-saved (BOM) config is read, not dropped (S144-P-1285)."""
    try:
        data = json.loads((Path(root) / CONFIG_REL).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return {}, set()
    if not isinstance(data, dict):
        return {}, set()
    parts = {}
    for code, base in (data.get("participants") or {}).items():
        if isinstance(code, str) and isinstance(base, str):
            parts[code] = Path(base) / INBOX_DIR
    retired = data.get("retired") or {}
    return parts, {str(c) for c in retired}


# ---- the agreement (MAIN 0327 RULING) ---------------------------------------

def validate_agreement(record, *, participants, retired, now) -> tuple:
    """(record, "") when the ONE v8 record arms the tick, else (None, detail).
    Fails closed on every field."""
    if not isinstance(record, dict):
        return None, "malformed:json"
    if record.get("schema") != AGREEMENT_SCHEMA:
        return None, "malformed:schema"
    if "hop_budget" in record:
        return None, "malformed:own_hop_budget (the kit's 120 / 24 h is the only budget)"
    if record.get("budget") != "kit":
        return None, "malformed:budget"
    parties = record.get("counterparties")
    if not isinstance(parties, list) or not all(isinstance(p, str) for p in parties):
        return None, "malformed:counterparties"
    if any(p in retired for p in parties):
        return None, "malformed:counterparties_retired"
    if MAIN not in parties:
        return None, "malformed:main_missing"
    if any(p not in participants and p != MAIN for p in parties):
        return None, "malformed:counterparties_unmapped"
    if any(p not in parties for p in participants):
        return None, "malformed:participant_missing"
    main = record.get("main")
    if not isinstance(main, dict) or main.get("code") != MAIN or \
            not isinstance(main.get("outbox"), str) or not main["outbox"].strip():
        return None, "malformed:main_outbox"
    expires = _parse_iso(record.get("expires"))
    if expires is None:
        return None, "malformed:expires"
    if _naive(now) >= _naive(expires):
        return None, "expired"
    return record, ""


def load_agreement(root, *, participants, retired, now) -> tuple:
    path = Path(root) / AGREEMENT_REL
    if not path.exists():
        return None, "no_agreement"
    try:
        # utf-8-sig: a hand-saved (BOM) record is judged, not disarmed (S144-P-1285)
        record = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None, "malformed:json"
    return validate_agreement(record, participants=participants, retired=retired, now=now)


# ---- the lock --------------------------------------------------------------

def _take_lock(root: Path, clock=time.time) -> bytes | None:
    """Take the tick lock. Returns this fire's CLAIM (the exact bytes written;
    `_drop_lock` wants it back) or None when another fire holds it.

    RM-691: a lock older than LOCK_STALE_S is broken only through
    `_remove_if`, which removes the file only while it still holds the bytes
    this fire READ when it judged it stale. A fire that broke the same stale
    lock first and re-created it in between keeps its fresh lock."""
    lock = root / LOCK_REL
    lock.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                seen = lock.read_bytes()
            except OSError:
                continue  # gone (another fire dropped or broke it): retry O_EXCL
            try:
                ts = float(json.loads(seen.decode("ascii")).get("ts", 0))
            except (ValueError, TypeError, AttributeError, RecursionError):
                try:
                    ts = lock.stat().st_mtime
                except OSError:
                    ts = 0.0
            if clock() - ts < LOCK_STALE_S:
                return None
            if not _remove_if(lock, seen):
                return None  # changed since it was read: a live fire holds it
            continue
        # pid + ts + a random token: two takes in one process at one clock
        # value still write different claims, so a drop can tell them apart.
        claim = json.dumps({"pid": os.getpid(), "ts": clock(),
                            "tok": os.urandom(8).hex()}).encode("ascii")
        with os.fdopen(fd, "wb") as fh:
            fh.write(claim)
        return claim
    return None


def _drop_lock(root: Path, claim: bytes | None) -> None:
    """Release the tick lock only while it still carries this fire's claim
    (RM-691); a lock another fire took meanwhile is left alone."""
    if claim:
        _remove_if(root / LOCK_REL, claim)


class LockHeld(RuntimeError):
    """The tick lock stayed held by another fire for the whole bounded wait."""


def _wait_lock(root: Path, wait_s: float, sleep) -> bytes | None:
    """_take_lock, retried every LOCK_POLL_S until it succeeds or the summed
    poll intervals reach wait_s (deterministic under an injected sleep).
    Returns the claim, or None when the lock stayed held."""
    waited, budget = 0.0, max(0.0, float(wait_s))
    while True:
        claim = _take_lock(root)
        if claim:
            return claim
        if waited >= budget:
            return None
        step = min(LOCK_POLL_S, budget - waited)
        sleep(step)
        waited += step


# ---- default seams ---------------------------------------------------------

def _default_verify(note, outbox) -> bool:
    return bool(fleet_headless.verify_main(note, outbox))


def _make_deliver(root: Path, participants: dict, agreement):
    """Write ONE reply into the destination inbox (atomic), re-hash it, and
    ledger the delivery. Returns the reached count (1 / 0)."""
    def deliver(to, fname, body):
        dest = participants.get(to)
        if dest is None and to == MAIN and agreement:
            inbox = (agreement.get("main") or {}).get("inbox")
            dest = Path(inbox) if isinstance(inbox, str) and inbox.strip() else None
        if dest is None or not Path(dest).is_dir():
            return 0
        data = body.encode("ascii")
        target = Path(dest) / fname
        _atomic_write_bytes(target, data)
        want = hashlib.sha256(data).hexdigest()
        got = hashlib.sha256(target.read_bytes()).hexdigest()
        reached = 1 if got == want else 0
        _append(root / DELIVERIES_REL, {"ts": _iso_now(), "note": fname, "to": to,
                                        "sha256": want, "reached": f"{reached}/1"})
        return reached
    return deliver


# ---- the standard delivery of a hand-written note (RM-2118) -----------------

_SEND_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}-from-" + CODE
                        + r"-([A-Z]+)-to-([A-Z]+)-[A-Za-z0-9._-]+\.md$")


def _raw_agreement(root: Path):
    """The agreement record as written, read ONLY for MAIN's inbox path (a
    lookup, not an arming check: a channel reply is the operator's standing
    carve-out). None when absent or unreadable; a BOM record is read (S144-P-1285)."""
    try:
        data = json.loads((Path(root) / AGREEMENT_REL).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def send_note(root, path, *, participants=None, deliver=None) -> dict:
    """Deliver ONE authored note file. Raises ValueError on a bad name or
    non-ASCII / CRLF bytes (nothing written). Returns {"note", "to", "cls",
    "reached": "1/1" | "0/1", "sha256", "held"} - held is "outbound_cap" when
    the day's cap refused it, "" otherwise."""
    root, path = Path(root), Path(path)
    m = _SEND_NAME.match(path.name)
    if not m:
        raise ValueError(f"not an RC note name: {path.name}")
    cls, to = m.group(1), m.group(2)
    data = path.read_bytes()
    try:
        body = data.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name}: not ASCII") from exc
    if "\r" in body:
        raise ValueError(f"{path.name}: CR byte (LF only)")
    out = {"note": path.name, "to": to, "cls": cls, "reached": "0/1",
           "sha256": hashlib.sha256(data).hexdigest(), "held": ""}
    cap = fleet_inbox.OutboundCap(root)
    if not cap.allow(cls):
        out["held"] = "outbound_cap"
        return out
    if participants is None:
        participants, _retired = load_roster(root)
    send = deliver or _make_deliver(root, participants, _raw_agreement(root))
    reached = send(to, path.name, body)
    if reached:
        cap.record(path.name, cls, to)
        out["reached"] = "1/1"
    return out


# ---- the pass --------------------------------------------------------------

def _empty_summary(dry: bool) -> dict:
    return {"ts": _iso_now(), "unseen": 0, "skipped": 0, "acked": 0, "escalated": 0,
            "triaged": 0, "deferred": 0, "sent": 0, "held": 0, "pending": 0,
            "armed": False, "agreement": "", "locked": False, "dry": bool(dry),
            "work": [], "errors": []}


def _count_pending(root: Path, s: dict) -> None:
    """Open WORK rows after the pass (read-only); a fault is an error string."""
    try:
        s["pending"] = len(fleet_inbox.pending_work(root))
    except Exception as exc:  # noqa: BLE001 - the inbox pass never fails a fire
        s["errors"].append(f"pending: {type(exc).__name__}: {exc}"[:200])


def _write_status(root: Path, code: str, state: str, task: str, s: dict,
                  next_tick_s=None) -> None:
    """The live status file through the KIT's own writer (never reimplemented
    here). Never raises: a fault is one summary error string."""
    try:
        budget = fleet_headless.RunBudget(root / fleet_headless.BUDGET_REL)
        now = time.time()
        nt = None if next_tick_s is None else now + float(next_tick_s)
        fleet_headless.write_status(root, code, state, task, now, budget, next_tick=nt)
    except Exception as exc:  # noqa: BLE001 - a status fault never fails the tick
        s["errors"].append(f"status: {type(exc).__name__}: {exc}"[:200])


def _end_status(root: Path, code: str, s: dict, next_tick_s) -> None:
    if (root / STOP_REL).exists():
        _write_status(root, code, "halted", "Halted", s)
    else:
        _write_status(root, code, "idle", "Idle", s, next_tick_s)


def tick(root, *, inbox=None, code=CODE, agreement=_UNSET, participants=None,
         retired=None, spawn=None, spawn_kw=None, verify=None, deliver=None,
         now=None, dry=False, max_triage=MAX_TRIAGE_PER_TICK, emit=None,
         next_tick_s=None) -> dict:
    """One inbox pass. Returns the summary dict; raises only on a seam fault
    (fire_step catches that). `dry` classifies and writes nothing. A non-dry
    pass that holds the lock refreshes the live status file (module docstring,
    THE LIVE STATUS FILE); `next_tick_s` names the caller's cadence."""
    root = Path(root)
    inbox = root / INBOX_DIR if inbox is None else Path(inbox)
    emit = emit or (lambda _s: None)
    now = datetime.now() if now is None else now
    if participants is None or retired is None:
        p, r = load_roster(root)
        participants = p if participants is None else participants
        retired = r if retired is None else retired
    if agreement is _UNSET:
        agreement, detail = load_agreement(root, participants=participants,
                                           retired=retired, now=now)
    elif agreement is not None:
        agreement, detail = validate_agreement(agreement, participants=participants,
                                               retired=retired, now=now)
    else:
        detail = "no_agreement"
    s = _empty_summary(dry)
    s["armed"], s["agreement"] = agreement is not None, detail

    claim = None if dry else _take_lock(root)
    if not dry and not claim:
        s["locked"] = True
        return s
    try:
        if not dry:
            _write_status(root, code, "running", "Checking Inbox", s)
        rows = fleet_inbox.scan(root, inbox, code)
        s["unseen"] = len(rows)
        if dry:
            for path, d in rows:
                emit(f"inbox dry: {path.name} -> {d.action} ({d.reason})")
            _count_pending(root, s)
            return s
        _process(root, rows, s, code=code, agreement=agreement,
                 participants=participants, spawn=spawn, spawn_kw=spawn_kw or {},
                 verify=verify or _default_verify,
                 deliver=deliver or _make_deliver(root, participants, agreement),
                 max_triage=max_triage, emit=emit)
        _count_pending(root, s)
    finally:
        if not dry:
            _end_status(root, code, s, next_tick_s)
            _drop_lock(root, claim)
    return s


def _triage_failure(line) -> str | None:
    """Why this kit usage line is a failed run, or None. A failed run's result
    text is never a verdict (parse_verdict would call it ACK and close the note)."""
    if not isinstance(line, dict):
        return "no usage line"
    rc, error = line.get("rc"), line.get("error")
    if rc in (0, None) and not error and line.get("is_error") is not True:
        return None
    return " ".join(f"rc={rc} is_error={line.get('is_error')} {error or ''}".split())


def _failed_triages(root: Path, name: str) -> int:
    """Return the failed triage run count of this note, from the kit's usage rows.

    The current run is included: the kit writes its row before spawn returns. By
    name, so re-sent bytes under a name that already failed get one more try,
    not a fresh count."""
    return sum(1 for r in _jsonl(root / fleet_headless.USAGE_REL)
               if r.get("note") == name and r.get("kind") == "triage"
               and _triage_failure(r) is not None)


def _process(root, rows, s, *, code, agreement, participants, spawn, spawn_kw,
             verify, deliver, max_triage, emit):
    counterparties = set((agreement or {}).get("counterparties") or ())
    answers: dict = {}
    triaged = 0
    for path, d in rows:
        name = path.name
        if d.action == fleet_inbox.SKIP:
            fleet_inbox.mark_seen(root, path, d)
            s["skipped"] += 1
        elif d.action == fleet_inbox.ACK:
            fleet_inbox.mark_seen(root, path, d)
            s["acked"] += 1
        elif d.action == fleet_inbox.WORK:
            if d.sender == MAIN:
                outbox = ((agreement or {}).get("main") or {}).get("outbox")
                ok = bool(outbox) and bool(verify(path, outbox))
                prov = "main-verified" if ok else "main-unverified"
            else:
                prov = "sibling"
            # RM-685: the kit owns the row shape and has no room for an extra
            # key, so provenance rides on a companion line keyed by the same
            # (note, sha256); kit pending_work reads only op queued / done.
            row = fleet_inbox.enqueue_work(root, path, d)
            if row is not None:
                _append(root / WORK_REL, {"ts": row["ts"], "op": PROVENANCE_OP,
                                          "note": row["note"], "sha256": row["sha256"],
                                          "provenance": prov})
            fleet_inbox.mark_seen(root, path, d, verdict="ESCALATED")
            s["escalated"] += 1
            s["work"].append(name)
            emit(f"inbox: {d.cls} {name} escalated ({prov})")
        else:
            if agreement is None or triaged >= max_triage:
                s["deferred"] += 1
                continue
            # A note that keeps failing stops spending runs, and stays UNSEEN:
            # a rate limit is the usual failure, so closing it here would lose a
            # note nobody read. rc_facts keeps naming it for an attended session.
            if _failed_triages(root, name) >= MAX_TRIAGE_FAILURES:
                s["errors"].append(f"{name}: triage held after "
                                   f"{MAX_TRIAGE_FAILURES} failed runs, unread"[:200])
                s["deferred"] += 1
                continue
            try:
                body = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                s["errors"].append(f"{name}: unreadable ({type(exc).__name__})")
                s["deferred"] += 1
                continue
            kw = dict(fleet_inbox.triage_spawn_kwargs(FLOORS_IN_HOOKS))
            kw.update(spawn_kw)
            kw.setdefault("halt_file", str(root / STOP_REL))
            do_spawn = spawn or fleet_headless.spawn
            triaged += 1
            try:
                line = do_spawn(root, code, fleet_inbox.triage_prompt(name, body),
                                note=name, kind="triage", **kw)
            except fleet_headless.Refused as exc:
                s["errors"].append(f"{name}: triage refused: {exc}"[:200])
                s["deferred"] += 1
                continue
            why = _triage_failure(line)
            if why is not None:
                s["errors"].append(f"{name}: triage failed: {why}"[:200])
                s["deferred"] += 1
                continue
            verdict, text = fleet_inbox.parse_verdict(line.get("result"))
            fleet_inbox.mark_seen(root, path, d, verdict=verdict)
            s["triaged"] += 1
            if verdict == "ANSWER":
                if d.sender in counterparties and d.sender != code and \
                        fleet_inbox.may_reply(d.cls, d.hop):
                    answers.setdefault(d.sender, []).append((name, text, d.hop))
                else:
                    _hold(root, f"{name}.answer.txt", text)
                    s["held"] += 1
    _send(root, answers, s, code=code, deliver=deliver, emit=emit)


def _hold(root: Path, fname: str, text: str) -> None:
    _atomic_text(root / HELD_REL / fname,
                 (text or "").encode("ascii", "replace").decode("ascii") + "\n")


def _send(root, answers, s, *, code, deliver, emit):
    cap = fleet_inbox.OutboundCap(root)
    for to, parts in sorted(answers.items()):
        pairs = [(n, t) for n, t, _h in parts]
        if not cap.allow("ANSWER"):
            for n, t in pairs:
                _hold(root, f"{n}.answer.txt", t)
            s["held"] += len(pairs)
            continue
        hop_n = fleet_inbox.next_hop(max(h for _n, _t, h in parts))
        fname, body, _names = fleet_inbox.batch_note(code, to, pairs, hop_n=hop_n)
        try:
            reached = deliver(to, fname, body)
        except (OSError, UnicodeError) as exc:
            s["errors"].append(f"deliver {to}: {type(exc).__name__}")
            reached = 0
        if reached:
            cap.record(fname, "ANSWER", to, parts=len(pairs))
            s["sent"] += 1
            emit(f"inbox: answered {len(pairs)} note(s) to {to} in {fname}")
        else:
            _hold(root, fname, body)
            s["held"] += len(pairs)


# ---- the work queue (RM-685) -------------------------------------------------

def pending(root) -> list[dict]:
    """Kit pending_work rows (copies), oldest first, each with "provenance"
    joined from the LAST rc-provenance line of the same (note, sha256);
    "unknown" when there is none. A row without "op" is a pre-RM-685 legacy
    row: the kit reader ignores it, so it is not open work until
    migrate_legacy converts it."""
    root = Path(root)
    prov = {}
    for d in _jsonl(root / WORK_REL):
        if d.get("op") == PROVENANCE_OP:
            prov[(d.get("note"), d.get("sha256"))] = d.get("provenance")
    out = []
    for row in fleet_inbox.pending_work(root):
        doc = dict(row)
        doc["provenance"] = prov.get((row.get("note"), row.get("sha256"))) or "unknown"
        out.append(doc)
    return out


def close(root, note, outcome="done", clock=time.time, *, wait_s=CLOSE_WAIT_S,
          sleep=time.sleep) -> list[dict]:
    """Close every pending row of `note` (matched by basename) through kit
    mark_work_done. Returns the done docs; [] and nothing written when no
    pending row matched (an empty note name returns [] without the lock).
    RM-689: the pending_work read and the mark_work_done appends run under
    the SAME tick lock a pass holds (released in a finally), so --done cannot
    interleave with a scheduled tick's enqueue_work + rc-provenance lines. A
    held lock is polled every LOCK_POLL_S for up to wait_s; still held ->
    LockHeld and nothing written. `clock` stamps the done lines only."""
    root = Path(root)
    name = Path(str(note or "")).name
    if not name:
        return []
    claim = _wait_lock(root, wait_s, sleep)
    if not claim:
        raise LockHeld(f"{LOCK_REL.as_posix()} held by another fire for {wait_s} s")
    try:
        _end_torn_line(root / WORK_REL)
        return [fleet_inbox.mark_work_done(root, row, outcome=outcome, clock=clock)
                for row in fleet_inbox.pending_work(root) if row.get("note") == name]
    finally:
        _drop_lock(root, claim)


def _note_sha(inbox: Path, note):
    if not isinstance(note, str) or not note:
        return None
    p = inbox / Path(note).name
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    except OSError:
        return None


def _decode_line(chunk: bytes):
    """The line as text with EVERY leading UTF-8 BOM dropped (PowerShell 5.1
    writes one, RM-689; a re-encoded line can carry two, RM-690: a BOM is never
    row content, so a second one left in front made json.loads raise and the
    legacy row was kept silently); a BOM after other text stays. None when the
    bytes are not valid UTF-8."""
    while chunk.startswith(_BOM):
        chunk = chunk[len(_BOM):]
    try:
        return chunk.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _legacy_doc(text: str):
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if isinstance(doc, dict) and "op" not in doc and "state" in doc:
        return doc
    return None


def _kit_lines(doc: dict, sha) -> list:
    note, ts, state = doc.get("note"), doc.get("ts"), doc.get("state")
    if state == "open":
        lines = [{"ts": ts, "op": "queued", "note": note, "sha256": sha,
                  "cls": doc.get("cls"), "sender": doc.get("sender"),
                  "hop": doc.get("hop")}]
        if "provenance" in doc:
            lines.append({"ts": ts, "op": PROVENANCE_OP, "note": note, "sha256": sha,
                          "provenance": doc["provenance"]})
        return lines
    outcome = doc.get("outcome")
    outcome = str(state if outcome is None else outcome)
    if "by" in doc:
        outcome += f" [by {doc['by']}]"
    return [{"ts": ts, "op": "done", "note": note, "sha256": sha, "outcome": outcome}]


def migrate_legacy(root, *, inbox=None) -> dict:
    """One-off converter for pre-RM-685 rows (the v8 tick shape: "state", no
    "op"). Stated rule: a row without "op" is legacy; the kit reader ignores
    it, so it is not open work until this converts it. Each legacy line is
    replaced IN PLACE: state "open" -> a kit queued line (+ an rc-provenance
    line when it carried provenance); any other state -> a kit done line, the
    outcome kept whole plus " [by <by>]". sha256 = the note's bytes in the
    inbox, None when the note is gone. Every other line stays byte-for-byte.
    RM-689: a line led by a UTF-8 BOM converts exactly like the same line
    without it (the BOM is not carried into the kit lines; RM-690: any number
    of leading BOMs, not just one); a line that is
    not valid UTF-8 is kept byte-for-byte and its 1-based number listed in
    "undecodable" (always present, [] when none). Holds the tick lock (held
    -> {"locked": True, "legacy": 0, "undecodable": []}, nothing written);
    with no legacy row nothing is written; otherwise backs the original up
    beside the file, then rewrites it atomically. Idempotent: a second run
    finds no legacy row."""
    root = Path(root)
    inbox = root / INBOX_DIR if inbox is None else Path(inbox)
    claim = _take_lock(root)
    if not claim:
        return {"locked": True, "legacy": 0, "undecodable": []}
    try:
        return _migrate(root / WORK_REL, inbox)
    finally:
        _drop_lock(root, claim)


def _migrate(path: Path, inbox: Path) -> dict:
    res = {"locked": False, "legacy": 0, "queued": 0, "done": 0, "backup": None,
           "undecodable": []}
    try:
        raw = path.read_bytes()
    except OSError:
        return res
    shas: dict = {}
    out = []
    for lineno, chunk in enumerate(raw.splitlines(keepends=True), 1):
        text = _decode_line(chunk)
        if text is None:
            res["undecodable"].append(lineno)
            out.append(chunk)
            continue
        doc = _legacy_doc(text)
        if doc is None:
            out.append(chunk)
            continue
        res["legacy"] += 1
        note = doc.get("note")
        if note not in shas:
            shas[note] = _note_sha(inbox, note)
        lines = _kit_lines(doc, shas[note])
        res["queued" if lines[0]["op"] == "queued" else "done"] += 1
        out.extend((json.dumps(d) + "\n").encode("ascii") for d in lines)
    if not res["legacy"]:
        return res
    data = b"".join(out)
    if not data.endswith(b"\n"):
        data += b"\n"
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    backup = path.with_name(f"{path.name}.pre-rm685-{stamp}.bak")
    n = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.pre-rm685-{stamp}-{n}.bak")
        n += 1
    _atomic_write_bytes(backup, raw)
    _atomic_write_bytes(path, data)
    res["backup"] = str(backup)
    return res


# ---- the fire's checklist step (FLEET-COMMON 13 d) --------------------------

def summary_line(s: dict) -> str:
    if s.get("locked"):
        return "inbox: pass held by another fire, skipped"
    bits = [f"inbox: {s.get('unseen', 0)} unseen"]
    for k in ("skipped", "acked", "escalated", "triaged", "deferred", "sent", "held"):
        if s.get(k):
            bits.append(f"{s[k]} {k}")
    if s.get("pending"):
        bits.append(f"{s['pending']} work pending")
    if not s.get("armed"):
        bits.append("spawns disarmed")
    if s.get("dry"):
        bits.append("dry")
    if s.get("errors"):
        bits.append(f"{len(s['errors'])} error(s)")
    return ", ".join(bits)


def fire_step(prog, *, step_id=STEP_ID, root=None, tick=None, **kw) -> dict:
    """Run the pass as the fire's `step_id` checklist row. NEVER raises."""
    run = tick if tick is not None else globals()["tick"]
    root = Path(root) if root is not None else Path(prog.root)
    try:
        prog.set_state(step_id, "reading inbox", 30, step=f"{step_id} reading inbox")
    except Exception:  # noqa: BLE001 - progress never fails a fire
        pass
    try:
        s = run(root, **kw)
    except Exception as exc:  # noqa: BLE001 - the inbox pass never fails a fire
        s = _empty_summary(kw.get("dry", False))
        s["errors"].append(f"{type(exc).__name__}: {exc}"[:200])
    with contextlib.suppress(OSError, TypeError, ValueError):
        _atomic_text(root / LAST_REL, json.dumps(s, sort_keys=True) + "\n")
    try:
        prog.complete(step_id, step=f"{step_id} {summary_line(s)}")
    except Exception:  # noqa: BLE001
        pass
    return s


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="One RC inbox pass (FLEET-COMMON 14).")
    ap.add_argument("--root", default=None, help="main checkout (default: this tree's)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry", action="store_true", help="classify only, write nothing")
    mode.add_argument("--pending", action="store_true",
                      help="print each open WORK row as one JSON line (no tick)")
    mode.add_argument("--done", metavar="NOTE", default=None,
                      help="close the open WORK row(s) of NOTE (no tick)")
    mode.add_argument("--migrate-legacy", action="store_true",
                      help="convert pre-RM-685 state rows in place (no tick)")
    mode.add_argument("--send", metavar="NOTE_FILE", default=None,
                      help="deliver ONE authored note (RM-2118 standard path; no tick)")
    ap.add_argument("--outcome", default="done", help="outcome text for --done")
    args = ap.parse_args(argv)
    if args.root:
        root = Path(args.root)
    else:
        root = _bind_kit("fleet_lanes").main_tree(_HERE.parents[1])
    if args.pending:
        for row in pending(root):
            print(json.dumps(row, sort_keys=True))
        return 0
    if args.send is not None:
        try:
            res = send_note(root, args.send)
        except (OSError, ValueError) as exc:
            print(f"inbox_tick: --send refused: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(res, sort_keys=True))
        return 0 if res["reached"] == "1/1" else 1
    if args.done is not None:
        try:
            done = close(root, args.done, outcome=args.outcome)
        except LockHeld:
            print("inbox_tick: pass held by another fire, --done not applied; retry",
                  file=sys.stderr)
            return 3
        if not done:
            print(f"inbox_tick: no pending WORK row for {Path(args.done).name}",
                  file=sys.stderr)
            return 1
        for doc in done:
            print(json.dumps(doc, sort_keys=True))
        return 0
    if args.migrate_legacy:
        res = migrate_legacy(root)
        print(json.dumps(res, sort_keys=True))
        bad = res.get("undecodable") or []
        if bad:
            print(f"inbox_tick: {len(bad)} undecodable line(s) kept byte-for-byte: "
                  f"{', '.join(str(n) for n in bad)}", file=sys.stderr)
        return 1 if res.get("locked") else 0
    s = tick(root, dry=args.dry, emit=print, next_tick_s=TICK_S)
    if not args.dry:
        # Item F: the RC-InboxResponder task runs this CLI under pythonw (no
        # stdout), so the summary file is a scheduled fire's only read-back.
        with contextlib.suppress(OSError, TypeError, ValueError):
            _atomic_text(root / LAST_REL, json.dumps(s, sort_keys=True) + "\n")
    print(json.dumps(s, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
