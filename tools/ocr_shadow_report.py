#!/usr/bin/env python
# arch: OCR-vs-Sonnet shadow agreement report (Lane E OCR-only flip gate) | section=tools | frozen=no
"""OCR shadow-validation report - the flip-readiness gate for the Lane E OCR
migration (retiring the Sonnet escalation for a numeric field in favor of
OCR-only).

This is the OCR sibling of ``tools/aram_shadow_report.py``. It reads
``data/ocr_shadow.jsonl`` - the per-field OCR-vs-Sonnet comparison log written
by ``core.vision_routing._log_ocr_shadow`` - where each row is one field
observation ``{ts, field, ocr_val, sonnet_val, match}`` and ``match`` is
``ocr_val is not None and ocr_val == sonnet_val`` (an OCR miss and an OCR
mismatch both read as ``match=False``). The report aggregates per field so the
operator can judge, field by field, whether OCR alone agrees with Sonnet often
enough to drop the Sonnet escalation for that field.

A row whose ``sonnet_val`` is None has no Sonnet value to compare OCR against,
so it is NOT a sample: it is counted per field as ``no_sonnet`` (and in
``rows``) and never enters samples, matches or the gate (S144-T-1236). Before
core/vision_routing.py stopped logging failed escalations (S144-T-1228), a
Sonnet outage wrote one such row per field; 12464 of the 19360 rows in the
live log were these, and counting them as OCR mismatches pinned every field
below the gate. The log is left as written - the report skips those rows.

The two-part flip gate mirrors ``aram_shadow_report``'s action gate: a field is
FLIP-ELIGIBLE only when it has accrued at least ``MIN_SAMPLES`` samples AND its
exact match rate clears ``MATCH_GATE`` (the displayed rate is rounded, the gate
is not). The default gate (0.90) is deliberately stricter than aram's 0.70
verdict gate: OCR-only would replace Sonnet as the ground-truth numeric, so
near-exact agreement is required. Both thresholds are CLI-overridable
(``--gate``, a number from 0 to 1; ``--min-samples``, an integer of at least
1); a value outside those ranges is refused (exit 2), never reported on.

The shadow log only fills during a LIVE ARAM/Arena game (the vision tick is
gated on ``_fetch_game_data`` being non-None), so a missing/empty log is the
expected pre-accrual state, not an error.

This is a READ-ONLY report (no engine, no network, no write). Fail-soft: a
missing / unreadable / empty log yields a zeroed section, never an exception,
and a malformed line (not UTF-8, not JSON, nested too deep, longer than
``MAX_LINE_BYTES``, not an object) is skipped. Field names from the log are
escaped to printable ASCII in the human summary. It does NOT flip anything -
the operator decides and the flip stays live-gated; this only flags readiness.

USAGE
    python tools/ocr_shadow_report.py                    # human summary
    python tools/ocr_shadow_report.py --json             # machine-readable JSON
    python tools/ocr_shadow_report.py --gate 0.95        # stricter match gate
    python tools/ocr_shadow_report.py --min-samples 100  # more rows required
    python tools/ocr_shadow_report.py --path X           # a different log
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO, Optional

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = _ROOT / "data" / "ocr_shadow.jsonl"

# The eight numeric shadow fields registered by both coaches:
# coaches/aram_coach.py `_ARAM_SHADOW_FIELDS` and
# coaches/arena_coach.py `SHADOW_FIELDS`. Seeded into every report so a
# field with zero accrued rows still shows (at zero) rather than vanishing.
KNOWN_FIELDS = (
    "ally_1_hp", "ally_2_hp", "ally_3_hp", "ally_4_hp",
    "gold", "level", "cs", "kda",
)

# Flip-gate defaults (CLI-overridable). MATCH_GATE is intentionally stricter
# than aram_shadow_report.FLIP_GATE (0.70): OCR-only replaces Sonnet as the
# numeric source of truth, so it must agree near-exactly. MIN_SAMPLES guards
# against a small-sample fluke clearing the rate gate on a handful of ticks.
MATCH_GATE = 0.90
MIN_SAMPLES = 50

# A real shadow row is about 100 bytes. A longer line is skipped without being
# held whole in memory (S144-T-2326).
MAX_LINE_BYTES = 64 * 1024

# Longest field name the human summary prints (escaped), so one junk name
# cannot flood the terminal.
_MAX_NAME_CHARS = 80


def load_jsonl(path) -> list[dict]:
    """Read a jsonl file into a list of dicts (fail-soft to []).

    A missing / unreadable file yields [] and an unreadable tail keeps the rows
    read before it. A line that is not UTF-8 (S144-T-2325), not JSON, nested
    too deep for the parser or longer than MAX_LINE_BYTES (S144-T-2326), or not
    a JSON object is skipped, never raised - the same robustness
    core.vision_routing._log_ocr_shadow promises on write."""
    out: list[dict] = []
    try:
        fh = Path(path).open("rb")
    except OSError:
        return out
    with fh:
        try:
            for raw in _iter_lines(fh):
                rec = _parse_line(raw)
                if rec is not None:
                    out.append(rec)
        except OSError:
            pass
    return out


def _iter_lines(fh: BinaryIO) -> Iterator[bytes]:
    """Yield each line of a binary file, skipping one longer than MAX_LINE_BYTES.

    Yields:
        One raw line, its newline included.
    """
    while True:
        chunk = fh.readline(MAX_LINE_BYTES + 1)
        if not chunk:
            return
        if len(chunk) > MAX_LINE_BYTES and not chunk.endswith(b"\n"):
            while chunk and not chunk.endswith(b"\n"):
                chunk = fh.readline(MAX_LINE_BYTES + 1)
            continue
        yield chunk


def _parse_line(raw: bytes) -> dict | None:
    """Return the JSON object on one raw line, or None for any malformed line."""
    try:
        line = raw.decode("utf-8").strip().lstrip("\ufeff")
    except UnicodeDecodeError:
        return None
    if not line:
        return None
    try:
        rec = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return rec if isinstance(rec, dict) else None


def _has_sonnet(rec: dict) -> bool:
    """Return True when the row carries a Sonnet value to compare OCR against."""
    return rec.get("sonnet_val") is not None


def _row_present(rec: dict) -> bool:
    """True when OCR produced a value for this row (ocr_val is not None). A None
    ocr_val is an OCR miss - the field was not read this tick."""
    return rec.get("ocr_val") is not None


def _row_matched(rec: dict) -> bool:
    """True when OCR agreed with Sonnet for this row. Trusts the logged ``match``
    flag when it is a real bool (the capture-time verdict is authoritative);
    otherwise recomputes ``ocr_val is not None and ocr_val == sonnet_val`` to
    mirror core.vision_routing._log_ocr_shadow exactly."""
    flag = rec.get("match")
    if isinstance(flag, bool):
        return flag
    ov = rec.get("ocr_val")
    try:
        return ov is not None and bool(ov == rec.get("sonnet_val"))
    except (TypeError, ValueError):
        return False


def _check_gate(gate: object) -> float:
    """Return the gate as a float.

    Raises:
        ValueError: the gate is not a number from 0 to 1.
    """
    if (isinstance(gate, bool) or not isinstance(gate, (int, float))
            or not 0.0 <= gate <= 1.0):
        msg = f"gate must be a number from 0 to 1, got {gate!r:.40}"
        raise ValueError(msg)
    return float(gate)


def _check_min_samples(min_samples: object) -> int:
    """Return min_samples unchanged.

    Raises:
        ValueError: it is not an int of at least 1.
    """
    if (isinstance(min_samples, bool) or not isinstance(min_samples, int)
            or min_samples < 1):
        msg = f"min_samples must be an integer of at least 1, got {min_samples!r:.40}"
        raise ValueError(msg)
    return min_samples


def _pct(rate: float) -> str:
    """Format a rate as a percent, rounded down to 0.01 so it never reads above its true value."""
    return f"{math.floor(rate * 10000) / 100:g}%"


def _eligibility(samples: int, matches: int, gate: float,
                 min_samples: int) -> tuple[bool, str]:
    """The two-part flip gate + a human reason. Samples first (the harder
    blocker to read), then the rate gate on the EXACT rate (S144-T-2328: the
    4-place rounded rate let 0.89996 clear a 0.90 gate). NOT a flip
    authorization."""
    if samples < min_samples:
        return False, f"insufficient samples ({samples} < {min_samples})"
    rate = matches / samples
    if rate < gate:
        return False, f"below gate ({_pct(rate)} < {100 * gate:g}%)"
    return (True,
            f"ELIGIBLE ({_pct(rate)} match over {samples} samples) "
            "- operator flip auth still required")


def _field_stats(rows: list[dict], gate: float, min_samples: int) -> dict:
    """Return one field's counts, rates and flip eligibility over its rows."""
    compared = [r for r in rows if _has_sonnet(r)]
    samples = len(compared)
    present = sum(1 for r in compared if _row_present(r))
    matches = sum(1 for r in compared if _row_present(r) and _row_matched(r))
    eligible, reason = _eligibility(samples, matches, gate, min_samples)
    return {
        "rows": len(rows),
        "no_sonnet": len(rows) - samples,
        "samples": samples,
        "ocr_present": present,
        "matches": matches,
        "match_rate": round(matches / samples, 4) if samples else 0.0,
        "present_rate": round(present / samples, 4) if samples else 0.0,
        "accuracy_when_present": round(matches / present, 4) if present else 0.0,
        "flip_eligible": eligible,
        "reason": reason,
    }


