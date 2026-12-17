"""gated_g237_lband_shadow.py - read-only grader for G2-37 (LBAND1 live band).

G2-37 asks for a live eyeball of the LBAND1 personal-percentile benchmark band
(``core.live_benchmark_band``) on the deterministic-coaching surface and the
overlay. Three facts shape what can be graded (measured at source, s144 lane
gated c42):

- There is no surface. The only served-code consumer of the bander is the
  shadow writer ``dashboard/_deterministic_coaching.py``
  ``shadow_log_live_benchmark_band`` (called from ``dashboard/_state_builder.py``
  inside the deterministic block); no web/, rc-shell/ or overlay.py file reads a band. The
  eyeball half waits on a surface BUILD, which is headless work, not a drain.
- The only live record of the band is ``data/live_benchmark_band_shadow.jsonl``
  (``core/live_benchmark_band_shadow.py``). Its last live row predates the s144
  true-audit rewrite of the writer (``0ca196762``: one lock over the dedup check,
  the append and the sig update, plus strict field vocabularies), so whether the
  rewritten writer still appends clean, non-duplicated rows in a real SR game is
  UNMEASURED. That is the gradeable live half.
- A row proves the band COMPUTED and was LOGGED. It never proves that anything
  RENDERED (nothing can), so a PASS here is not a tick of the eyeball half.

Sub-command (READ-ONLY: no network, no write, no tick):

  shadow FILE --since ISO [--champion NAME] [--json]
      Grade the rows at or after --since (an ISO time WITH a UTC offset,
      compared as a time, not as text). Verdicts: NO_RESULT (no row since
      --since: no SR game reached a 10:00 / 15:00 window, the champion has
      fewer than 5 personal games, or the writer did not append), PASS (at
      least one row, at least one at checkpoint 10, every row clean, no
      consecutive duplicate), FAIL (any violation; reasons listed).

Exit 0 = PASS; 3 = NO_RESULT / FAIL; 2 = the file is missing or unreadable;
4 = REFUSED (a usage error: a bad --since, a missing argument). --help is 0.

The file is read as JSON Lines: a record ends at a line feed only (a raw U+2028 or
U+0085 inside a string is part of the record), and a UTF-8 BOM is skipped.
Junk row content never raises: a line nested too deep is one unparseable line,
and a number past float range or a non-number cs / level fails the row. A
reason echoes a row value only when it is a bool, None, a number of bounded
size or a short ASCII token (no "#", so no Riot-ID shape, RM-906); anything
else prints as its JSON type tag (``<str>``, ``<list>``, ...), and only the
known checkpoint labels are counted, so the report is short, ASCII and safe
on a cp1252 console.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# Field vocabulary, restated from core/live_benchmark_band.py (_CHECKPOINTS,
# _TOLERANCE_S, _SOURCE_TAG), core/benchmarks.py rank_value and
# core/live_benchmark_band_shadow.py (_MAX_*); pinned by
# tests/test_gated_g237_lband_shadow.py.
CHECKPOINTS = {"10": (600.0, ("cs_at_10", "level_at_10")),
               "15": (900.0, ("cs_at_15",))}
TOLERANCE_S = 45.0
SOURCE_TAG = "live-bench"
BAND_VOCAB = frozenset({"below-p25", "p25-p50", "p50-p75", "above-p75"})
MAX_CHAMPION_CHARS = 64
MAX_CS = 10 ** 5
MIN_LEVEL, MAX_LEVEL = 1, 30

# Dashboard mode_keys the shadow writer treats as SR (restates
# dashboard/_deterministic_coaching.py _MODE_KEY_TO_LOWER, pinned by the tests).
SR_MODE_KEYS = frozenset({"sr", "client", "game"})

_MAX_REASONS = 20

EXIT_PASS, EXIT_UNREADABLE, EXIT_NOT_PASS, EXIT_REFUSED = 0, 2, 3, 4

# The parser's description (not __doc__, which python -OO strips to None).
_DESCRIPTION = "read-only grader for G2-37 (LBAND1 live band)"

# A row value a reason may echo: a short ASCII token. Champion names fit
# ("Kai'Sa", "Dr. Mundo", "Nunu & Willump"); "#" (a Riot ID's tag mark), "<",
# ">", control characters and non-ASCII text do not.
_TOKEN_RE = re.compile(r"[A-Za-z0-9 _.'&:+-]{1,64}")
_MAX_SHOWN_INT = 10 ** 18
_JSON_TYPE = {str: "str", list: "list", dict: "dict", int: "int", float: "float"}


def _show(value: object) -> str:
    # The printable form of one row value (see the module docstring).
    if value is None or isinstance(value, bool):
        return repr(value)
    if type(value) is int and abs(value) <= _MAX_SHOWN_INT:
        return repr(value)
    if type(value) is float:
        return repr(value)
    if type(value) is str and _TOKEN_RE.fullmatch(value):
        return repr(value)
    return f"<{_JSON_TYPE.get(type(value), 'value')}>"


def _ascii(text: str) -> str:
    return text.encode("ascii", "backslashreplace").decode("ascii")


def parse_since(text: str) -> datetime:
    """An ISO time that carries a UTC offset (a naive one is refused)."""
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("--since needs a UTC offset, e.g. 2026-01-02T18:00:00-05:00")
    return dt


def _record_time(ts: Any) -> Optional[datetime]:
    if not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else None


def _require_aware(since: object) -> None:
    # grade()'s since must carry a UTC offset: a naive one cannot be compared
    # with a row's ts, so the answer would depend on the file (ValueError).
    if not isinstance(since, datetime) or since.utcoffset() is None:
        msg = "since must be a datetime with a UTC offset"
        raise ValueError(msg)


def _reject_constant(name: str):
    raise ValueError(f"non-strict JSON constant {name}")


def read_lines(path: Path) -> list[tuple[Optional[dict], bool]]:
    """Each non-blank line as (record or None, strict). Raises OSError."""
    out: list[tuple[Optional[dict], bool]] = []
    # utf-8-sig skips a BOM; split("\n"), not splitlines(), so a record ends at
    # a line feed only (strip() then drops a CRLF's CR).
    for raw_line in Path(path).read_text(encoding="utf-8-sig").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line, parse_constant=_reject_constant)
            strict = True
        except (ValueError, RecursionError):
            try:
                rec = json.loads(line)
            except (ValueError, RecursionError):
                rec = None
            strict = False
        out.append((rec if isinstance(rec, dict) else None, strict))
    return out


def _int_in(v: Any, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:  # an int past float range
        return None
    return f if math.isfinite(f) else None


def record_problems(rec: dict) -> list[str]:
    """Every way one row breaks the writer / bander contract (empty = clean)."""
    bad: list[str] = []
    mode = rec.get("mode")
    if not (isinstance(mode, str) and mode in SR_MODE_KEYS):
        bad.append(f"mode {_show(mode)} is not SR-family")
    champ = rec.get("champion")
    if not (isinstance(champ, str) and champ.strip() == champ
            and 1 <= len(champ) <= MAX_CHAMPION_CHARS):
        bad.append("champion missing or out of vocabulary")
    cs, level = rec.get("cs"), rec.get("level")
    if cs is not None and not _int_in(cs, 0, MAX_CS):
        bad.append(f"cs {_show(cs)} out of vocabulary")
    if level is not None and not _int_in(level, MIN_LEVEL, MAX_LEVEL):
        bad.append(f"level {_show(level)} out of vocabulary")
    gt = _num(rec.get("game_time_s"))
    bands = rec.get("bands")
    if not isinstance(bands, list) or not bands:
        bad.append("no bands")
        return bad
    for b in bands:
        if not isinstance(b, dict):
            bad.append("a band is not an object")
            continue
        label = b.get("checkpoint")
        cp = CHECKPOINTS.get(label) if isinstance(label, str) else None
        if cp is None:
            bad.append(f"checkpoint {_show(label)} unknown")
            continue
        center, metrics = cp
        metric = b.get("metric")
        if not (isinstance(metric, str) and metric in metrics):
            bad.append(f"metric {_show(metric)} not at checkpoint {label}")
        if not (isinstance(b.get("band"), str) and b.get("band") in BAND_VOCAB):
            bad.append(f"band {_show(b.get('band'))} out of vocabulary")
        if b.get("source_tag") != SOURCE_TAG:
            bad.append("source_tag is not live-bench")
        value = _num(b.get("value"))
        if value is None:
            bad.append("band value not a finite number")
        else:
            # The bander bands the row's own live cs / level (band_metrics). A
            # live value that is no finite number is already a reason above.
            is_cs = isinstance(metric, str) and metric.startswith("cs_")
            live = _num(cs if is_cs else level)
            if live is not None and value != live:
                bad.append(f"band {_show(metric)} value {_show(value)} is not the row's "
                           f"{_show(cs if is_cs else level)}")
        if gt is None or abs(gt - center) > TOLERANCE_S:
            bad.append(f"game_time_s {_show(rec.get('game_time_s'))} outside the {label}:00 window")
    return bad


def sig(rec: dict) -> str:
    """The writer's dedup identity (restates log_live_bands' sig)."""
    gt = _num(rec.get("game_time_s"))
    bucket = None if gt is None else int(gt // 5)
    bands = rec.get("bands") if isinstance(rec.get("bands"), list) else []
    key = tuple((b.get("checkpoint"), b.get("metric"), b.get("band"))
                for b in bands if isinstance(b, dict))
    return str((rec.get("mode"), rec.get("champion"), bucket,
                rec.get("cs"), rec.get("level"), key))


def grade(lines: list[tuple[Optional[dict], bool]], since: datetime,
          champion: Optional[str] = None) -> dict:
    """Grade the rows at or after ``since``. Pure; never raises on row content."""
    _require_aware(since)
    rows: list[dict] = []
    reasons: list[str] = []
    non_strict = 0
    times = [_record_time(rec.get("ts")) if rec is not None else None for rec, _ in lines]
    # The writer stamps each row with the real clock as it appends, so the file
    # is in time order. The window starts just after the last pre-since row
    # that comes BEFORE the first in-window row; from there on, a line the
    # writer could not have written whole (unparseable, not an object, or no
    # usable ts - a torn or interleaved append) is charged to the window, and
    # so is any ts that steps backward (a later pre-since row included).
    first_in = next((i for i, t in enumerate(times) if t is not None and t >= since),
                    len(times))
    start = 1 + max((i for i, t in enumerate(times[:first_in]) if t is not None),
                    default=-1)
    torn = backward = 0
    prev_t: Optional[datetime] = None
    for i in range(start, len(lines)):
        rec, strict = lines[i]
        when = times[i]
        if when is None:
            torn += 1
            continue
        if prev_t is not None and when < prev_t:
            backward += 1
        prev_t = when
        if when < since:
            continue
        if not strict:
            non_strict += 1
        rows.append(rec)
    if non_strict:
        reasons.append(f"{non_strict} row(s) are not strict JSON")
    if torn:
        reasons.append(f"{torn} line(s) in the window are unparseable or carry no ts")
    if backward:
        reasons.append(f"{backward} row(s) in the window step back in time")
    dups = 0
    checkpoints: dict[str, int] = {}
    champions: dict[str, int] = {}
    prev = None
    for i, rec in enumerate(rows):
        for p in record_problems(rec):
            reasons.append(f"row {i}: {p}")
        if champion is not None and rec.get("champion") != champion:
            reasons.append(f"row {i}: champion {_show(rec.get('champion'))} "
                           f"is not {_show(champion)}")
        s = sig(rec)
        if s == prev:
            dups += 1
        prev = s
        c = rec.get("champion")
        if isinstance(c, str):
            key = c if _TOKEN_RE.fullmatch(c) else "<str>"
            champions[key] = champions.get(key, 0) + 1
        bands = rec.get("bands")
        for b in bands if isinstance(bands, list) else []:
            label = b.get("checkpoint") if isinstance(b, dict) else None
            if isinstance(label, str) and label in CHECKPOINTS:
                checkpoints[label] = checkpoints.get(label, 0) + 1
    if dups:
        reasons.append(f"{dups} consecutive duplicate row(s) (same writer sig)")
    if not rows:
        verdict = "NO_RESULT"
    elif reasons or not checkpoints.get("10"):
        verdict = "FAIL"
        if not checkpoints.get("10"):
            reasons.append("no band at checkpoint 10")
    else:
        verdict = "PASS"
    total = len(reasons)
    return {"verdict": verdict, "rows": len(rows), "duplicates": dups,
            "checkpoints": checkpoints, "champions": champions,
            "reasons": reasons[:_MAX_REASONS], "reasons_total": total}


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=_DESCRIPTION)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("shadow", help="grade the LBAND1 shadow rows since a time")
    sp.add_argument("file", type=Path)
    sp.add_argument("--since", required=True, type=parse_since)
    sp.add_argument("--champion", default=None)
    sp.add_argument("--json", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # --help exits 0; a usage error is REFUSED
        return EXIT_PASS if exc.code in {0, None} else EXIT_REFUSED
    try:
        lines = read_lines(args.file)
    except (OSError, UnicodeDecodeError) as exc:
        print(_ascii(f"UNREADABLE {args.file}: {exc.__class__.__name__}"))
        return EXIT_UNREADABLE
    result = grade(lines, args.since, args.champion)
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(_ascii(f"{result['verdict']} rows={result['rows']} "
                     f"duplicates={result['duplicates']} checkpoints={result['checkpoints']}"))
        for r in result["reasons"]:
            print(_ascii(f"  - {r}"))
        if result["reasons_total"] > len(result["reasons"]):
            print(f"  ... {result['reasons_total'] - len(result['reasons'])} more")
    return EXIT_PASS if result["verdict"] == "PASS" else EXIT_NOT_PASS


if __name__ == "__main__":
    sys.exit(main())
