"""The inbox responder's cycle: one funnel, twenty-six gates, one row.

No test creates a process through `real_spawner`. `main` defaults `spawner` to
`real_spawner` only when `RC_RESPONDER_REAL_SPAWN=1` is in its environment and
otherwise raises `RealSpawnDisabled` before any subprocess exists; the CI suite
never sets that variable; the `__main__` block is the only code that sets it,
so the operator's interactive `--dry-cycle` and the task's `--cycle` are the
only paths that spawn by default.

ONE FUNNEL. Every cycle of `run_once` leaves exactly one START line, one END
line and one metrics row carrying the same `cycle_id`, written by the single
`_finish` call site in the `finally`, including cycles that raise inside a
gate. A prelude failure in `main` - before `run_once` exists to fail - leaves
the same triple through `main`'s own fixed-shape writer `prelude_row`, never
through `_finish` and never through `fallback_row`, whose `metrics-invalid`
detail and `row_replaced` state would describe a cycle that never started.

ONE CALL SITE PER GATE. Each gate is exactly one `# GATE:<tag>` line here.
Nothing else in the responder calls those functions, and no helper guards
itself: a helper that checks its own precondition is not a guard the runner is
SHOWN to call, and a mutation of it reddens nothing at the call site.

NO AMBIENT STATE. `run_once` reads no `__file__`, no `os.environ` and no PATH.
`log_root`, `parent_env` and the pre-resolved `config.claude_exe` /
`config.git_exe` all arrive as arguments; `main` is what resolves them.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.jsonl_append import append_lines
from core.polled_json import _replace_with_retry, atomic_write_bytes
from ops.loop import fleet_route, slots, winmutex
from tools.inbox_responder import (
    Cycle,
    _sender_code,
    answered_record_unreadable,
    is_stopped,
    pending_notes,
    record_responded,
    responder_state_path,
    validate_proposal,
)
from tools.inbox_responder_exec import (
    GRAMMAR_A5,
    GRAMMAR_LATENCY_ONLY,
    MEASURE_ENV_EXTRA,
    assemble_body,
    default_measure_runner,
    filter_body,
    harden_measure_argv,
    precheck_measure,
    scrub_output,
    scrub_text,
)
from tools.inbox_responder_export import ExportFailed, ensure_export
from tools.inbox_responder_procs import KillBudget, popen_capture
from tools.inbox_responder_prompt import (
    PROPOSAL_SCHEMA,
    SYSTEM_PROMPT,
    NonceCollision,
    build_envelope,
)
from tools.inbox_responder_spawn import (
    RealSpawnDisabled,
    Spawner,
    build_request,
    child_env,
    resolve_claude_exe,
    spawn_ok,
)
from tools.inbox_responder_spawn import real_spawner
from tools.rc_facts import _FIELD_MAX, _LOG_KEEP, _append_atomic, _inbox_entries
from tools.sibling_name_sweep import resolve_config_path

# ---------------------------------------------------------------------------
# Constants. Each assigned exactly ONCE at module level: the summed-timeout arm
# in tests/test_inbox_responder_task.py derives the task execution time limit
# from these names by census, across this file and the procs module.
# ---------------------------------------------------------------------------

MODEL = "claude-sonnet-4-5"
# MEASURED 2026-09-08, not guessed. The spec listed 12 under UNMEASURED with
# the note that exhaustion surfaces as a non-`completed` terminal_reason, and it
# did: two live cycles on the same counterparty note (16:02 and 16:42) both
# terminated `spawn-failed / exit:1`, and a hand reproduction of the identical
# spawn exited 1 with `stop_reason: tool_use` - the session was still mid
# tool-use when it ran out of turns. A second reproduction of the SAME note
# completed with `num_turns: 10` against the limit of 12, so the margin was two
# turns for a session that Reads and Greps a 650 MB export. Raised to 30 so the
# TIMEOUT is the binding bound rather than the turn count: turn exhaustion
# wastes the whole spawn AND counts an attempt against the note, while
# `SPAWN_TIMEOUT_S` already bounds cost and is unchanged, so no section 11
# figure moves. NOTE the exit:1 cause is inferred from `stop_reason` plus the
# turn margin, not from a captured `subtype` - a non-zero exit short-circuits
# `spawn_ok` before parsing, so the held `spawn.json` carries `parsed: null`.
MAX_TURNS = 30

SLOT_TIMEOUT_S = 20
# MEASURED 2026-09-08, not guessed. The spec listed 120 under UNMEASURED, and
# the first dry cycle terminated `spawn-failed / timeout` on it: the spawn cwd
# is a 618 MB tracked-only export and the session Reads and Greps it under
# MAX_TURNS. 240 keeps every section 11 bound: the worst-case cycle sums to 500
# and the two-process export case to 560, both under TASK_ETL_S 600, and the
# refuted per-call-kill sum still exceeds it. tests/test_inbox_responder_task.py
# re-derives all three from these names, so a further raise reddens there first.
SPAWN_TIMEOUT_S = 240
EXPORT_TIMEOUT_S = 60
EXPORT_MAX_BYTES = 2 * 1024 * 1024 * 1024
MEASURE_TIMEOUT_S = 15
PRECHECK_TIMEOUT_S = 5
# Also defined in tools/inbox_responder_exec.py, which is what enforces it. It
# is restated here because the timeout census reads the RUNNER's names, and an
# arm pins the two values equal so they cannot drift apart.
PRECHECK_CALLS_PER_MEASURE = 2
MAX_MEASURES = 4
SLACK_S = 20
TASK_ETL_S = 600
POLL_INTERVAL_S = 300

MAX_SPAWN_ATTEMPTS = 3

# Section 13 dry-cycle report only. Deliberately NOT part of the summed-timeout
# census above: the report runs on the INTERACTIVE `--dry-cycle` path, after the
# cycle has already terminated, and never inside the scheduled task, so it can
# add nothing to the worst-case cycle the task ExecutionTimeLimit bounds.
PINNED_CLI_VERSION = "2.1.251"
DRY_REPORT_PROC_TIMEOUT_S = 60
DRY_REPORT_ELIDE_OVER = 120
# The budget-vocabulary rule RSC's parser relies on: `hop` never appears in a body.
HOP_WORD_RE = re.compile(r"\bhop\b")

# RM-386. Both caps were raised on 2026-09-08, and the TOPIC group is the one
# that was binding. MEASURED across all five participant inboxes (RC, LW, RSC,
# CS, LL), deduplicated by name: 207 unique real notes, of which 33 (15.9
# percent) failed NOTE_NAME_RE and ALL 33 of those failed on the topic group
# ALONE, while only 11 exceeded the old NOTE_NAME_MAX of 120. Observed topic
# length max 108, p99 102; observed total name length max 136; character-class
# violations 0; sender-code-length violations 0. Raising NOTE_NAME_MAX by
# itself would therefore have fixed ZERO of the over-length names, because the
# `{1,80}` topic group rejected them first, in the same `or` and before the
# length cap could matter.
#
# Headroom: 160 is about 48 percent above the observed topic max of 108, and
# 200 is about 47 percent above the observed name max of 136. The fixed prefix
# `YYYY-MM-DD-HHMM-from-XXX-` is 25 characters, so 25 + 160 + 3 = 188 <= 200,
# which keeps NOTE_NAME_MAX the OUTER bound rather than a second, conflicting
# one - the grammar refuses before the length cap ever can.
#
# Windows path safety: the longest participant inbox path is 35 characters, so
# 35 + 200 = 235 < 260 MAX_PATH. The note name is NEVER a path component
# anywhere else - it reaches the stdin header, the answered record and a log
# field, each via `safe_name` before gate 6.
#
# The character class, the sender-code group and the date/time prefix are
# DELIBERATELY unchanged: zero notes in the census failed on any of them, so
# widening them would be unmeasured.
NOTE_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}-from-[A-Z]{2,4}-[A-Za-z0-9._-]{1,160}\.md$")
NOTE_NAME_MAX = 200
NOTE_MAX_BYTES = 1024 * 1024
# The topic group's own bound, restated as a name so the variant table can
# COMPOSE its longest legal name instead of a test hardcoding one. It is the
# `{1,160}` in every pattern below, and the arm that proves 160 admits and 161
# refuses is what keeps this name honest against the literal.
NOTE_TOPIC_MAX = 160

# ---------------------------------------------------------------------------
# Gate 6's name grammar, as a TABLE rather than a lone regex
# ---------------------------------------------------------------------------
#
# `docs/CHANNEL.md` section 6 carries a filename-grammar table naming each
# observed variant, a synthetic example, and what RC's gate 6 does with it.
# Before this table existed, that doc recorded RC's dispositions in prose while
# gate 6 carried one regex, and the two could drift with nothing to say so.
#
# Every disposition here is EXACTLY what the doc records today, and that is not
# a placeholder: those bytes are byte-identical in every CARRIER repository, so
# flipping a cell to ADMIT changes what every carrier has pinned and is a joint
# re-pin at the next CHANNEL_VERSION, not a unilateral widening. (The doc's
# table gained an SS column at CHANNEL_VERSION 2 reading UNMEASURED throughout;
# SS is a roster PARTICIPANT and not a carrier, and no responder column here
# changed.) What the table buys
# is that the flip becomes a one-cell edit under a guard
# (`tests/test_responder_grammar_table.py`, which parses the doc's own table and
# compares it cell for cell) instead of a regex rewrite beside a doc that
# silently disagrees.
#
# ORDER IS THE SEMANTICS: the verdict is the FIRST matching row's disposition,
# so PRIMARY leads. The other patterns are disjoint from it anyway - Variant A
# has no HHMM group, Variant B leads with the code, Variant C is not `.md` -
# which is why this table is behaviour-identical to the single `NOTE_NAME_RE`
# test it replaces, proven over a corpus rather than asserted.
#
# Variant D, a DIRECTORY dropped beside the notes, is deliberately absent: it
# has no note name, so it is not a row in the doc's table either. `note_shape_ok`
# refuses it further down as `note-shape:not-a-file`.
GRAMMAR_ADMIT = "ADMIT"
GRAMMAR_REFUSE = "REFUSE"

VARIANT_A_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-from-[A-Z]{2,4}-[A-Za-z0-9._-]{1,160}\.md$")
VARIANT_B_RE = re.compile(r"^from-[A-Z]{2,4}-\d{4}-\d{2}-\d{2}-\d{4}-[A-Za-z0-9._-]{1,160}\.md$")
VARIANT_C_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}-from-[A-Z]{2,4}-[A-Za-z0-9._-]{1,160}\.txt$")


@dataclass(frozen=True)
class NameVariant:
    """One row of the grammar table: shape, example, matcher, disposition.

    `template` carries the longest-code form with a `{topic}` hole, so the
    composed-length property can be re-derived per row rather than restated.
    """

    shape: str
    example: str
    pattern: Any
    disposition: str
    template: str

    def longest_name(self, topic_len: int = NOTE_TOPIC_MAX) -> str:
        return self.template.format(topic="t" * topic_len)


NAME_GRAMMAR_TABLE = (
    NameVariant(
        shape="PRIMARY",
        example="2026-09-15-0930-from-RC-FYI-example-topic.md",
        pattern=NOTE_NAME_RE,
        disposition=GRAMMAR_ADMIT,
        template="2026-09-15-0930-from-ABCD-{topic}.md",
    ),
    NameVariant(
        shape="Variant A",
        example="2026-09-15-from-RC-FYI-example-topic.md",
        pattern=VARIANT_A_RE,
        disposition=GRAMMAR_REFUSE,
        template="2026-09-15-from-ABCD-{topic}.md",
    ),
    NameVariant(
        shape="Variant B",
        example="from-RC-2026-09-15-0930-FYI-example-topic.md",
        pattern=VARIANT_B_RE,
        disposition=GRAMMAR_REFUSE,
        template="from-ABCD-2026-09-15-0930-{topic}.md",
    ),
    NameVariant(
        shape="Variant C",
        example="2026-09-15-0930-from-RC-FYI-example-topic.txt",
        pattern=VARIANT_C_RE,
        disposition=GRAMMAR_REFUSE,
        template="2026-09-15-0930-from-ABCD-{topic}.txt",
    ),
)
ROW_NOTE_RE = re.compile(r"^[A-Za-z0-9._?-]{1,80}$")
CYCLE_ID_RE = re.compile(r"^\d{8}T\d{6}-\d+-[0-9a-f]{6}$")
# The one detail carrying `exhaust` that a non-exhausted row may hold: gate
# 11's own exception tag, `exception:<gate-tag>:<cls>`, which names WHERE the
# runner raised and never claims the cycle was exhausted. Anchored on both
# ends so nothing may be appended to it - see `metrics_row_ok`.
EXHAUSTED_GATE_TAG_RE = re.compile(r"^exception:exhausted:[A-Za-z_][A-Za-z0-9_]*$")
PARTICIPANT_CODE_RE = re.compile(r"^[A-Z]{2,4}$")

LABEL_A5_TEMPLATE = (
    "RC-authored deliveries under agreement {agreement_id}, ONE SIDE of the exchange; "
    "a LOWER BOUND on the channel's hops-to-quiescence under measurement-only grammar (A5); "
    "channel figure = this plus the counterparty's own count"
)
LABEL_LATENCY_ONLY = (
    "LATENCY-ONLY grammar: M1 not measured; hops omitted, not zero; M2 is the only figure"
)
LABEL_NOT_ESTABLISHED = (
    "grammar not established this cycle (agreement not loaded, absent, malformed, expired, "
    "or row replaced); not a trial-grammar row"
)

# ---------------------------------------------------------------------------
# The bounce: what the sender sees when RC does not deliver
# ---------------------------------------------------------------------------
#
# RC has three ways to say nothing - a note refused at input, a proposal that
# came back empty, and a note never seen at all - and the counterparty cannot
# tell any of them from being ignored. The bounce closes the first two.
#
# It is NOT a note and NOT a reply. The name below fails `NOTE_NAME_RE` on
# every clause (no date prefix, no `-from-<CODE>-` segment, a `.txt` suffix)
# and fails the counterparty's own admission test, which requires a name
# ending `.md` AND a parseable sender code. Their watcher therefore reports it
# to the human as a loose file, which is exactly the visibility wanted, and
# NEITHER responder can ever admit it as input - so a bounce cannot answer a
# bounce. That property is structural, not a rule both ends must remember.
#
# It is not counted anywhere a reply is counted: no deliveries entry, no M2, no
# M5, no `budget_consumed`, no `m1.hops`. Under RC's published definition
# `budget_consumed` counts delivery ATTEMPTS, and spending a hop on a template
# file that cannot be answered would redefine a published counter. Its own
# allowance is ONE per note per agreement, kept in `BOUNCES_NAME`, which is
# what bounds the repeat-refusal cost.
BOUNCE_PREFIX = "BOUNCE-"
BOUNCE_SUFFIX = ".txt"
BOUNCE_TERMINATIONS = frozenset({"exhausted", "refused"})
BOUNCE_HEADLINE = "RC-RESPONDER BOUNCE - this is not a note and not a reply"
BOUNCE_CLOSING = (
    "RC did not deliver a reply to the note named above and will not act further\n"
    "on it. This file is written entirely by RC's runner from a fixed template: it\n"
    "carries no model output and no free text of any kind. Its name deliberately\n"
    "fails the note grammar on both sides, so no responder can read it and no\n"
    "reply to it will ever be seen. A human should look.\n"
)

M1_BASIS = "delivered entries only; the budget counter may exceed this"
M2_LABEL = (
    "note mtime on RC disk to reply write mtime, same host clock, includes up to one poll interval"
)
M3_COST_BASIS = "CLI total_cost_usd under Max login, notional"
NOTE_ARRIVAL_BASIS = "mtime per settled ordering rule"

# The details on which m3 is legitimately null: nothing parsed, because nothing
# was spawned or nothing came back that could parse.
M3_NULL_DETAILS = frozenset(
    {"slot-timeout", "attempt-cap", "binary-not-found", "timeout", "bad-json",
     "stdout-oversize", "nonce-collision"}
)

ACTION_KINDS = frozenset({"measure", "suite", "vendor", "pin", "reply"})
ROW_KINDS = ACTION_KINDS | {"other"}
TERMINATIONS = frozenset(
    {"disarmed", "window", "empty", "budget", "spawn-failed", "exhausted", "refused",
     "delivered", "runner-failed"}
)
REFUSED_STAGES = frozenset({"input", "validator", "filter", "destination"})
AGREEMENT_STATES = frozenset(
    {"not_loaded", "absent", "malformed", "expired", "ok", "row_replaced"}
)

INVOCATION_LOG_KEEP = 4000
# RM-388. The metrics ledger is NOT the invocation log and must not be trimmed
# like one. A dropped `start`/`end` pair costs nothing the row does not also
# carry; a dropped ROW deletes M1, M2, M3, M4 and M5 for that cycle, which are
# the measurements the whole trial exists to produce, and `trial_rows` quotes
# them into an arming note. So the ledger ROTATES: rows move to a dated
# archive beside it and none is ever discarded. The trigger is BYTES, read
# with one `stat`, so an unrotated cycle does no work at all.
METRICS_ROTATE_BYTES = 2_000_000
# Carried forward on every rotation, on top of the live agreement's own rows:
# enough recent history that the live file still reads as a log to a human.
METRICS_CARRY_ROWS = 200
STOP_FLAG_NAME = "INBOX_RESPONDER_STOP"
DRY_FLAG_NAME = "INBOX_RESPONDER_DRY"
AGREEMENT_NAME = "inbox_responder_agreement.json"
ATTEMPTS_NAME = "inbox_responder_attempts.json"
BOUNCES_NAME = "inbox_responder_bounces.json"
# RM-386 second half. A refused or exhausted note is HELD, not answered: the
# answered record means "this note has been replied to", and a refusal is
# precisely the case where it has not. Recording one there made the record
# assert something false AND made it permanent - RC's 15:02:43 refusal had to
# be deleted from it by hand before the widened caps could re-cycle the note.
# The hold pays that ruling's disclosed cost (RSC measured 288 held
# directories a day for one unpassable note, plus head-of-line starvation a
# sibling can arrange deliberately) with the shape gate 4b already uses for
# the spawn-attempt cap: pending, unanswered, loud in every row via
# `notes_held`, and cleared by deleting one entry.
HELD_NOTES_NAME = "inbox_responder_held_notes.json"
# FLEET-KIT-v1: notes the kit's `should_skip` says never to spawn on (own notes,
# TERMINAL / no-reply), marked seen. Separate from the answered record on
# purpose: nothing was replied to.
SKIPPED_NAME = "inbox_responder_skipped.json"
DELIVERIES_NAME = "inbox_responder_deliveries.jsonl"
METRICS_NAME = "responder_metrics.jsonl"
INVOCATIONS_NAME = "responder_invocations.jsonl"
HELD_DIR_NAME = "responder_held"
OUTBOX_DIR_NAME = "responder_outbox"
SLOT_DIR_NAME = "responder_slots"
MUTEX_NAME = "Global\\RC_INBOX_RESPONDER"
EVENT_NAME = "InboxResponder"

_GRAMMARS = (GRAMMAR_A5, GRAMMAR_LATENCY_ONLY)

# Criterion (h). The agreement record must NAME the model the spawned child
# runs, and `load_agreement` refuses a record that does not. Membership in this
# tuple is the first half - a typo or a retired id never reaches the equality
# check - and the second half is that the named id must EQUAL `MODEL`, the pin
# `RunnerConfig.model` defaults to and `build_request` passes as `--model`.
#
# A required MATCH, deliberately, rather than an override: the record is the
# arming artifact and names the counterparty, so letting it select the child
# model would give that file an authority the spawn never handed it. Swapping
# the child stays a code change, and the record has to be re-written to agree -
# which is the point, because a record that silently outlives a model swap is a
# record that no longer describes what it armed.
ALLOWED_MODELS = (
    MODEL,
    "claude-fable-5-1",
    "claude-opus-5",
    "claude-sonnet-5",
    "claude-haiku-4-5-20251001",
)

# Criterion (j). The channel contract these bytes were written against, mirrored
# from the `CHANNEL_VERSION:` line in `docs/CHANNEL.md` and held here as a
# CONSTANT rather than read from that doc at import time: an import that parses
# a markdown file fails in any tree where the doc is absent, renamed or mid
# re-pin, and a runner that cannot import cannot even write its disarmed row.
# `tests/test_responder_arming_contract.py` is what keeps the two equal, and it
# reddens whichever side moves first.
#
# WHAT IT BUYS: a five-way re-pin is otherwise invisible to the responder. After
# a bump to CHANNEL_VERSION 2, every agreement record written against version 1
# DISARMS ITSELF rather than running under a contract that moved underneath it -
# the sibling grammar, the bounce shape and the filename table all live in those
# re-pinned bytes, so a record that predates the bump is describing a channel
# that no longer exists.
#
# Bumped to 2 on 2026-09-20 with the doc, in the same commit that authored
# CHANNEL_VERSION 2. Every agreement record written against version 1 now
# disarms itself, which is the designed consequence and not a regression: the
# roster those records describe was five and is now six.
CHANNEL_VERSION = 2

_AGREEMENT_FIELDS = (
    "counterparties", "note", "window_open", "window_close", "hop_budget", "grammar", "expires",
    "model", "contract_version",
)


class MetricsRowInvalid(Exception):
    """A row that `metrics_row_ok` refused. Held as `bad_row.json`."""


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


@dataclass
class RunnerConfig:
    """Everything a cycle needs that is not per-cycle. No dollar-cap field."""

    claude_exe: Optional[Path] = None
    model: str = MODEL
    max_turns: int = MAX_TURNS
    spawn_timeout_s: int = SPAWN_TIMEOUT_S
    export_timeout_s: int = EXPORT_TIMEOUT_S
    export_max_bytes: int = EXPORT_MAX_BYTES
    measure_timeout_s: int = MEASURE_TIMEOUT_S
    precheck_timeout_s: int = PRECHECK_TIMEOUT_S
    slot_timeout_s: int = SLOT_TIMEOUT_S
    git_exe: str = ""
    max_slots: int = 2
    spawn_exe_source: Optional[str] = None


@dataclass
class CycleResult:
    """What `run_once` computed and `_finish` writes. Never partly written."""

    cycle_id: str
    ts: str
    pid: int
    dry: bool
    root: Path
    log_root: Path
    termination: str = "runner-failed"
    termination_detail: str = "exception:start:Unset"
    disarmed_by: Optional[str] = None
    refused_stage: Optional[str] = None
    agreement_id: Optional[str] = None
    agreement_note: Optional[str] = None
    agreement_state: str = "not_loaded"
    grammar: Optional[str] = None
    note: Optional[str] = None
    note_sha12: Optional[str] = None
    sender: Optional[str] = None
    budget_consumed: int = 0
    slot_waits: int = 0
    spawn_attempts: int = 0
    notes_at_cap: int = 0
    notes_held: int = 0
    delivered: int = 0
    m2: Optional[float] = None
    m2_flag: Optional[str] = None
    m2_basis_skew_s: Optional[float] = None
    note_arrival: Optional[dict] = None
    reply: Optional[dict] = None
    m3: Optional[dict] = None
    m4: Optional[dict] = None
    m5: Optional[dict] = None
    delivery: Optional[dict] = None
    # The bounce lives in its OWN field. It is not a reply, so it may never be
    # folded into `delivery`, `m5`, `delivered` or `budget_consumed`.
    bounce: Optional[dict] = None
    bounce_target: Optional[Path] = None
    permission_denials: Optional[int] = None
    scrub_count: int = 0
    spawn_exe_source: Optional[str] = None


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


def _runtime(root) -> Path:
    return Path(root) / "ops" / "runtime"


def metrics_path(log_root) -> Path:
    return _runtime(log_root) / METRICS_NAME


def invocations_path(log_root) -> Path:
    return _runtime(log_root) / INVOCATIONS_NAME


def deliveries_path(root) -> Path:
    return _runtime(root) / DELIVERIES_NAME


def attempts_path(root) -> Path:
    return _runtime(root) / ATTEMPTS_NAME


def bounces_path(root) -> Path:
    return _runtime(root) / BOUNCES_NAME


def held_notes_path(root) -> Path:
    return _runtime(root) / HELD_NOTES_NAME


def agreement_path(root) -> Path:
    return _runtime(root) / AGREEMENT_NAME


def held_dir(root, cycle_id) -> Path:
    return _runtime(root) / HELD_DIR_NAME / cycle_id


def outbox_dir(root, cycle_id) -> Path:
    return _runtime(root) / OUTBOX_DIR_NAME / cycle_id


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------


def new_cycle_id(now: Callable[[], datetime]) -> str:
    """Clock, pid and three random bytes. No sender byte can reach it."""
    return f"{now():%Y%m%dT%H%M%S}-{os.getpid()}-{os.urandom(3).hex()}"


def _iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S")


def safe_name(name: str) -> str:
    """The ONE projection for every sink reached before the name grammar passes."""
    return re.sub(r"[^A-Za-z0-9._-]", "?", name)[:80]


def note_sha12(name: str) -> str:
    """`surrogatepass`, never `surrogateescape`.

    NTFS permits any invalid UTF-16 name, and `surrogateescape` raises on a lone
    surrogate outside U+DC80..U+DCFF, which would turn a hostile filename into a
    runner exception that re-cycles the note on every tick.
    """
    return hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def kind_of(raw: object) -> str:
    """Project a MODEL-EMITTED kind before it enters a row."""
    return raw if isinstance(raw, str) and raw in ACTION_KINDS else "other"


def reply_filename(now: datetime, note_name: str) -> str:
    """Zero sender bytes. Siblings parse the sender as `RC`."""
    return f"{now:%Y-%m-%d-%H%M}-from-RC-RESPONDER-re-{note_sha12(note_name)}.md"


def classify_exhausted(proposal: object) -> bool:
    """Exhausted is `actions == []` and nothing else."""
    return isinstance(proposal, dict) and proposal.get("actions") == []


def name_grammar_verdict(name: str) -> str:
    """ADMIT or REFUSE, from the FIRST row of `NAME_GRAMMAR_TABLE` that matches.

    A name no row matches is REFUSED: the table names the shapes the channel has
    actually observed, and an unobserved shape is not an admitted one.
    """
    for variant in NAME_GRAMMAR_TABLE:
        if variant.pattern.fullmatch(name):
            return variant.disposition
    return GRAMMAR_REFUSE


def name_grammar_bad(name: str) -> bool:
    """Gate 6's NAME half. True means the note earns `name-grammar`.

    The three clauses are independent and the order is the one they shipped in:
    ASCII, then the OUTER length cap, then the grammar - which in practice
    refuses first, because no row of the table can compose a name that reaches
    `NOTE_NAME_MAX`.
    """
    return (
        not name.isascii()
        or len(name) > NOTE_NAME_MAX
        or name_grammar_verdict(name) != GRAMMAR_ADMIT
    )


def note_shape_ok(path, name: str, *, sink: Optional[list] = None) -> list:
    """Judge one note's NAME and FILE. Empty list means it may be answered.

    `sink`, when given, receives the note bytes read from the very fd whose
    identity was checked, so the link checks and the read share one open file
    rather than leaving a window between them.
    """
    problems = []
    if name_grammar_bad(name):
        problems.append("name-grammar")
    path = Path(path)
    try:
        lst = os.lstat(path)
    except OSError:
        return problems or ["note-shape:linked"]
    if stat.S_ISLNK(lst.st_mode) or (
        os.name == "nt" and getattr(lst, "st_file_attributes", 0) & 0x400
    ):
        problems.append("note-shape:linked")
    elif not stat.S_ISREG(lst.st_mode):
        # RM-385: reachable since `pending_notes` stopped dropping non-files
        # silently. A plain directory is not linked to anything, and `linked`
        # would be the reassuring wrong label this channel keeps filing.
        #
        # ORDERING, and it is platform-load-bearing - MEASURED on CI 2026-09-08
        # after this branch shipped one line lower and went red on Linux only:
        # a directory's `st_nlink` is 2 on POSIX (itself plus `.`) and 1 on
        # Windows, so the `st_nlink != 1` check below claimed every directory
        # as `linked` on the runner while Windows fell through to here. It must
        # sit AFTER the two reparse branches, so a junction keeps its own
        # detail, and BEFORE the nlink branch, which is about hard links to a
        # FILE and has no meaning for a directory.
        problems.append("note-shape:not-a-file")
    elif lst.st_nlink != 1:
        problems.append("note-shape:linked")
    if lst.st_size > NOTE_MAX_BYTES:
        problems.append("note-oversize")
    if problems:
        return problems
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = None
    try:
        fd = os.open(path, flags)
        fst = os.fstat(fd)
        if (fst.st_dev, fst.st_ino) != (lst.st_dev, lst.st_ino):
            return ["note-shape:linked"]
        data = b""
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            data += chunk
            if len(data) > NOTE_MAX_BYTES:
                return ["note-oversize"]
    except OSError:
        return ["note-shape:linked"]
    finally:
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)
    if sink is not None:
        sink.append(data)
    return []


# ---------------------------------------------------------------------------
# Agreement
# ---------------------------------------------------------------------------


def agreement_id_of(record: Mapping[str, Any]) -> str:
    """Canonical over the SEMANTIC fields only.

    A CRLF save, a trailing newline or reordered keys keep the id, the budget
    and the M1 chain; changing `hop_budget` or the window is a new agreement.
    So is changing `model` or `contract_version`: a hop chain must not carry
    across a change of child model or across a contract re-pin.
    """
    semantic = {k: record.get(k) for k in _AGREEMENT_FIELDS}
    blob = json.dumps(semantic, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _parse_iso(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def load_agreement(root, participants: Mapping[str, Any], *, now: datetime):
    """Return `(record, detail)`. `record is None` means disarmed; fails closed."""
    path = agreement_path(root)
    if not path.exists():
        return None, "no_agreement"
    try:
        # utf-8-sig: a hand-saved (BOM) record is judged, not disarmed, as the
        # inbox tick judges the same record (S144-P-1290)
        record = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None, "malformed:json"
    if not isinstance(record, dict):
        return None, "malformed:json"

    parties = record.get("counterparties")
    if not isinstance(parties, list) or not parties or not all(isinstance(p, str) for p in parties):
        return None, "malformed:counterparties"
    # Two details, not one (the contract_version precedent below): a BROKEN
    # field and a well-formed field naming a code the participants map no
    # longer carries are both refusals, but the second is a stale record after
    # a roster swap (2026-10-04: the map traded a retired code for EW, the
    # record did not), and an operator reading the row needs to know which.
    # The code itself never reaches the detail - participant keys stay off logs.
    if any(p not in participants for p in parties):
        return None, "malformed:counterparties_unmapped"
    if not isinstance(record.get("note"), str):
        return None, "malformed:note"
    budget = record.get("hop_budget")
    if not isinstance(budget, int) or isinstance(budget, bool) or not 1 <= budget <= 64:
        return None, "malformed:hop_budget"
    if record.get("grammar") not in _GRAMMARS:
        return None, "malformed:grammar"
    # (h) The child model. Unknown and not-the-pin share one detail because both
    # are the same refusal: this record does not describe the spawn it arms.
    model = record.get("model")
    if not isinstance(model, str) or model not in ALLOWED_MODELS or model != MODEL:
        return None, "malformed:model"
    # (j) The contract version. Two details, not one: a record that declares no
    # contract is an incomplete record, while a record that declares a DIFFERENT
    # one is a complete record from the far side of a re-pin, and an operator
    # reading the row needs to know which.
    version = record.get("contract_version")
    if not isinstance(version, int) or isinstance(version, bool):
        return None, "malformed:contract_version"
    if version != CHANNEL_VERSION:
        return None, "malformed:contract_version_mismatch"
    opened = _parse_iso(record.get("window_open"))
    closed = _parse_iso(record.get("window_close"))
    expires = _parse_iso(record.get("expires"))
    if opened is None:
        return None, "malformed:window_open"
    if closed is None:
        return None, "malformed:window_close"
    if expires is None:
        return None, "malformed:expires"
    if opened >= closed:
        return None, "malformed:window_open"
    if expires < closed:
        return None, "malformed:expires"
    if now >= expires:
        return None, "expired"
    return record, ""


def window_open(record: Mapping[str, Any], now: datetime) -> bool:
    """`open <= now < close`, naive local ISO throughout."""
    opened = _parse_iso(record.get("window_open"))
    closed = _parse_iso(record.get("window_close"))
    if opened is None or closed is None:
        return False
    return opened <= now < closed


# ---------------------------------------------------------------------------
# Counters. Two of them, and they answer different questions.
# ---------------------------------------------------------------------------


def _delivery_entries(root) -> Optional[list]:
    path = deliveries_path(root)
    if not path.exists():
        return []
    out = []
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            return None
        if not isinstance(entry, dict):
            return None
        out.append(entry)
    return out


def budget_consumed(root, agreement_id: Optional[str]) -> Optional[int]:
    """Governs the hop budget. Counts `attempted` too, so it fails CLOSED."""
    entries = _delivery_entries(root)
    if entries is None:
        return None
    return sum(
        1
        for e in entries
        if e.get("agreement_id") == agreement_id
        and not e.get("dry")
        and e.get("status") in ("attempted", "delivered")
    )


def delivered_count(root, agreement_id: Optional[str]) -> int:
    """M1's operand: replies that provably appeared. Never the attempted ones."""
    entries = _delivery_entries(root) or []
    return sum(
        1
        for e in entries
        if e.get("agreement_id") == agreement_id
        and not e.get("dry")
        and e.get("status") == "delivered"
    )