def summarize_fields(records: list[dict], *, gate: float = MATCH_GATE,
                     min_samples: int = MIN_SAMPLES) -> dict:
    """Per-field OCR-vs-Sonnet aggregation over the shadow rows.

    Every KNOWN_FIELDS field is seeded (present even at zero); any additional
    string field observed in the data is included too (schema-drift safe). The
    records are grouped in ONE pass (S144-T-2330). For each field: every row
    (rows), the rows with no Sonnet value (no_sonnet, S144-T-1236), the sample
    count (rows WITH a Sonnet value), how often OCR produced a value (present),
    how often it matched Sonnet, the folded match rate (matches/samples), the
    coverage rate (present/samples), the conditional accuracy (matches/present),
    and the two-part flip eligibility with its reason. A gate outside 0..1 or a
    min_samples below 1 raises ValueError (S144-T-2327)."""
    gate = _check_gate(gate)
    min_samples = _check_min_samples(min_samples)
    buckets: dict[str, list[dict]] = {field: [] for field in KNOWN_FIELDS}
    for rec in records:
        field = rec.get("field")
        if isinstance(field, str):
            buckets.setdefault(field, []).append(rec)
    return {
        field: _field_stats(buckets[field], gate, min_samples)
        for field in sorted(buckets)
    }


def _flip_hint(fields: dict, total: int, gate: float, min_samples: int) -> str:
    """A coarse human read of flip-readiness. NOT a flip authorization - the
    operator decides and the OCR-only flip stays live-gated."""
    if total == 0:
        return ("no OCR shadow data yet - data/ocr_shadow.jsonl fills only "
                "during a live ARAM/Arena game; play real games to accrue rows "
                "before any flip (operator gate)")
    if not any(v["samples"] for v in fields.values()):
        return (f"{total} shadow rows but no sonnet value in any of them to "
                "compare OCR against (the Sonnet escalation failed or was "
                "skipped) - keep accruing rows. NOT a flip authorization "
                "(operator gate)")
    eligible = sorted(f for f, v in fields.items() if v["flip_eligible"])
    gpct = f"{100 * gate:g}"
    if eligible:
        return (f"flip-eligible fields (>={gpct}% match over >={min_samples} "
                f"samples): {', '.join(eligible)}. NOT a flip authorization - "
                "operator decides; OCR-only flip stays live-gated")
    return (f"no field clears the gate yet (>={min_samples} samples AND "
            f">={gpct}% match) - keep accruing shadow rows. NOT a flip "
            "authorization (operator gate)")


def build_report(path, *, gate: float = MATCH_GATE,
                 min_samples: int = MIN_SAMPLES) -> dict:
    """Assemble the full OCR shadow report dict from one shadow log path."""
    records = load_jsonl(Path(path))
    fields = summarize_fields(records, gate=gate, min_samples=min_samples)
    eligible = sorted(f for f, v in fields.items() if v["flip_eligible"])
    return {
        "schema": "ocr_shadow_report/v2",
        "path": str(path),
        "total": len(records),
        "comparable": sum(v["samples"] for v in fields.values()),
        "gate": gate,
        "min_samples": min_samples,
        "fields": fields,
        "eligible_fields": eligible,
        "flip_ready_hint": _flip_hint(fields, len(records), gate, min_samples),
    }