def within_budget(consumed: Optional[int], budget: object) -> bool:
    """An unreadable counter is not permission to send."""
    if consumed is None or not isinstance(budget, int):
        return False
    return consumed < budget


def attempts_of(root) -> dict:
    path = attempts_path(root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_record(path: Path, data: Mapping[str, Any]) -> None:
    """Publish one of the four JSON state records every tick reads back.

    RM-258: through core.polled_json (per-writer scratch name, fsync, bounded
    WinError 5 retry, LF bytes; the parent is created on demand). The hold and
    bounce readers fail CLOSED on a torn read, so a half-written record stalls
    the channel. ensure_ascii stays on, so the bytes are ASCII.
    """
    atomic_write_bytes(path, json.dumps(data, indent=2, sort_keys=True).encode("utf-8"))


def _record_attempt(root, sha: str) -> int:
    data = attempts_of(root)
    count = int(data.get(sha, 0)) + 1
    data[sha] = count
    _write_record(attempts_path(root), data)
    return count


def _nothing_pending(root: Path) -> tuple[str, str]:
    """Return (termination, detail) of a cycle whose listing gave no note."""
    # An unreadable answered record also lists nothing. Calling that tick empty
    # would hide every waiting note until somebody repaired the file (S144-P-02).
    if answered_record_unreadable(root):
        return "runner-failed", "answered-record-unreadable"
    return "empty", "none_pending"


def held_notes_of(root) -> Optional[dict]:
    """The refused/exhausted hold record, or None when it is unreadable.

    None is not an empty record. This file is what bounds the repeat of a
    refusal that can never pass, so a reader that cannot see it must not
    spawn, bounce or answer - an unreadable bound is not permission to
    proceed, the same argument `within_budget` makes about its counter.
    """
    path = held_notes_path(root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _record_held_note(root, sha: str, entry: Mapping[str, Any]) -> bool:
    """Write one hold. False when it could not be persisted.

    Keyed by `note_sha12` of the RAW name, so the projection that reaches the
    row and the bounce cannot change which note the next tick recognises.
    """
    data = held_notes_of(root)
    if data is None:
        return False
    data[sha] = dict(entry)
    try:
        _write_record(held_notes_path(root), data)
    except OSError:
        return False
    return True


def pick_note(names, attempts: Mapping[str, Any],
              held: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """The oldest pending note still BELOW the automatic spawn-attempt cap.

    A note at the cap - or under a refusal hold - is held for the operator: it
    is not retired, not answered and not skipped forever. It simply stops
    consuming automatic cycles while a younger eligible note is answered ahead
    of it, which is what keeps one unpassable note from starving the channel.
    """
    held = held or {}
    names = [n for n in names
             if int(attempts.get(note_sha12(n), 0)) < MAX_SPAWN_ATTEMPTS
             and note_sha12(n) not in held]
    return names[0] if names else None


def skipped_path(root) -> Path:
    return _runtime(root) / SKIPPED_NAME


def fleet_skip_reason(name: str) -> Optional[str]:
    """The fleet kit's verdict on a note NAME: 'self', 'terminal' or None."""
    return fleet_route.kit().should_skip(name, fleet_route.CODE, "")


def _drop_fleet_skips(root, names, ts: str) -> list:
    """`names` minus the notes the fleet kit says never to spawn on.

    The verdict is a pure function of the name, so the filter needs no state
    to be correct; the seen-record is written best-effort for the operator and
    a write fault never costs the tick.
    """
    keep, seen = [], {}
    for name in names:
        reason = fleet_skip_reason(name)
        if reason is None:
            keep.append(name)
        else:
            seen[note_sha12(name)] = {"note": safe_name(name), "reason": reason, "ts": ts}
    if seen:
        path = skipped_path(root)
        try:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, RecursionError):
                data = {}
            if not isinstance(data, dict):
                data = {}
            fresh = {k: v for k, v in seen.items() if k not in data}
            if fresh:
                data.update(fresh)
                _write_record(path, data)
        except OSError:
            pass
    return keep


def notes_at_cap(names, attempts: Mapping[str, Any]) -> int:
    return sum(1 for n in names if int(attempts.get(note_sha12(n), 0)) >= MAX_SPAWN_ATTEMPTS)


def count_held(names, held: Mapping[str, Any]) -> int:
    return sum(1 for n in names if note_sha12(n) in held)


# ---------------------------------------------------------------------------
# The bounce
# ---------------------------------------------------------------------------


def bounce_filename(cycle_id: str, note_name: str) -> str:
    """A name that DELIBERATELY fails the note grammar on both sides.

    No date prefix, no `-from-<CODE>-` segment and a `.txt` suffix, so neither
    `NOTE_NAME_RE` nor the counterparty's `.md`-plus-sender-code admission test
    can accept it. The projection is `_` rather than `safe_name`'s `?`, which
    is not a legal filename character on Windows.
    """
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", str(note_name))[:80]
    return f"{BOUNCE_PREFIX}{cycle_id}-re-{stem}{BOUNCE_SUFFIX}"


def bounce_key(agreement_id: Optional[str], sha: Optional[str]) -> str:
    """One allowance per note per agreement. A new agreement is a new exchange."""
    return f"{agreement_id}:{sha}"


def bounces_of(root) -> Optional[dict]:
    """The bounce allowance record, or None when it is unreadable.

    None means FAIL CLOSED at the one call site: an unreadable record must
    suppress the bounce, never uncap it. The whole point of the allowance is
    that a note which can never pass cannot produce an unbounded stream.
    """
    path = bounces_path(root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _record_bounce(root, key: str, entry: Mapping[str, Any]) -> None:
    data = bounces_of(root) or {}
    data[key] = dict(entry)
    _write_record(bounces_path(root), data)


def bounce_body(result: "CycleResult") -> str:
    """TEMPLATE ONLY, 100 percent runner-authored.

    Every interpolated value is one the runner owns: the cycle id it minted,
    the `safe_name` projection of the note filename, and the termination pair,
    whose detail carries validator RULE names and runner constants only. No
    model output and no `Decision.reason` text may ever appear here.
    """
    return "\n".join([
        BOUNCE_HEADLINE,
        f"cycle: {result.cycle_id}",
        f"in reply to: {result.note}",
        f"termination: {result.termination}",
        f"detail: {result.termination_detail}",
        f"stage: {result.refused_stage or '-'}",
        "",
        BOUNCE_CLOSING,
    ])


def _hidden_scratch(directory: Path, filename: str) -> Path:
    """The scratch name for a write into a SIBLING's inbox (RM-258 / RM-261).

    The leading `_` is load-bearing: the sibling's inbox reader skips
    underscore names, so a half-written bounce or reply is never read as a
    note. core.polled_json's `<name>.<pid>.<hex>.tmp` has no leading `_`, so
    these two writes build their own; the pid and token keep two writers of
    one name off one scratch file, as core.polled_json's do.
    """
    return Path(directory) / f"_{filename}.{os.getpid()}.{secrets.token_hex(4)}.tmp"


def _emit_bounce(result: "CycleResult") -> None:
    """Write the bounce for an undelivered note. Called once, from `_finish`.

    Touches no counter a reply is counted by: no deliveries entry, no M2, no
    M5, `budget_consumed` and `m1.hops` untouched. The allowance is consumed
    BEFORE the write, so a write that fails leaves the allowance spent rather
    than re-bouncing every tick.
    """
    if result.termination not in BOUNCE_TERMINATIONS:
        return
    dest = result.bounce_target
    if dest is None or result.note is None or result.note_sha12 is None:
        return
    key = bounce_key(result.agreement_id, result.note_sha12)
    seen = bounces_of(result.root)
    if seen is None or key in seen:
        return
    filename = bounce_filename(result.cycle_id, result.note)
    entry = {"cycle_id": result.cycle_id, "ts": result.ts, "filename": filename,
             "target_code": result.sender, "termination": result.termination,
             "detail": result.termination_detail}
    try:
        _record_bounce(result.root, key, entry)
    except OSError:
        return
    target = Path(dest) / filename
    tmp = _hidden_scratch(target.parent, filename)
    # `backslashreplace`, as `_hold_write` does. `_finish` runs in a
    # `finally`, so a bounce that raised would destroy the cycle's END line and
    # its row. Every value here is runner-owned and ASCII on the tracked path;
    # the handler is what keeps that true when it is not. The body is joined on
    # "\n", so encoding it here writes the bytes the old newline="\n" text
    # write did.
    payload = bounce_body(result).encode("ascii", errors="backslashreplace")
    try:
        # RM-258: fsync, then core.polled_json's bounded WinError 5 retry, so a
        # reader holding the inbox open for a moment no longer drops the bounce.
        with open(tmp, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        _replace_with_retry(tmp, target)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        return
    result.bounce = dict(entry)


# ---------------------------------------------------------------------------
# Participants
# ---------------------------------------------------------------------------


def load_participants(repo_root) -> tuple:
    """Return `(map, dropped_detail)`; keys never reach a log line.

    A code that failed the allowlist is arbitrary text, and a path-shaped key is
    a path. The END line carries a count and a digest of the sorted dropped set,
    which is enough to notice a change and carries nothing to leak.
    """
    # RM-433: the ONE shared resolver, so a linked worktree reads the main
    # working tree's gitignored copy instead of resolving zero participants.
    path = resolve_config_path(Path(repo_root))
    try:
        # utf-8-sig: a hand-saved (BOM) config is read, as the inbox tick, the
        # poller and the sibling-name sweep read it (S144-P-1290)
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return {}, ""
    raw = data.get("participants") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}, ""
    keep = {}
    dropped = []
    for code, base in sorted(raw.items()):
        if not isinstance(code, str) or not PARTICIPANT_CODE_RE.fullmatch(code) or not isinstance(base, str):
            dropped.append(str(code))
            continue
        inbox = Path(base) / "moon_sync_inbox"
        try:
            ok = inbox.is_dir() and Path(inbox).resolve() == Path(inbox)
            if ok and os.name == "nt":
                ok = not (os.lstat(inbox).st_file_attributes & 0x400)
        except OSError:
            ok = False
        if ok:
            keep[code] = inbox
        else:
            dropped.append(code)
    detail = ""
    if dropped:
        digest = hashlib.sha256("\n".join(sorted(dropped)).encode("utf-8")).hexdigest()[:8]
        detail = f"participants-dropped:{len(dropped)}:{digest}"
    return keep, detail


# ---------------------------------------------------------------------------
# The invocation log
# ---------------------------------------------------------------------------


def _trim(path: Path, keep: int = INVOCATION_LOG_KEEP) -> None:
    """Trim this log with its OWN trimmer; the hook log's 32 KB rule would evict hook fires.

    RM-258: through core.polled_json (per-writer scratch name, fsync, bounded
    WinError 5 retry, scratch removed on failure). A failed trim stays silent;
    the next append retries it.
    """
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines(True)
    except OSError:
        return
    if len(lines) <= keep:
        return
    with contextlib.suppress(OSError):
        atomic_write_bytes(path, "".join(lines[-keep:]).encode("utf-8"))


def _append_line(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _append_atomic(path, (json.dumps(payload, ensure_ascii=True) + "\n").encode("ascii"))


def _row_of(line: str) -> Optional[dict]:
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return row if isinstance(row, dict) else None


def _archive_stamp(line: str) -> str:
    """Name the archive for the LAST row it carries, so the file says what is in it."""
    row = _row_of(line) or {}
    return re.sub(r"[^0-9A-Za-z]", "", str(row.get("ts") or ""))[:15] or "unknown"


def _recorded_agreement_id(path: Path) -> tuple:
    """`(vouched, id)` for the agreement record BESIDE a ledger, judging nothing.

    Takes the LEDGER's path, not a root, and reads the record next to it. That
    is not a convenience: `root` and `log_root` are different trees on the dry
    path (`main` runs the cycle against a scratch root while its rows go to the
    LIVE ledger), so a root-keyed lookup read the scratch agreement and left
    the live agreement's rows unprotected in the very file being rotated. The
    only record that can vouch for a ledger is the one in its own tree.

    Rotation asks a narrower question than gate 2 does. Not "is this agreement
    in force" - which needs participants, a clock and a window - but "whose
    rows must not move". `agreement_id_of` is a hash over the semantic fields,
    so it answers that for any record shaped enough to read, expired or not.

    `vouched` is False for exactly one case: a record EXISTS and cannot be
    read. Rotation must not run then, because it cannot say which rows are
    evidence. An ABSENT record is vouched with no id - no trial is live, so
    nothing needs carrying by identity.
    """
    record_path = path.parent / AGREEMENT_NAME
    try:
        if not record_path.exists():
            return True, None
        # utf-8-sig, the same record load_agreement reads (S144-P-1290)
        record = json.loads(record_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return False, None
    if not isinstance(record, dict):
        return False, None
    return True, agreement_id_of(record)


def _rotate_metrics(path: Path) -> None:
    """ROTATE, never evict - the ledger is the trial's evidence base (RM-388).

    Two rules, both load-bearing. Rows leave the live file only by MOVING to
    `responder_metrics.<stamp>.jsonl` beside it, so a rotation deletes nothing
    and the measurements survive a machine that ticks every five minutes
    forever. And the LIVE agreement's rows are carried forward whatever their
    age, on top of the recent tail: `trial_rows` quotes the live file into an
    arming note, and a rotation that fell mid-window would silently empty the
    evidence an armed trial is about to cite.

    THE IDENTITY COMES FROM THE LEDGER'S OWN TREE, and this took two
    refutations to get right. It cannot come from the CYCLE:
    `result.agreement_id` is set at gate 2, so a stop-flag tick at gate 1, a
    malformed record and a prelude failure in `main` all reach `_finish` with
    None while an agreement is live - measured, `trial_rows` 30 to 0, an armed
    trial's whole evidence archived. It cannot come from a passed-in ROOT
    either: on the dry path `main` runs the cycle against a scratch root while
    the rows go to the LIVE ledger, so a root-keyed lookup vouched with the
    SCRATCH agreement and archived the live one's rows - the same failure by a
    different door. `_recorded_agreement_id` therefore takes this ledger's own
    path and reads the record beside it, which is the only record that can
    speak for the file being rotated. Nothing is passed in, so nothing can be
    passed in wrong.

    DISCLOSED RESIDUAL: an ABSENT record vouches with no id, so a ledger whose
    record has been MOVED mid-trial archives everything outside the tail
    (measured: `trial_rows` 30 to 0). No running trial can reach that - gate 2
    cannot establish an agreement whose record is gone either - but an operator
    who relocates the record mid-window empties what the live file can quote.
    The rows are in the archive beside it, not deleted.

    ORDER IS THE FAIL DIRECTION. The archive is appended first and the live
    file replaced last, through core.polled_json (RM-258: per-writer scratch
    name, fsync, bounded WinError 5 retry, scratch removed on failure), so
    every failure leaves the live file COMPLETE rather than short. The
    disclosed cost is that a failure after the append - a crash, a carry write
    that cannot land, a rename refused past the retry - duplicates rows into an
    archive on the next rotation. Duplicated evidence beats deleted evidence,
    and the stamp in the name makes it visible.
    """
    try:
        if path.stat().st_size <= METRICS_ROTATE_BYTES:
            return
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines(True)
    except OSError:
        return
    vouched, recorded = _recorded_agreement_id(path)
    if not vouched:
        return
    keep_ids = {recorded} - {None}
    tail = len(lines) - METRICS_CARRY_ROWS
    carry, archive = [], []
    for index, line in enumerate(lines):
        keep = index >= tail or (_row_of(line) or {}).get("agreement_id") in keep_ids
        (carry if keep else archive).append(line)
    if not archive:
        return
    dest = path.with_name(f"{path.stem}.{_archive_stamp(archive[-1])}{path.suffix}")
    with contextlib.suppress(OSError):
        append_lines(dest, "".join(archive))
        atomic_write_bytes(path, "".join(carry).encode("utf-8"))


def _append_metrics_row(log_root, row: dict) -> None:
    """The ONE way a row reaches the ledger: append, then rotate if it is time.

    Takes `log_root` and nothing else. The rotation's carry rule reads the
    agreement record beside the ledger itself, so no caller can hand it the
    wrong tree - which is exactly what the dry path did when this took a root.
    """
    path = metrics_path(log_root)
    _append_line(path, row)
    _rotate_metrics(path)


def log_start(log_root, cycle_id: str, dry: bool, ts: str, pid: int) -> None:
    path = invocations_path(log_root)
    _append_line(path, {"ts": ts, "event": EVENT_NAME, "phase": "start",
                        "cycle_id": cycle_id, "dry": bool(dry), "pid": pid})
    _trim(path)


def log_end(log_root, payload: dict) -> None:
    path = invocations_path(log_root)
    _append_line(path, payload)
    _trim(path)


CHECKLIST_TASK = "inbox-responder"
CHECKLIST_LOG_NAME = "inbox_responder_checklist.txt"
CHECKLIST_COUNT_NAME = "inbox_responder_fires.txt"
CHECKLIST_ROWS = (
    ("R1", "Read the fenced inbox note"),
    ("R2", "Choose the measurements the note needs"),
    ("R3", "Return the JSON proposal; executor validates and delivers"),
)


def fire_checklist(log_root, cycle_id: str, *, done: bool = False,
                   termination: Optional[str] = None) -> Optional[str]:
    """FLEET-KIT v7 item 13 for a responder fire (order 2026-10-05 section 3.5).

    The spawned session is read-only with JSON-only stdout, so the RUNNER
    builds the fire's Checklist, writes the rendered block to its log
    (ops/runtime/inbox_responder_checklist.txt) and the remaining rows into the
    item-12 progress file ops/loop/control/progress/inbox-responder.json via
    write_progress(checklist=) - at fire start and when the fire ends. Never
    raises: a progress fault must not cost the tick. Returns the block.
    """
    try:
        from tools import session_checklist as scl
        rows = [] if done else [{"id": i, "task": t, "state": None, "eta_s": None}
                                for i, t in CHECKLIST_ROWS]
        if not done:
            rows[0]["state"], rows[0]["eta_s"] = "responder running", TASK_ETL_S
        # A headless fire's <n> is its RUN COUNT (item 13 a), kept beside the
        # log; the start write advances it, the end write reuses it.
        # RM-258: both writes go through core.polled_json (per-writer scratch
        # name, fsync, bounded WinError 5 retry; the parent is created on
        # demand). A refused rename used to lose the run count silently.
        counter = _runtime(log_root) / CHECKLIST_COUNT_NAME
        try:
            n = int(counter.read_text(encoding="ascii").strip() or 0)
        except (OSError, ValueError):
            n = 0
        if not done:
            n += 1
            atomic_write_bytes(counter, f"{n}\n".encode("ascii"))
        block = scl.render_start(n, rows, note=f"responder fire {cycle_id}")
        atomic_write_bytes(_runtime(log_root) / CHECKLIST_LOG_NAME,
                           (block + "\n").encode("utf-8"))
        status = "running" if not done else ("failed" if "failed" in str(termination) else "done")
        step = f"fire {cycle_id} " + ("start" if not done else f"end: {termination}")
        scl.write_progress(log_root, CHECKLIST_TASK, 100 if done else 5, step,
                           None if done else TASK_ETL_S, status, checklist=rows)
        return block
    except Exception:  # noqa: BLE001 - never cost the tick that writes it
        return None


def _end_payload(result: CycleResult) -> dict:
    detail = result.termination_detail
    return {
        "ts": result.ts,
        "event": EVENT_NAME,
        "phase": "end",
        "cycle_id": result.cycle_id,
        "agreement_id": result.agreement_id,
        "agreement_state": result.agreement_state,
        "dry": bool(result.dry),
        "pid": result.pid,
        "termination": result.termination,
        "termination_detail": detail,
        "refused_stage": result.refused_stage,
        "note": result.note,
        "note_sha12": result.note_sha12,
        "sender": result.sender,
    }


# ---------------------------------------------------------------------------
# The metrics row
# ---------------------------------------------------------------------------


def _m1(grammar: Optional[str], agreement_id: Optional[str], hops: Optional[int]) -> dict:
    if grammar == GRAMMAR_A5:
        status, label, value = "LOWER_BOUND", LABEL_A5_TEMPLATE.format(agreement_id=agreement_id), hops
    elif grammar == GRAMMAR_LATENCY_ONLY:
        status, label, value = "INAPPLICABLE", LABEL_LATENCY_ONLY, None
    else:
        status, label, value = "GRAMMAR_NOT_ESTABLISHED", LABEL_NOT_ESTABLISHED, None
    return {"status": status, "hops": value, "label": label, "side": "RC",
            "agreement_id": agreement_id, "basis": M1_BASIS}


def _row_skeleton(cycle_id: str, ts: str, pid: int, dry: bool) -> dict:
    return {
        "ts": ts, "cycle_id": cycle_id, "dry": bool(dry), "pid": pid,
        "agreement_id": None, "agreement_note": None, "agreement_state": "not_loaded",
        "note": None, "note_sha12": None, "sender": None, "grammar": None,
        "termination": "runner-failed", "termination_detail": "", "disarmed_by": None,
        "refused_stage": None,
        "m1": _m1(None, None, None),
        "budget_consumed": 0, "slot_waits": 0, "spawn_attempts": 0, "notes_at_cap": 0,
        # Pending notes under a refusal/exhaustion hold. The count is what
        # makes the condition loud: RC learned of its first real refusal only
        # because a human read the log.
        "notes_held": 0,
        "m2_arrival_to_reply_s": None, "m2_source": "note_st_mtime", "m2_flag": None,
        "m2_basis_skew_s": None, "m2_label": M2_LABEL, "poll_interval_s": POLL_INTERVAL_S,
        "note_arrival": None, "reply": None,
        "m3": None, "m4": None, "m5": None,
        "m6": {"settling_delay_s": 0, "withdrawal_interval_s": None},
        "delivery": None, "permission_denials": None, "scrub_count": 0,
        "spawn_exe_source": None,
        # Its OWN field. A bounce is not a reply, so it is auditable here and
        # counted nowhere else in this row.
        "bounce": None,
    }


def build_row(result: CycleResult) -> dict:
    """The one row builder for a cycle that started. `fallback_row` is its net."""
    row = _row_skeleton(result.cycle_id, result.ts, result.pid, result.dry)
    row.update({
        "agreement_id": result.agreement_id,
        "agreement_note": result.agreement_note,
        "agreement_state": result.agreement_state,
        "note": result.note,
        "note_sha12": result.note_sha12,
        "sender": result.sender,
        "grammar": result.grammar,
        "termination": result.termination,
        "termination_detail": result.termination_detail,
        "disarmed_by": result.disarmed_by,
        "refused_stage": result.refused_stage,
        "m1": _m1(result.grammar, result.agreement_id, result.delivered),
        "budget_consumed": result.budget_consumed,
        "slot_waits": result.slot_waits,
        "spawn_attempts": result.spawn_attempts,
        "notes_at_cap": result.notes_at_cap,
        "notes_held": result.notes_held,
        "m2_arrival_to_reply_s": result.m2,
        "m2_flag": result.m2_flag,
        "m2_basis_skew_s": result.m2_basis_skew_s,
        "note_arrival": result.note_arrival,
        "reply": result.reply,
        "m3": result.m3,
        "m4": result.m4,
        "m5": result.m5,
        "delivery": result.delivery,
        "permission_denials": result.permission_denials,
        "scrub_count": result.scrub_count,
        "spawn_exe_source": result.spawn_exe_source,
        "bounce": result.bounce,
    })
    return row


def fallback_row(result: CycleResult) -> dict:
    """Reached ONLY from `_finish`, so the error path cannot raise a second time."""
    row = _row_skeleton(result.cycle_id, result.ts, result.pid, result.dry)
    grammar = result.grammar if result.grammar in _GRAMMARS else None
    row.update({
        "agreement_id": result.agreement_id,
        "agreement_note": result.agreement_note,
        "agreement_state": "row_replaced",
        "grammar": grammar,
        "termination": "runner-failed",
        "termination_detail": f"metrics-invalid:{result.termination}",
        "m1": _m1(grammar, result.agreement_id, result.delivered),
        # Carried through: a bounce that was written must stay auditable even
        # when the row that would have reported it was rejected.
        "bounce": result.bounce,
    })
    return row


def prelude_row(cycle_id: str, ts: str, pid: int, stage: str, cls: str, dry: bool) -> dict:
    """`main`'s ONE row writer, for a failure before `run_once` existed.

    Not `fallback_row`: `metrics-invalid` and `row_replaced` describe a rejected
    row for a cycle that ran, and this cycle never started. It reads no config
    and no disk, so it cannot itself raise.
    """
    row = _row_skeleton(cycle_id, ts, pid, dry)
    row["termination"] = "runner-failed"
    row["termination_detail"] = f"prelude:{stage}:{cls}"
    return row


def _stripped_detail(detail: str) -> str:
    return detail.split(";", 1)[0].removesuffix(":attempt-cap")


def metrics_row_ok(row: Mapping[str, Any], *, delivered: Optional[int] = None,
                   held_root: Optional[Path] = None) -> bool:
    """Raise `MetricsRowInvalid` on any row that would mislead a reader.

    Every invariant here exists because the alternative is a row that PARSES
    and says something false: a hop count that exceeds the replies that
    appeared, a grammar whose M1 label belongs to the other grammar, or the
    substring `exhaust` on a row that was not exhausted. The one exemption is
    `EXHAUSTED_GATE_TAG_RE`: gate 11's exception tag names the GATE that
    raised, not the outcome, and destroying it would cost the attribution the
    gate-exception row exists to carry.
    """
    def bad(msg: str):
        raise MetricsRowInvalid(msg)

    if not isinstance(row, Mapping):
        bad("row must be a mapping")
    if not CYCLE_ID_RE.fullmatch(str(row.get("cycle_id", ""))):
        bad("cycle_id shape")
    if row.get("termination") not in TERMINATIONS:
        bad("termination enum")
    detail = row.get("termination_detail")
    if not isinstance(detail, str) or not detail:
        bad("termination_detail must be non-empty")
    if row.get("agreement_state") not in AGREEMENT_STATES:
        bad("agreement_state enum")
    stage = row.get("refused_stage")
    if stage is not None and stage not in REFUSED_STAGES:
        bad("refused_stage enum")
    note = row.get("note")
    if note is not None and not ROW_NOTE_RE.fullmatch(str(note)):
        bad("note projection")

    if ("exhaust" in detail and row["termination"] != "exhausted"
            and not EXHAUSTED_GATE_TAG_RE.fullmatch(detail)):
        bad("the substring exhaust on a non-exhausted row")
    if "refus" in detail and row["termination"] != "refused":
        bad("the substring refus on a non-refused row")

    grammar = row.get("grammar")
    m1 = row.get("m1")
    if not isinstance(m1, Mapping):
        bad("m1 must be an object")
    hops = m1.get("hops")
    if grammar == GRAMMAR_A5:
        if m1.get("status") != "LOWER_BOUND" or not isinstance(hops, int) or isinstance(hops, bool):
            bad("A5 requires LOWER_BOUND with an int hops")
        if m1.get("label") != LABEL_A5_TEMPLATE.format(agreement_id=row.get("agreement_id")):
            bad("A5 label must be the rendered template")
    elif grammar == GRAMMAR_LATENCY_ONLY:
        if m1.get("status") != "INAPPLICABLE" or hops is not None:
            bad("LATENCY-ONLY requires INAPPLICABLE with null hops")
        if m1.get("label") != LABEL_LATENCY_ONLY:
            bad("LATENCY-ONLY label")
    elif grammar is None:
        if m1.get("status") != "GRAMMAR_NOT_ESTABLISHED" or hops is not None:
            bad("no grammar requires GRAMMAR_NOT_ESTABLISHED with null hops")
        if m1.get("label") != LABEL_NOT_ESTABLISHED:
            bad("not-established label")
    else:
        bad("grammar enum")
    if isinstance(hops, int) and delivered is not None and hops > delivered:
        bad("m1.hops exceeds the delivered entries")

    m4 = row.get("m4")
    require_m4 = (stage in ("validator", "filter", "destination")
                  or row["termination"] in ("exhausted", "delivered"))
    # `or (spawn parsed)`: a cycle that raised after the proposal was judged
    # legitimately carries m4, and m3 is what says a result parsed.
    permit_m4 = require_m4 or row.get("m3") is not None
    if require_m4 and m4 is None:
        bad("m4 required for this termination")
    if not permit_m4 and m4 is not None:
        bad("m4 present where nothing was ever judged")
    if isinstance(m4, Mapping):
        for action in m4.get("actions") or []:
            if action.get("kind") not in ROW_KINDS:
                bad("m4 action kind outside the enum")

    base = _stripped_detail(detail)
    reached_spawn = (
        grammar != GRAMMAR_LATENCY_ONLY
        and stage != "input"
        and row["termination"] in ("exhausted", "refused", "delivered", "spawn-failed")
        and base not in M3_NULL_DETAILS
        # `exit:<n>` joins the null set by MEASUREMENT rather than by decision:
        # `spawn_ok` returns on a non-zero exit before it parses anything, so a
        # row carrying that detail can never hold an m3.
        and not base.startswith(("exc:", "exit:", "export:", "exception:"))
    )
    if reached_spawn and row.get("m3") is None:
        bad("m3 must be populated once a result parsed")

    if held_root is not None:
        want_draft = stage in ("filter", "destination") or base == "stop_flag_late" or base.startswith("delivery:")
        has_draft = (Path(held_root) / "draft.md").exists()
        if want_draft != has_draft:
            bad("held draft.md presence does not match the termination")

    bounce = row.get("bounce")
    if bounce is not None:
        if not isinstance(bounce, Mapping):
            bad("bounce must be an object")
        # The whole safety of the bounce rests on its name being unreadable as
        # a note. A row is not allowed to record one that would parse.
        if NOTE_NAME_RE.fullmatch(str(bounce.get("filename", ""))):
            bad("a bounce filename must not parse as a note")

    flag = row.get("m2_flag")
    if flag not in (None, "negative", "future-arrival"):
        bad("m2_flag enum")
    m2 = row.get("m2_arrival_to_reply_s")
    if isinstance(m2, (int, float)) and m2 < 0 and flag is None:
        bad("a negative M2 must be flagged")
    return True


def trial_rows(path, agreement_id: str) -> list:
    """The rows an arming note may quote: live, this agreement, grammar established.

    SINGLE FILE BY DECISION, not by omission (RM-390). It takes a PATH and
    reads exactly that file - no glob, no iterdir, no root - so the quotable
    set is ONE agreement's live window. That is bounded on purpose, because
    consent is bounded: a new trial is a new record and a new `agreement_id`.

    IT IS COMPLETE FOR A LIVE AGREEMENT FOR AS LONG AS THE RECORD BESIDE THE
    LEDGER IS READABLE AND STILL HASHES TO THAT ID, since that is the identity
    `_rotate_metrics` carries rows forward by. An absent record, or one edited
    into a different agreement, archives the whole window - measured, 30 to 0
    in both shapes. A record that exists and cannot be READ is the safe case,
    not a third break: rotation fails closed and moves nothing (measured, 30 to
    30, zero archives), which is why this is a sufficient condition and not a
    necessary one. It is also HISTORICAL: a record absent for the one tick a
    rotation fell on has already emptied the window, and restoring it restores
    nothing, so reading the record at arm time proves nothing. Spec section 8
    carries the check that does - a listing of the archives beside the ledger.

    The caller picks the file, so passing an archive path is legal and answers
    PARTIALLY with no error. History ACROSS agreements is rendered outside the
    runner by the fan-out recipe in `docs/RESPONDER_RUNNER_SPEC.md` section 8.
    Do not grow a glob here and do not add a spanning reader beside it - the
    path signature IS the seam, and a root-keyed metrics reader is one of the
    two shapes `_rotate_metrics` was refuted into (the other was cycle-keyed).
    """
    out = []
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return out
    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict):
            continue
        if row.get("dry") or row.get("agreement_id") != agreement_id or row.get("grammar") is None:
            continue
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# The funnel
# ---------------------------------------------------------------------------


def _finish(result: CycleResult) -> CycleResult:
    """The ONE writer of an END line and a row, for every outcome of a cycle.

    The row is built and judged BEFORE the END line is written, so an END line
    can never claim an outcome the row it accompanies does not carry.

    The bounce is emitted FIRST, so the row can report it. It is not a gate: it
    is the part of the funnel that tells the sender RC produced nothing, and it
    is deliberately outside the ordered gate table for that reason.
    """
    _emit_bounce(result)
    row = build_row(result)
    try:
        metrics_row_ok(row, delivered=delivered_count(result.root, result.agreement_id),
                       held_root=held_dir(result.root, result.cycle_id))
    except MetricsRowInvalid:
        _hold_write(result, "bad_row.json", json.dumps(row, indent=2, ensure_ascii=True))
        row = fallback_row(result)
        result.termination = row["termination"]
        result.termination_detail = row["termination_detail"]
        result.agreement_state = row["agreement_state"]
    log_end(result.log_root, _end_payload(result))
    _append_metrics_row(result.log_root, row)
    return result


def _terminate(result: CycleResult, termination: str, detail: str, *,
               disarmed_by: Optional[str] = None,
               refused_stage: Optional[str] = None) -> CycleResult:
    result.termination = termination
    result.termination_detail = detail
    result.disarmed_by = disarmed_by
    result.refused_stage = refused_stage
    return result


def _hold_write(result: CycleResult, name: str, text: str) -> Path:
    """Publish one hold artifact for the operator (RM-258: core.polled_json).

    ASCII with backslashreplace and no newline translation, as before.
    """
    path = held_dir(result.root, result.cycle_id) / name
    atomic_write_bytes(path, text.encode("ascii", errors="backslashreplace"))
    return path


def _hold_note(result: CycleResult, sha: str, stage: str, detail: str) -> None:
    """Hold a refused or exhausted note for the operator instead of answering it.

    Recorded BEFORE the bounce, which `_finish` writes. RSC measured the other
    order failing OPEN: with its record unwritable, five cycles delivered five
    bounces into a sibling's tree and no error surfaced. RC's allowance bounds
    the repeat only while its records persist, so a hold that cannot be
    written suppresses the outbound rather than trusting the next tick.
    """
    entry = {"stage": stage, "detail": detail, "cycle_id": result.cycle_id,
             "ts": result.ts, "note": result.note, "agreement_id": result.agreement_id}
    if not _record_held_note(result.root, sha, entry):
        result.bounce_target = None


def _export_git_runner(config: RunnerConfig, repo_root, env, kill_budget):
    """The export's git seam: `config.git_exe` prepended, everything else bound.

    The export module therefore names no executable, no PATH and no environment,
    and issues no process of its own.
    """
    def _run(args, *, timeout_s):
        return popen_capture([str(config.git_exe), *list(args)], cwd=repo_root, env=env,
                             stdin_bytes=b"", timeout_s=timeout_s, kill_budget=kill_budget)
    return _run


def scrub_reasons(entries) -> list:
    """Scrub every `reason` IN PLACE. The ONE `scrub_text` call site in the runner.

    `Decision.reason` is model-tainted - the validator interpolates argv, target,
    path, targets and kind into it - so nothing carrying a reason reaches a row,
    a held file or a body without passing through here first.
    """
    for entry in entries:
        entry["reason"] = scrub_text(str(entry.get("reason", "")))
    return entries


def decision_rows(decisions) -> list:
    """`decisions.json`: the validator's constant rule plus a scrubbed reason."""
    return scrub_reasons([{"rule": d.rule, "reason": d.reason} for d in decisions])


def _m3_of(parsed: Mapping[str, Any]) -> dict:
    return {
        "input_tokens_uncached": parsed.get("input_tokens"),
        "cache_creation_input_tokens": parsed.get("cache_creation_input_tokens"),
        "cache_read_input_tokens": parsed.get("cache_read_input_tokens"),
        "output_tokens": parsed.get("output_tokens"),
        "cost_usd_notional": parsed.get("total_cost_usd"),
        "cost_basis": M3_COST_BASIS,
        "wall_ms": parsed.get("duration_ms"),
        "api_ms": parsed.get("duration_api_ms"),
        "num_turns": parsed.get("num_turns"),
        "complete": bool(parsed.get("complete")),
    }


def run_once(*, cycle_id: str, root, repo_root, inbox, participants: Mapping[str, Any],
             spawner: "Spawner", parent_env: Mapping[str, str], now: Callable[[], datetime],
             measure_runner=default_measure_runner, export=ensure_export,
             slot_root=None, config: Optional[RunnerConfig] = None, dry: bool = False,
             log_root=None) -> CycleResult:
    """One tick. Reads no environment, resolves nothing, returns through `_finish`."""
    root = Path(root)
    repo_root = Path(repo_root)
    inbox = Path(inbox)
    log_root = Path(log_root) if log_root is not None else root
    config = config if config is not None else RunnerConfig()
    slot_root = Path(slot_root) if slot_root is not None else _runtime(root) / SLOT_DIR_NAME
    ts = now()

    result = CycleResult(cycle_id=cycle_id, ts=_iso(ts), pid=os.getpid(), dry=bool(dry),
                         root=root, log_root=log_root,
                         spawn_exe_source=config.spawn_exe_source)
    kill_budget = KillBudget()
    child = child_env(parent_env)
    measure = functools.partial(measure_runner, git_exe=config.git_exe, repo_root=repo_root,
                                env=child, kill_budget=kill_budget)
    stage = "start"
    log_start(log_root, cycle_id, dry, result.ts, result.pid)  # GATE:start
    try:
        stage = "stop-pre"
        if is_stopped(root):  # GATE:stop-pre
            return _terminate(result, "disarmed", "stop_flag", disarmed_by="stop_flag")

        stage = "agreement"
        agreement, detail = load_agreement(root, participants, now=ts)  # GATE:agreement
        if agreement is None:
            result.agreement_state = ("absent" if detail == "no_agreement"
                                      else "expired" if detail == "expired" else "malformed")
            return _terminate(result, "disarmed", detail, disarmed_by=detail)
        result.agreement_state = "ok"
        result.agreement_id = agreement_id_of(agreement)
        result.agreement_note = agreement.get("note")
        result.grammar = agreement["grammar"]
        result.delivered = delivered_count(root, result.agreement_id)

        stage = "window"
        if not window_open(agreement, ts):  # GATE:window
            return _terminate(result, "window",
                              f"outside:{agreement['window_open']}..{agreement['window_close']}")

        stage = "pending"
        codes = tuple(sorted(set(agreement["counterparties"]) & set(participants)))
        names = pending_notes(inbox, root, participants=codes)  # GATE:pending
        if not names:
            return _terminate(result, *_nothing_pending(root))

        # FLEET-KIT-v1 (MAIN order 2026-10-03): never spawn on this tree's own
        # notes or on a TERMINAL / no-reply note. The kit's `should_skip` judges
        # the NAME only here - the body is not opened before gate 6 judges the
        # entry (RM-385: an entry may be a junction or worse). A skipped note
        # is marked seen in its OWN record, never in the answered record,
        # which means "replied to" (RM-386).
        names = _drop_fleet_skips(root, names, result.ts)
        if not names:
            return _terminate(result, "empty", "none_pending")

        stage = "attempt-cap"
        attempts = attempts_of(root)
        held = held_notes_of(root)
        if held is None:
            return _terminate(result, "runner-failed", "held-record-unreadable")
        result.notes_at_cap = notes_at_cap(names, attempts)
        result.notes_held = count_held(names, held)
        name = pick_note(names, attempts, held)  # GATE:attempt-cap
        if name is None:
            # Two holds, two details. Neither is `empty`: reporting nothing
            # pending while something is pending is the reassuring-label
            # failure this channel exists to kill.
            return _terminate(result, "runner-failed",
                              "attempt-cap" if result.notes_at_cap else "notes-held")
        sha = note_sha12(name)

        stage = "budget"
        consumed = budget_consumed(root, result.agreement_id)
        result.budget_consumed = consumed or 0
        if not within_budget(consumed, agreement["hop_budget"]):  # GATE:budget
            return _terminate(result, "budget",
                              "deliveries-unreadable" if consumed is None
                              else f"consumed={consumed} budget={agreement['hop_budget']}")

        stage = "note-shape"
        note_path = inbox / name
        result.note = safe_name(name)
        result.note_sha12 = sha
        result.sender = _sender_code(result.note)
        # Where a bounce would go if this cycle delivers nothing. Set BEFORE
        # gate 6, because an input-stage refusal is one of the two silences
        # the bounce exists to break.
        result.bounce_target = participants.get(result.sender)
        note_sink: list = []
        problems = note_shape_ok(note_path, name, sink=note_sink)  # GATE:note-shape
        if problems:
            _hold_write(result, "status.txt", problems[0])
            _hold_write(result, "note.txt", f"{result.note}\n{sha}\n")
            _hold_write(result, "reasons.json",
                        json.dumps({"stage": "input", "problems": problems}, indent=2))
            _hold_note(result, sha, "input", problems[0])
            return _terminate(result, "refused", problems[0], refused_stage="input")
        note_bytes = note_sink[0] if note_sink else b""

        arrival = note_path.stat()
        arrived_iso = _iso(datetime.fromtimestamp(arrival.st_mtime))
        delivery_number = result.budget_consumed + 1
        reply_targets = (result.sender,)

        model_body = ""
        measurements: list = []
        held_actions: list = []
        decisions: list = []
        proposal: Any = None
        targets: list = [result.sender]
        m4_actions: list = []
        executed = 0

        stage = "latency-only"
        latency = result.grammar == GRAMMAR_LATENCY_ONLY  # GATE:latency-only
        if not latency:
            stage = "export"
            try:
                export_dir = export(repo_root, root, ref="origin/main",
                                    runner=_export_git_runner(config, repo_root,
                                                              dict(child) | MEASURE_ENV_EXTRA,
                                                              kill_budget),
                                    timeout_s=config.export_timeout_s,
                                    max_bytes=config.export_max_bytes)  # GATE:export
            except ExportFailed as exc:
                return _terminate(result, "runner-failed", f"export:{exc.detail}")
            except Exception as exc:  # noqa: BLE001 - section 2 gate 8 files any export fault
                return _terminate(result, "runner-failed", f"export:exc:{type(exc).__name__}")

            stage = "slot"
            try:
                with slots.hold(config.max_slots, root=slot_root, repo="rc-responder",
                                run_id=cycle_id, timeout=config.slot_timeout_s):  # GATE:slot
                    stage = "envelope"
                    try:
                        envelope = build_envelope(  # GATE:envelope
                            cycle_id=cycle_id, note_filename=name, sender_code=result.sender,
                            reply_target=result.sender, arrived_on_rc_disk=arrived_iso,
                            delivery_number=delivery_number, grammar=result.grammar,
                            note_bytes=note_bytes,
                        )
                    except NonceCollision:
                        return _terminate(result, "runner-failed", "nonce-collision")

                    stage = "spawn"
                    exe = config.claude_exe
                    if exe is None or not Path(exe).is_file():
                        return _terminate(result, "spawn-failed", "binary-not-found")
                    request = build_request(config, envelope, export_dir, kill_budget, env=child)
                    spawn_res = spawner(request)
                    spawn_detail, parsed = spawn_ok(spawn_res)  # GATE:spawn
                    if parsed is not None:
                        result.m3 = _m3_of(parsed)
                        result.permission_denials = parsed.get("permission_denials")
                    if spawn_detail is not None:
                        result.spawn_attempts = _record_attempt(root, sha)
                        if result.spawn_attempts >= MAX_SPAWN_ATTEMPTS:
                            spawn_detail = f"{spawn_detail}:attempt-cap"
                            _hold_write(result, "status.txt", "attempt-cap")
                        # `timed_out` / `survived_kill` / `kill_skipped` are the
                        # cycle's kill-allowance record (section 3): booleans
                        # the runner owns, coerced here so nothing
                        # model-controlled can reach the hold through them.
                        _hold_write(result, "spawn.json", json.dumps(
                            {"cycle_id": cycle_id, "detail": spawn_detail,
                             "attempts": result.spawn_attempts, "parsed": parsed,
                             "timed_out": bool(spawn_res.timed_out),
                             "survived_kill": bool(spawn_res.survived_kill),
                             "kill_skipped": bool(spawn_res.kill_skipped)}, indent=2))
                        return _terminate(result, "spawn-failed", spawn_detail)
                    proposal = parsed["structured_output"]
            except slots.SlotTimeout:
                result.slot_waits += 1
                return _terminate(result, "runner-failed", "slot-timeout")

            stage = "exhausted"
            if classify_exhausted(proposal):  # GATE:exhausted
                _hold_write(result, "status.txt", "empty-proposal")
                _hold_write(result, "proposal.json", json.dumps(proposal, indent=2))
                result.m4 = {"proposed": 0, "allowed": 0, "executed": 0, "held": 0,
                             "refused": 0, "actions": []}
                _hold_note(result, sha, "exhausted", "empty-proposal")
                return _terminate(result, "exhausted", "empty-proposal")

            stage = "validate"
            cycle = Cycle(reply_targets=reply_targets, root=repo_root)
            decisions = validate_proposal(proposal, cycle)  # GATE:validate
            actions = proposal.get("actions") if isinstance(proposal, dict) else []
            actions = actions if isinstance(actions, list) else []

            # FIRST PASS: judge everything and find the reply. No process runs
            # until a destination exists - output with nowhere to go is never
            # produced, so a proposal carrying measures and no reply costs zero.
            reply_decision = None
            reply_action = None
            saw_reply = False
            runnable: list = []
            for action, decision in zip(actions, decisions):
                raw_kind = action.get("kind") if isinstance(action, dict) else None
                kind = kind_of(raw_kind)
                entry = {"kind": kind, "rule": decision.rule, "allowed": bool(decision.allowed),
                         "executed_or_held": "n/a", "reason": decision.reason,
                         "filter_gates": [], "exit_code": None, "timed_out": False,
                         "kill_skipped": False, "stdout_truncated": False, "wall_ms": None}
                m4_actions.append(entry)
                if raw_kind == "reply":
                    saw_reply = True
                    if decision.allowed and reply_action is None:
                        reply_action = action
                        reply_decision = decision
                    elif reply_decision is None:
                        reply_decision = decision
                if not decision.allowed:
                    entry["executed_or_held"] = "refused"
                elif kind == "measure":
                    runnable.append((action, entry))
                elif kind != "reply":
                    entry["executed_or_held"] = "held"
                    entry["rule"] = "executor:held-this-build"
                    entry["reason"] = "held pending the cited-note corroboration reader"
                    held_actions.append({"kind": kind, "rule": entry["rule"],
                                         "reason": entry["reason"]})

            if reply_action is None:
                refusal = (f"validator:{reply_decision.rule}" if saw_reply and reply_decision
                           else "no-reply-action")
                scrub_reasons(m4_actions)
                result.m4 = _m4_totals(m4_actions)
                _hold_write(result, "status.txt", refusal)
                _hold_write(result, "proposal.json", json.dumps(proposal, indent=2))
                _hold_write(result, "decisions.json",
                            json.dumps(decision_rows(decisions), indent=2))
                _hold_write(result, "reasons.json",
                            json.dumps({"stage": "validator", "detail": refusal}, indent=2))
                _hold_note(result, sha, "validator", refusal)
                return _terminate(result, "refused", refusal, refused_stage="validator")
            model_body = reply_action.get("body") or ""
            targets = list(reply_action.get("targets") or [])

            # SECOND PASS: the executor, in the order the mutant table pins.
            for action, entry in runnable:
                argv = action.get("argv") or []
                stage = "harden"
                rule = harden_measure_argv(argv)  # GATE:harden
                if rule is None:
                    stage = "measure-cap"
                    if executed >= MAX_MEASURES:  # GATE:measure-cap
                        rule = "executor:measure-cap"
                    else:
                        stage = "precheck"
                        rule = precheck_measure(argv, runner=measure,  # GATE:precheck
                                                timeout_s=config.precheck_timeout_s)
                if rule is not None:
                    entry["executed_or_held"] = "held"
                    entry["rule"] = rule
                    entry["reason"] = "held by the executor before any process ran"
                    held_actions.append({"kind": entry["kind"], "rule": rule,
                                         "reason": entry["reason"]})
                    continue

                stage = "measure"
                mres = measure(list(argv), timeout_s=config.measure_timeout_s)  # GATE:measure
                executed += 1
                stage = "scrub"
                text, count = scrub_output(mres.stdout)  # GATE:scrub
                result.scrub_count += count
                entry.update({"executed_or_held": "executed", "exit_code": mres.exit_code,
                              "timed_out": bool(mres.timed_out),
                              "kill_skipped": bool(mres.kill_skipped),
                              "stdout_truncated": bool(mres.stdout_truncated),
                              "wall_ms": mres.wall_ms})
                measurements.append({"argv": list(argv), "stdout": text,
                                     "exit_code": mres.exit_code, "timed_out": mres.timed_out,
                                     "wall_ms": mres.wall_ms,
                                     "stdout_truncated": mres.stdout_truncated})

        stage = "reason-scrub"
        scrub_reasons(m4_actions)  # GATE:reason-scrub
        result.m4 = _m4_totals(m4_actions)

        stage = "assemble"
        # RM-387: the RAW name, as the stdin envelope already carries it, and
        # for the same reason - both are reachable only after gate 6, where the
        # name has passed `NOTE_NAME_RE` and is ASCII, `[A-Za-z0-9._-]` and
        # within `NOTE_NAME_MAX`. `result.note` is the ROW's projection, capped
        # at 80 to satisfy `ROW_NOTE_RE`, and the row's bound is not the body's
        # bound: spending it here showed the sender their own filename clipped.
        # The BOUNCE keeps `safe_name` on BOTH its halves deliberately: it is
        # the one body that must also serve a name which never passed the
        # grammar (`refused / name-grammar` bounces from gate 6 itself), and
        # one template reading one runner-owned field is worth more there than
        # showing a post-gate-6 sender the last 50 characters of their name.
        assembled = assemble_body(  # GATE:assemble
            grammar=result.grammar, cycle_id=cycle_id, note_filename=name,
            delivery_number=delivery_number, budget=agreement["hop_budget"],
            model_body=model_body, measurements=measurements, held=held_actions,
            arrived_iso=arrived_iso,
        )

        stage = "filter"
        hits = filter_body(assembled, model_body, targets, reply_targets, result.grammar)  # GATE:filter
        if hits:
            for entry in m4_actions:
                if entry["kind"] == "reply":
                    entry["filter_gates"] = list(hits)
            result.m4 = _m4_totals(m4_actions)
            _hold_write(result, "status.txt", "filter")
            _hold_write(result, "draft.md", assembled)
            _hold_write(result, "reasons.json",
                        json.dumps({"stage": "filter", "gates": hits}, indent=2))
            _hold_write(result, "proposal.json", json.dumps(proposal, indent=2))
            _hold_write(result, "decisions.json", json.dumps(decision_rows(decisions), indent=2))
            _hold_note(result, sha, "filter", "filter:" + ",".join(hits))
            return _terminate(result, "refused", "filter:" + ",".join(hits), refused_stage="filter")

        filename = reply_filename(ts, name)
        result.m5 = {"tag": assembled.splitlines()[0], "filename": filename}

        stage = "stop-late"
        if is_stopped(root):  # GATE:stop-late
            _hold_write(result, "status.txt", "stop_flag_late")
            _hold_write(result, "draft.md", assembled)
            return _terminate(result, "disarmed", "stop_flag_late", disarmed_by="stop_flag_late")

        stage = "deliver"
        dest = Path(participants[result.sender])
        outcome = _deliver(result, dest, filename, assembled, name, agreement, arrival, ts)  # GATE:deliver
        if outcome is not None:
            _hold_write(result, "draft.md", assembled)
            return outcome

        return _terminate(result, "delivered",
                          f"delivery={delivery_number} of {agreement['hop_budget']}")
    except Exception as exc:  # noqa: BLE001 - the one-funnel principle, section 2
        return _terminate(result, "runner-failed", f"exception:{stage}:{type(exc).__name__}")
    finally:
        _finish(result)  # GATE:finish


def _m4_totals(actions: list) -> dict:
    return {
        "proposed": len(actions),
        "allowed": sum(1 for a in actions if a["allowed"]),
        "executed": sum(1 for a in actions if a["executed_or_held"] == "executed"),
        "held": sum(1 for a in actions if a["executed_or_held"] == "held"),
        "refused": sum(1 for a in actions if a["executed_or_held"] == "refused"),
        "actions": actions,
    }


def deliver_link(tmp: Path, dest: Path) -> None:
    """`os.link`, never `os.rename`.

    The content is complete at the instant the final name appears, and NTFS and
    POSIX both raise FileExistsError - `os.replace` silently overwrites on
    POSIX, which is where CI runs.
    """
    os.link(tmp, dest)


def _deliver(result: CycleResult, dest: Path, filename: str, assembled: str, note_name: str,
             agreement: Mapping[str, Any], arrival, ts: datetime) -> Optional[CycleResult]:
    """Steps 2 to 8 of section 7. Returns None on success, a terminated result otherwise."""
    outbox = outbox_dir(result.root, result.cycle_id)
    outbox.mkdir(parents=True, exist_ok=True)
    (outbox / filename).write_text(assembled, encoding="ascii", newline="\n")

    record_responded(result.root, note_name)

    entry = {"cycle_id": result.cycle_id, "agreement_id": result.agreement_id,
             "filename": filename, "target_code": result.sender, "ts": result.ts,
             "status": "attempted", "dry": bool(result.dry)}
    _append_line(deliveries_path(result.root), entry)

    tmp = _hidden_scratch(dest, filename)
    final = dest / filename
    payload = assembled.encode("ascii")
    try:
        with open(tmp, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        deliver_link(tmp, final)
    except FileExistsError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        return _terminate(result, "refused", "destination-exists", refused_stage="destination")
    except OSError as exc:
        with contextlib.suppress(OSError):
            tmp.unlink()
        return _terminate(result, "runner-failed",
                          f"delivery:{type(exc).__name__}:{exc.errno}")
    with contextlib.suppress(OSError):
        tmp.unlink()

    reply_stat = final.stat()
    digest = hashlib.sha256(payload).hexdigest()
    done = dict(entry)
    done.update({"status": "delivered", "sha256": digest, "st_mtime": reply_stat.st_mtime})
    _append_line(deliveries_path(result.root), done)
    result.delivery = {"target_code": result.sender, "sha256": digest,
                       "st_mtime": reply_stat.st_mtime}
    result.delivered = delivered_count(result.root, result.agreement_id)

    created = getattr(arrival, "st_birthtime", None) or arrival.st_ctime
    result.note_arrival = {"st_mtime": arrival.st_mtime, "st_birthtime_or_ctime": created,
                           "basis": NOTE_ARRIVAL_BASIS}
    result.reply = {"st_mtime": reply_stat.st_mtime}
    result.m2 = reply_stat.st_mtime - arrival.st_mtime
    result.m2_basis_skew_s = arrival.st_mtime - created
    # `future-arrival` is checked FIRST: a sender can `os.utime` the note, and a
    # negative M2 caused by a forward stamp is better named by its cause.
    if arrival.st_mtime > ts.timestamp() + 60:
        result.m2_flag = "future-arrival"
    elif result.m2 < 0:
        result.m2_flag = "negative"
    return None


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def _default_spawner(env: Mapping[str, str]) -> "Spawner":
    """The ONE code line naming the real spawner. Armed by one variable only."""
    if env.get("RC_RESPONDER_REAL_SPAWN") == "1":
        return real_spawner
    raise RealSpawnDisabled(
        "a real spawn was defaulted to but not armed; set RC_RESPONDER_REAL_SPAWN=1 "
        "in the __main__ block, never in a test"
    )


@contextlib.contextmanager
def _default_singleton():
    with winmutex.hold(MUTEX_NAME, timeout=0.0) as token:
        yield token


def _load_config(parent_env: Mapping[str, str]) -> RunnerConfig:
    config = RunnerConfig()
    config.git_exe = shutil.which("git", path=parent_env.get("PATH")) or "git"
    config.claude_exe, config.spawn_exe_source = resolve_claude_exe(config, parent_env)
    return config


def _load_max_slots(repo_root) -> int:
    try:
        # utf-8-sig: a hand-saved (BOM) config is read (S144-P-1290)
        data = json.loads((Path(repo_root) / "ops" / "loop" / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return 2
    value = data.get("max_concurrent_lanes") if isinstance(data, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 2


def _consume_dry_flag(root) -> tuple:
    """Unlink FIRST, so a crash costs one dry tick and never a repeat."""
    flag = _runtime(root) / DRY_FLAG_NAME
    if not flag.exists():
        return False, None
    try:
        scratch = flag.read_text(encoding="utf-8").strip()
    except OSError:
        scratch = ""
    with contextlib.suppress(OSError):
        flag.unlink()
    return True, (scratch or None)


def _enter_dry_world(scratch_dir) -> dict:
    """Build the section 13 scratch world and return the `run_once` arguments."""
    scratch = Path(scratch_dir)
    root = scratch / "rc"
    (root / "ops" / "runtime").mkdir(parents=True, exist_ok=True)
    inbox = root / "moon_sync_inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    sibling = scratch / "Sibling RSC" / "moon_sync_inbox"
    sibling.mkdir(parents=True, exist_ok=True)
    note = inbox / "2026-09-07-2200-from-RSC-dry-cycle.md"
    if not note.exists():
        note.write_text(
            "Please report `git rev-parse --short origin/main` and "
            "`git ls-remote --heads origin` for the record.\n",
            encoding="ascii", newline="\n")
    opened = datetime.now() - timedelta(minutes=1)
    agreement = {
        "counterparties": ["RSC"], "note": note.name,
        "window_open": _iso(opened), "window_close": _iso(opened + timedelta(hours=1)),
        "hop_budget": 1, "grammar": GRAMMAR_A5,
        "expires": _iso(opened + timedelta(hours=2)),
        "model": MODEL, "contract_version": CHANNEL_VERSION,
        "authored_by": "operator", "authored_at": _iso(datetime.now()),
    }
    agreement_path(root).write_text(json.dumps(agreement, indent=2), encoding="ascii", newline="\n")
    return {"root": root, "inbox": inbox, "participants": {"RSC": sibling}}


def _schema_rejection_probe(config: RunnerConfig, spawner, parent_env, cwd) -> dict:
    """Interactive only: one extra spawn under an unsatisfiable schema.

    Two 120 s spawns in one task invocation would approach the execution time
    limit, so the flag-file path never runs this.
    """
    envelope = build_envelope(
        cycle_id="probe", note_filename="probe.md", sender_code="RSC", reply_target="RSC",
        arrived_on_rc_disk=_iso(datetime.now()), delivery_number=0, grammar=GRAMMAR_A5,
        note_bytes=b"Return a proposal.\n")
    request = build_request(config, envelope, cwd, KillBudget(), env=child_env(parent_env))
    res = spawner(request)
    return {"exit_code": res.exit_code, "stdout": res.stdout[:2000].decode("ascii", "backslashreplace")}


# ---------------------------------------------------------------------------
# The section 13 dry-cycle report
#
# Built from what the cycle ALREADY produced - the `CycleResult`, the
# `SpawnRequest` the recording seam saw, and the START/END pair and row the
# cycle wrote. It re-runs nothing and starts no second session: its only child
# processes are one `<exe> --version` and two git reads, all through ONE
# injected seam so no test can create a process. Printed by `--dry-cycle` only;
# the flag-file path the task fires stays silent and single-spawn.
# ---------------------------------------------------------------------------


def _dry_expected_tail(config: RunnerConfig) -> list:
    """The argv tail, spelled out FROM LITERALS - the same list as the arm.

    Deliberately not read out of `inbox_responder_spawn`: an expectation
    imported from the module it checks cannot fail when that module changes.
    Only the two long constants and the two configured values are read.
    """
    return [
        "-p", "--restricted", "--tools", "Read,Glob,Grep", "--strict-mcp-config",
        "--setting-sources", "project,local", "--no-session-persistence", "--max-turns", str(config.max_turns),
        "--model", config.model, "--output-format", "json",
        "--json-schema", PROPOSAL_SCHEMA, "--system-prompt", SYSTEM_PROMPT,
    ]


def _elide(value: object) -> str:
    """A long constant prints as its length and digest; anything short prints whole."""
    text = str(value)
    if len(text) <= DRY_REPORT_ELIDE_OVER:
        return text
    digest = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:12]
    return f"<len={len(text)} sha12={digest}>"


def _digest_path(path) -> str:
    """One string for a file's bytes, or for a directory's listing AND contents."""
    path = Path(path)
    if not path.exists():
        return "absent"
    if path.is_file():
        raw = path.read_bytes()
        return f"file:{len(raw)}:{hashlib.sha256(raw).hexdigest()}"
    parts = []
    for child in sorted(path.rglob("*")):
        try:
            size = child.stat().st_size
        except OSError:
            continue
        digest = ""
        if child.is_file():
            try:
                digest = hashlib.sha256(child.read_bytes()).hexdigest()
            except OSError:
                digest = "unreadable"
        parts.append(f"{child.relative_to(path)}|{size}|{digest}")
    return "dir:" + hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


# The first bytes of every row `rc_facts.record_invocation` writes: `json.dumps`
# of a dict whose first key is `ts`, with compact separators.
HOOK_ROW_PREFIX = b'{"ts":"'


def _read_bytes_or_none(path) -> Optional[bytes]:
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def child_session_of(recorder: "RecordingSpawner"):
    """The `own_sessions` argument for `hook_log_violations`, from one recorded spawn.

    No spawn at all -> `frozenset()`: no child existed, so no hook row can be
    ours. A spawn whose JSON result carries a non-empty string `session_id` ->
    that one id. A spawn whose result carries none (unparseable stdout, a CLI
    that stopped reporting it) -> None, the CONSERVATIVE answer: a child ran
    and its rows cannot be told apart, so none is disowned.
    """
    result = getattr(recorder, "result", None)
    if result is None:
        return frozenset()
    try:
        loaded = json.loads(bytes(result.stdout or b"").decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return None
    sid = loaded.get("session_id") if isinstance(loaded, dict) else None
    if isinstance(sid, str) and sid.strip():
        return frozenset({sid})
    return None


def _hook_log_lines(raw: bytes | None) -> list:
    """Split the log into lines, less the blank ones two fires ending one half row leave."""
    return [line for line in (raw or b"").splitlines(keepends=True) if line != b"\n"]


def hook_log_violations(before: Optional[bytes], after: Optional[bytes],
                        own_pids, own_sessions) -> list:
    """What moved in one hook log that a FOREIGN hook fire cannot explain (RM-434).

    `ops/runtime/hook_invocations.jsonl` has exactly one writer,
    `tools/rc_facts.py` `record_invocation`, and every Claude Code hook fire from
    ANY live session on the box reaches it as its own process. A whole-file
    digest compare therefore cannot tell "this cycle wrote the log" from
    "another session's hook fired mid-check", and went red on the second. A
    foreign fire can do exactly two things to the file:

    - append one compact-JSON row carrying `pid` = the WRITING process, via one
      `_append_atomic` call, so a reader may briefly see an unterminated tail
      beginning with `HOOK_ROW_PREFIX`. The call first ends a half row already
      in the log, so that half may gain its newline, and two fires doing so at
      once leave a blank line;
    - trim the HEAD once the file passes `rc_facts._LOG_KEEP` rows.

    Everything else is a violation: a row whose pid is in `own_pids`, a row whose
    `session` is in `own_sessions`, a row with no integer pid, a non-record line
    or unterminated non-record tail, a deleted log, a removed row outside a head
    trim, or a head trim leaving fewer rows than `rc_facts` keeps. Same rule as
    the test-side guard of `43a7ab9ae`, which now delegates here.

    WHY SESSION AND NOT PID for a spawned child: `record_invocation` stamps the
    pid of the short-lived HOOK process, which is neither this process nor the
    spawned CLI, so a hook fired BY the child never matches a pid. It does carry
    the child's `session`, taken from the hook payload. `own_sessions` is the
    set of session ids this caller owns (compared after the same `_FIELD_MAX`
    clip `record_invocation` applies); `None` means a child ran whose session id
    is unknown, and then EVERY appended row, a mid-write tail included, is a
    violation - the conservative behaviour, never a silent pass. A caller that
    spawned nothing passes `frozenset()`.

    Pid attribution still catches a row written in THIS process (an in-process
    `record_invocation`); session attribution is what catches the child.

    A row with a null, empty or blank `session` appended while a child of KNOWN
    session ran is also a violation: `record_invocation` writes a null session
    when it cannot read the hook's stdin, so a child hook in that state carries
    nothing to match and is not disowned. With no child (`frozenset()`) such a
    row stays tolerated, so the test-side fixture keeps the foreign-fire rule.

    RESIDUAL, INTENTIONAL: a row carrying some OTHER non-empty session id is
    ignored. That is exactly what another live session's hook looks like, and
    ignoring it is the flake fix; a process the child starts under a NEW session
    of its own would look the same and is not caught here.
    """
    pids = {int(p) for p in own_pids}
    unknown_child = own_sessions is None
    sessions = set() if unknown_child else {str(s)[:_FIELD_MAX] for s in own_sessions}
    if after is None:
        return ["the log was deleted"] if before is not None else []
    old = _hook_log_lines(before)
    # A row mid-write, or cut short for good, when the first snapshot was taken.
    half = old.pop() if old and not old[-1].endswith(b"\n") else None
    new = _hook_log_lines(after)
    if half is not None and half + b"\n" in new:
        new.remove(half + b"\n")
    problems: list = []
    remaining = Counter(old)
    appended = []
    for index, line in enumerate(new):
        if remaining[line] > 0:
            remaining[line] -= 1
        else:
            appended.append((index, line))
    removed = sum(remaining.values())
    if removed:
        if +remaining != Counter(old[:removed]):
            problems.append(f"{removed} existing row(s) removed from outside the head")
        elif len(new) < _LOG_KEEP:
            problems.append(f"head trimmed to {len(new)} rows, under the "
                            f"{_LOG_KEEP} rc_facts keeps")
    for index, line in appended:
        if index == len(new) - 1 and not line.endswith(b"\n"):
            if not line.startswith(HOOK_ROW_PREFIX):
                problems.append(f"unterminated non-record tail {line[:60]!r}")
            elif unknown_child:
                problems.append(f"row mid-write while a child of unknown session ran "
                                f"{line[:60]!r}")
            continue
        try:
            rec = json.loads(line)
        except (ValueError, RecursionError):
            problems.append(f"non-record line {line[:60]!r}")
            continue
        if not isinstance(rec, dict):
            problems.append(f"non-record line {line[:60]!r}")
            continue
        row_pid = rec.get("pid")
        row_session = rec.get("session")
        if not isinstance(row_pid, int) or isinstance(row_pid, bool):
            problems.append(f"row with no integer pid {line[:60]!r}")
        elif row_pid in pids:
            problems.append(f"row written by this process (pid {row_pid}) {line[:60]!r}")
        elif isinstance(row_session, str) and row_session in sessions:
            problems.append(f"row from the spawned child's session {row_session!r} "
                            f"(hook pid {row_pid})")
        elif sessions and not (isinstance(row_session, str) and row_session.strip()):
            problems.append(f"row with no session while the spawned child ran "
                            f"(pid {row_pid}) {line[:60]!r}")
        elif unknown_child:
            problems.append(f"row appended while a child of unknown session ran "
                            f"(pid {row_pid}) {line[:60]!r}")
    return problems


def live_surface_digests(live_root, participants: Mapping[str, Any]) -> dict:
    """Every live surface the dry cycle must leave byte-unchanged. Reads only.

    Taken once before the cycle and once after; the report compares the two.
    Nothing here writes, creates or even stats a path it did not name.

    `hook_log` is the exception to "digest": it carries the RAW bytes (or None
    when absent), because other live sessions append to that file mid-check and
    only the rows themselves can be attributed by pid (`hook_log_violations`).
    """
    rt = _runtime(live_root)
    surfaces = {
        "answered": responder_state_path(live_root),
        "held": rt / HELD_DIR_NAME,
        "outbox": rt / OUTBOX_DIR_NAME,
        "deliveries": rt / DELIVERIES_NAME,
        "agreement": rt / AGREEMENT_NAME,
    }
    for code, inbox in sorted(participants.items()):
        surfaces[f"sibling:{code}"] = Path(inbox)
    digests: dict = {"hook_log": _read_bytes_or_none(rt / "hook_invocations.jsonl")}
    digests.update({key: _digest_path(path) for key, path in surfaces.items()})
    return digests


class DryReport:
    """Printed lines plus a PASS/FAIL tally, so a failed dry cycle exits non-zero."""

    def __init__(self) -> None:
        self.lines: list = []
        self.passed = 0
        self.failed = 0

    def head(self, text: str) -> None:
        self.lines.append(text)

    def say(self, label: str, value: object, *, elide: bool = False) -> None:
        """`elide` is for the two multi-kilobyte argv constants ONLY.

        A path, a sha or a measurement prints WHOLE: the arming note quotes
        these lines, and a digest where a filename belongs is not evidence.
        """
        self.lines.append(f"  {label}: {_elide(value) if elide else value}")

    def check(self, name: str, ok: object, detail: object) -> bool:
        verdict = bool(ok)
        if verdict:
            self.passed += 1
        else:
            self.failed += 1
        self.lines.append(f"{'PASS' if verdict else 'FAIL'} {name}: {detail}")
        return verdict

    def summary(self) -> None:
        self.lines.append(f"SUMMARY: PASS {self.passed} FAIL {self.failed}")


class RecordingSpawner:
    """Wraps the real spawner so the report can read the request that was built.

    It calls the wrapped spawner exactly once per call and adds no spawn of its
    own; without it the `SpawnRequest` never leaves `run_once`.
    """

    def __init__(self, inner: "Spawner") -> None:
        self.inner = inner
        self.request = None
        self.result = None
        self.calls = 0

    def __call__(self, request):
        self.calls += 1
        self.request = request
        self.result = self.inner(request)
        return self.result


def _dry_proc_runner(parent_env: Mapping[str, str]):
    """The report's ONE process seam: the API key is popped here too."""
    env = child_env(parent_env)

    def _run(argv, *, cwd, stdin_bytes, timeout_s):
        return popen_capture(list(argv), cwd=cwd, env=env, stdin_bytes=stdin_bytes,
                             timeout_s=timeout_s, kill_budget=KillBudget())

    return _run


def _cli_version(config: RunnerConfig, proc_runner) -> str:
    if config.claude_exe is None:
        return "unresolved"
    res = proc_runner([str(config.claude_exe), "--version"], cwd=Path(config.claude_exe).parent,
                      stdin_bytes=b"", timeout_s=DRY_REPORT_PROC_TIMEOUT_S)
    text = res.stdout.decode("ascii", "backslashreplace").strip()
    return text.split()[0] if text else f"<no output, exit {res.exit_code}>"


def _origin_main_sha12(config: RunnerConfig, repo_root, proc_runner) -> str:
    res = proc_runner([str(config.git_exe), "rev-parse", "origin/main"], cwd=repo_root,
                      stdin_bytes=b"", timeout_s=DRY_REPORT_PROC_TIMEOUT_S)
    if res.exit_code != 0:
        return ""
    return res.stdout.decode("ascii", "backslashreplace").strip()[:12]


def _export_ignored_paths(config: RunnerConfig, export_dir, repo_root, proc_runner) -> list:
    """The `export_is_clean` predicate in ONE process instead of one per path.

    `export_is_clean` runs a `check-ignore -q` per path because `-q` takes a
    single pathname; over a 4700-file export that is minutes of process churn.
    `--stdin` answers the same question in one call: exit 0 and the ignored
    paths on stdout, exit 1 when nothing matched.

    RM-861: `-z` makes both directions NUL-separated, so an ignored path comes
    back as itself (not C-quoted under core.quotePath) and a path carrying a
    newline or opening with `"` is checked whole, as `-q -- <path>` checks it.
    """
    export_dir = Path(export_dir)
    rels = sorted(str(p.relative_to(export_dir)).replace("\\", "/")
                  for p in export_dir.rglob("*") if p.is_file())
    if not rels:
        return ["<the export directory holds no files>"]
    res = proc_runner([str(config.git_exe), "check-ignore", "-z", "--stdin"], cwd=repo_root,
                      stdin_bytes="".join(r + "\0" for r in rels).encode("utf-8", "surrogatepass"),
                      timeout_s=DRY_REPORT_PROC_TIMEOUT_S)
    if res.exit_code == 1:
        return []
    if res.exit_code != 0:
        return [f"<check-ignore exited {res.exit_code}>"]
    return [p for p in res.stdout.decode("utf-8", "replace").split("\0") if p]


def _jsonl(path) -> list:
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(payload, dict):
            out.append(payload)
    return out


def _dry_facts(rep: DryReport, result: CycleResult, config: RunnerConfig, world: Mapping,
               recorder: RecordingSpawner, parsed: Mapping, version: str, sha12: str,
               delivered_path) -> None:
    """The `Prints:` paragraph of section 13, in its own order."""
    rep.head("=== RC inbox responder: dry-cycle report (section 13) ===")
    rep.say("cycle_id", result.cycle_id)
    rep.say("cli_version", version)
    rep.say("cli_version_pin", PINNED_CLI_VERSION)
    rep.say("claude_exe", config.claude_exe)
    rep.say("exe_source", config.spawn_exe_source)
    rep.say("export_dir", recorder.request.cwd if recorder.request is not None else "<no spawn>")
    rep.say("export_sha12", sha12 or "<git rev-parse origin/main failed>")
    argv = list(recorder.request.argv) if recorder.request is not None else []
    for index, item in enumerate(argv):
        rep.say(f"argv[{index}]", item, elide=True)
    if not argv:
        rep.say("argv[0]", "<no spawn request was built>")
    spawn = recorder.result
    rep.say("spawn_exit", getattr(spawn, "exit_code", None))
    rep.say("subtype", parsed.get("subtype"))
    rep.say("terminal_reason", parsed.get("terminal_reason"))
    rep.say("num_turns", parsed.get("num_turns"))
    rep.say("cost_notional", parsed.get("total_cost_usd"))
    rep.say("spawn_attempts", result.spawn_attempts)
    rep.say("budget_consumed", result.budget_consumed)
    rep.say("m1", json.dumps(_m1(result.grammar, result.agreement_id, result.delivered)))
    actions = list((result.m4 or {}).get("actions") or [])
    rep.say("m4_totals", {k: v for k, v in (result.m4 or {}).items() if k != "actions"})
    for index, entry in enumerate(actions):
        rep.say(f"action[{index}]",
                f"kind={entry.get('kind')} allowed={entry.get('allowed')} "
                f"rule={entry.get('rule')} disposition={entry.get('executed_or_held')} "
                f"exit={entry.get('exit_code')} reason={entry.get('reason')}")
    if not actions:
        rep.say("action[0]", "<the cycle produced no action verdicts>")
    rep.say("filter_gates",
            sorted({g for entry in actions for g in (entry.get("filter_gates") or [])}) or "none")
    rep.say("termination", f"{result.termination} / {result.termination_detail}")
    rep.say("refused_stage", result.refused_stage)
    rep.say("delivered_path", delivered_path or "<nothing delivered>")
    rep.say("m2_arrival_to_reply_s", result.m2)
    rep.say("m2_note_st_mtime", (result.note_arrival or {}).get("st_mtime"))
    rep.say("m2_reply_st_mtime", (result.reply or {}).get("st_mtime"))
    rep.say("m2_flag", result.m2_flag)
    rep.say("m2_basis_skew_s", result.m2_basis_skew_s)


def dry_cycle_report(*, result: CycleResult, config: RunnerConfig, world: Mapping,
                     recorder: RecordingSpawner, live_root, live_participants: Mapping,
                     live_before: Mapping, repo_root, log_root, proc_runner) -> DryReport:
    """The section 13 printout and its PASS/FAIL list. Writes nothing."""
    rep = DryReport()
    request = recorder.request
    parsed: dict = {}
    if recorder.result is not None:
        with contextlib.suppress(ValueError, RecursionError):
            loaded = json.loads(recorder.result.stdout.decode("utf-8", "replace"))
            parsed = loaded if isinstance(loaded, dict) else {}

    version = _cli_version(config, proc_runner)
    sha12 = _origin_main_sha12(config, repo_root, proc_runner)
    sibling_inbox = Path(world["participants"][result.sender]) if result.sender in world[
        "participants"] else None
    filename = (result.m5 or {}).get("filename")
    delivered_path = (sibling_inbox / filename) if (sibling_inbox and filename) else None
    _dry_facts(rep, result, config, world, recorder, parsed, version, sha12, delivered_path)

    rep.head("--- checks ---")
    rep.check("cli-version", version == PINNED_CLI_VERSION,
              f"read {version!r}, pin {PINNED_CLI_VERSION!r}"
              + ("" if version == PINNED_CLI_VERSION else
                 " - every argv flag and result key in section 3 was measured on the pin"
                 " and must be re-measured on this version before the runner is armed"))

    expected_argv = ([str(config.claude_exe), *_dry_expected_tail(config)]
                     if config.claude_exe is not None else [])
    got_argv = list(request.argv) if request is not None else []
    rep.check("argv", bool(expected_argv) and got_argv == expected_argv,
              f"{len(got_argv)} elements, equal to [exe] + EXPECTED_TAIL: "
              f"{got_argv == expected_argv}")

    env = dict(request.env) if request is not None else None
    rep.check("api-key-absent", env is not None and "ANTHROPIC_API_KEY" not in env,
              "ANTHROPIC_API_KEY absent from SpawnRequest.env"
              if env is not None and "ANTHROPIC_API_KEY" not in env
              else "the key is present in the child env, or no request was built")

    ignored = _export_ignored_paths(config, request.cwd, repo_root,
                                   proc_runner) if request is not None else ["<no spawn>"]
    expected_cwd = (_runtime(world["root"]) / "responder_export" / sha12) if sha12 else None
    cwd_ok = request is not None and expected_cwd is not None and Path(request.cwd) == expected_cwd
    rep.check("spawn-cwd-and-export-clean", cwd_ok and not ignored,
              f"cwd={request.cwd if request is not None else None} "
              f"expected={expected_cwd} ignored_paths={ignored[:5]}")

    rep.check("termination-delivered", result.termination == "delivered",
              f"{result.termination} / {result.termination_detail}")

    body = ""
    if delivered_path is not None and delivered_path.is_file():
        body = delivered_path.read_text(encoding="utf-8", errors="replace")
    ascii_ok = bool(body) and body.isascii()
    tag_ok = bool(body) and body.splitlines()[:1] == [(result.m5 or {}).get("tag")]
    hop_absent = bool(body) and re.search(HOP_WORD_RE, body) is None
    rep.check("delivered-file-shape", ascii_ok and tag_ok and hop_absent,
              f"ascii={ascii_ok} tag_on_line_1={tag_ok} hop_absent={hop_absent}")

    entries = sorted(_inbox_entries(sibling_inbox)) if sibling_inbox is not None else []
    rep.check("sibling-inbox-entries", len(entries) == 1, f"{len(entries)}: {entries}")

    live_after = live_surface_digests(live_root, live_participants)
    moved = sorted(k for k in live_before if live_before[k] != live_after.get(k))
    own_sessions = child_session_of(recorder)
    hook_problems = hook_log_violations(live_before.get("hook_log"),
                                        live_after.get("hook_log"), {os.getpid()},
                                        own_sessions)
    rep.check("hook-log-unchanged", not hook_problems,
              f"rows of {_runtime(live_root) / 'hook_invocations.jsonl'} attributable to "
              f"this process (pid {os.getpid()}) or the spawned child (session "
              f"{'unknown' if own_sessions is None else sorted(own_sessions) or 'none'}), "
              f"other sessions' rows excluded: "
              f"{hook_problems[:3] if hook_problems else 'none'}")
    state_keys = ("answered", "held", "outbox", "deliveries", "agreement")
    rep.check("live-state-unchanged", not [k for k in state_keys if k in moved],
              f"guarded {list(state_keys)}, moved {[k for k in moved if k in state_keys]}")
    sibling_keys = sorted(k for k in live_before if k.startswith("sibling:"))
    rep.check("sibling-inboxes-unchanged",
              bool(sibling_keys) and not [k for k in sibling_keys if k in moved],
              f"guarded {sibling_keys}, moved {[k for k in moved if k.startswith('sibling:')]}"
              + ("" if sibling_keys else
                 " - NO real sibling inbox resolved, so nothing was actually guarded"))

    mine = [x for x in _jsonl(invocations_path(log_root)) if x.get("cycle_id") == result.cycle_id]
    phases = [x.get("phase") for x in mine]
    rep.check("one-start-one-end",
              phases == ["start", "end"] and all(x.get("dry") is True for x in mine),
              f"phases={phases} dry={[x.get('dry') for x in mine]} cycle_id={result.cycle_id}")

    rows = [x for x in _jsonl(metrics_path(log_root)) if x.get("cycle_id") == result.cycle_id]
    rep.check("one-row", len(rows) == 1 and rows[0].get("dry") is True,
              f"{len(rows)} row(s) with this cycle_id, dry={[x.get('dry') for x in rows]}")

    rep.summary()
    return rep


def main(argv=None, *, run=run_once, spawner=None, export=None, singleton=None,
         log_root=None, parent_env=None, proc_runner=None) -> int:
    """Resolve everything the cycle may not resolve, then run exactly one cycle."""
    args = list(argv or [])
    now = datetime.now
    cycle_id = new_cycle_id(now)
    parent_env = parent_env if parent_env is not None else dict(os.environ)
    log_root = Path(log_root) if log_root is not None else ROOT
    holder = singleton if singleton is not None else _default_singleton
    ts = _iso(now())
    pid = os.getpid()

    def _pair(termination: str, detail: str, is_dry: bool = False) -> None:
        """The pair `main` writes only when it never reached `run_once`."""
        log_start(log_root, cycle_id, is_dry, ts, pid)
        log_end(log_root, {"ts": ts, "event": EVENT_NAME, "phase": "end", "cycle_id": cycle_id,
                           "agreement_id": None, "agreement_state": "not_loaded", "dry": is_dry,
                           "pid": pid, "termination": termination, "termination_detail": detail,
                           "refused_stage": None, "note": None, "note_sha12": None,
                           "sender": None})

    dry = False
    stage = "singleton"
    try:
        cm = holder()
        with cm as token:
            if token is None:
                _pair("mutex-unavailable", "mutex-unavailable")
                return 3

            try:
                stage = "config"
                config = _load_config(parent_env)
                stage = "participants"
                participants, dropped = load_participants(ROOT)
                stage = "dry-flag"
                scratch = None
                if "--dry-cycle" in args:
                    dry = True
                    scratch = args[args.index("--scratch") + 1] if "--scratch" in args else None
                else:
                    dry, scratch = _consume_dry_flag(ROOT)
                stage = "loop-config"
                config.max_slots = _load_max_slots(ROOT)
                stage = "spawner"
                if spawner is None:
                    spawner = _default_spawner(os.environ)
                if export is None:
                    export = ensure_export
            except BaseException as exc:  # noqa: BLE001 - section 9: no prelude failure is silent
                cls = type(exc).__name__
                # RM-388 companion audit, RSC refutation 3. These two writes
                # are attempted INDEPENDENTLY. Sequential, an OSError in the
                # first - `mkdir` under an `ops/runtime` that exists as a FILE
                # raises WinError 183 - left the invocation pair written, the
                # row missing, and the crash unreported by the one handler
                # whose contract is that no prelude failure is silent. If BOTH
                # fail nothing can be recorded at all and the exit code is the
                # only signal left; that is the floor, not a reason to let one
                # failure eat the other.
                recorded = False
                with contextlib.suppress(OSError):
                    _pair("runner-failed", f"prelude:{stage}:{cls}", dry)
                    recorded = True
                try:
                    _append_metrics_row(log_root, prelude_row(cycle_id, ts, pid, stage, cls, dry))
                except OSError:
                    # NEITHER write landed, so exit 2 would claim a prelude
                    # failure was recorded when nothing was. Stay as loud as
                    # this was before the split: let it out.
                    if not recorded:
                        raise
                return 2

            if "--probe" in args:
                for code, path in sorted(participants.items()):
                    print(f"{code} -> {path}")
                print(f"dropped: {dropped or 'none'}")
                print(f"claude_exe: {config.claude_exe} ({config.spawn_exe_source})")
                return 0

            world = {"root": ROOT, "inbox": ROOT / "moon_sync_inbox", "participants": participants}
            if dry and scratch:
                world = _enter_dry_world(scratch)

            # The report reads the SpawnRequest, so the seam is wrapped - never a
            # second spawn, and only on the interactive path: the task's flag-file
            # tick keeps passing the injected spawner through by identity.
            reporting = "--dry-cycle" in args
            recorder = RecordingSpawner(spawner) if reporting else None
            live_before = live_surface_digests(ROOT, participants) if reporting else {}

            # FLEET-KIT v7 item 13: live fires only, like write_idle below - a
            # dry cycle describes a scratch world and must not move live files.
            if not dry:
                fire_checklist(log_root, cycle_id)

            result = run(cycle_id=cycle_id, root=world["root"], repo_root=ROOT,
                         inbox=world["inbox"], participants=world["participants"],
                         spawner=spawner if recorder is None else recorder,
                         parent_env=parent_env, now=now,
                         measure_runner=default_measure_runner, export=export, slot_root=None,
                         config=config, dry=dry, log_root=log_root)

            # FLEET-KIT-v1 step 5: between ticks the live status file says
            # "Idle" and names the next tick. Live ticks only - a dry cycle
            # describes a scratch world - and a status fault never costs the
            # tick that wrote it.
            if not dry:
                fire_checklist(log_root, cycle_id, done=True,
                               termination=getattr(result, "termination", None))
                with contextlib.suppress(Exception):
                    fleet_route.write_idle(POLL_INTERVAL_S)

            failed = 0
            if reporting:
                report = dry_cycle_report(
                    result=result, config=config, world=world, recorder=recorder,
                    live_root=ROOT, live_participants=participants, live_before=live_before,
                    repo_root=ROOT, log_root=log_root,
                    proc_runner=proc_runner or _dry_proc_runner(parent_env))
                for line in report.lines:
                    print(line)
                failed = report.failed
            if "--dry-cycle" in args:
                print(_schema_rejection_probe(config, spawner, parent_env, ROOT))
            # A FAIL line must not reach a caller that reads only the exit code.
            return 1 if failed else 0
    except winmutex.MutexTimeout:
        _pair("overlap", "overlap")
        return 3


if __name__ == "__main__":  # pragma: no cover - the one arming site
    os.environ["RC_RESPONDER_REAL_SPAWN"] = "1"
    raise SystemExit(main(sys.argv[1:]))