def _safe(text: object, limit: int | None = _MAX_NAME_CHARS) -> str:
    """Return the text as printable ASCII (S144-T-2329), escaping anything else, cut at ``limit``."""
    s = str(text)
    if limit is not None and len(s) > limit:
        s = s[:limit] + "..."
    return "".join(
        ch if " " <= ch <= "~" else ch.encode("unicode_escape").decode("ascii")
        for ch in s
    )


def _print_human(report: dict) -> None:
    print(f"total {report.get('total', 0)} "
          f"(comparable {report.get('comparable', 0)}, "
          f"gate {100 * report.get('gate', 0.0):g}%, "
          f"min_samples {report.get('min_samples', 0)})")
    print("[fields]")
    fields = report.get("fields") or {}
    for field in sorted(fields):
        v = fields[field]
        flag = "ELIGIBLE" if v.get("flip_eligible") else "--"
        print(f"    {_safe(field)}: samples={v.get('samples', 0)} "
              f"rows={v.get('rows', 0)} "
              f"no_sonnet={v.get('no_sonnet', 0)} "
              f"present={v.get('ocr_present', 0)} "
              f"match={v.get('matches', 0)} "
              f"rate={round(100 * v.get('match_rate', 0.0))}% "
              f"acc_present={round(100 * v.get('accuracy_when_present', 0.0))}% "
              f"-> {flag} ({v.get('reason', '')})")
    print(f"hint: {_safe(report.get('flip_ready_hint'), limit=None)}")


def _gate_arg(text: str) -> float:
    """Parse --gate: a number from 0 to 1.

    Raises:
        argparse.ArgumentTypeError: the text is not one.
    """
    try:
        return _check_gate(float(text))
    except ValueError:
        msg = f"must be a number from 0 to 1, got {text!r:.40}"
        raise argparse.ArgumentTypeError(msg) from None


def _min_samples_arg(text: str) -> int:
    """Parse --min-samples: an integer of at least 1.

    Raises:
        argparse.ArgumentTypeError: the text is not one.
    """
    try:
        return _check_min_samples(int(text))
    except ValueError:
        msg = f"must be an integer of at least 1, got {text!r:.40}"
        raise argparse.ArgumentTypeError(msg) from None


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--path", default=str(DEFAULT_PATH))
    ap.add_argument("--json", action="store_true", help="emit JSON not a summary")
    ap.add_argument("--gate", type=_gate_arg, default=MATCH_GATE,
                    help=f"match-rate flip gate, 0 to 1 (default {MATCH_GATE})")
    ap.add_argument("--min-samples", type=_min_samples_arg, default=MIN_SAMPLES,
                    help=f"min samples per field to be flip-eligible, at least 1 (default {MIN_SAMPLES})")
    args = ap.parse_args(argv)
    report = build_report(args.path, gate=args.gate, min_samples=args.min_samples)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        _print_human(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
