"""One-shot + reusable maintenance: purge Unicode dashes from the repo.

Hard rule (CLAUDE.md, 2026-05-18): no em-dashes OR en-dashes in any
authored text - keep authored content 7-bit ASCII. This replaces every
em-dash (U+2014) and en-dash (U+2013) with a plain ASCII hyphen-minus
'-'. A flat 1:1 char swap (not context-aware) is deliberate: it keeps
the functional "-no-data-" sentinel consistent on BOTH sides
automatically (the literal producers like `grade or "X"` and the
consumer `val == "X"` in core/match_metrics.py get the identical
substitution), and ' X ' (spaced dash) naturally becomes ' - ' which
reads fine in prose. Smart quotes / arrows / math symbols are NOT in
scope (the hard rule names dashes + smart-quotes; smart-quote sweep is
a separate operator-gated decision; arrows/x/~= are out of scope).

MOJIBAKE (added 2026-07-30): a dash can already be CORRUPTED on disk -
its UTF-8 bytes re-decoded as latin-1 and re-saved, one or more times.
An em-dash mangled once is 3 chars (U+00E2 U+0080 U+0094), mangled twice
is 6 chars (U+00C3 U+00A2 U+00C2 U+0080 U+00C2 U+0094). Neither contains
the raw E2 80 94 byte run, so the naive scan walked straight past them:
MEASURED on data/meta/tft_set17_meta.json, which carried 17 twice-mangled
and 4 once-mangled em-dashes while this tool reported the file clean.
The ladder is now generated programmatically (see _mojibake_ladder) to
_MOJIBAKE_DEPTH levels and each rung is stripped like a real dash.
Every rung is one mis-decoding through latin-1 OR cp1252, in any order
(S144-T-1435): cp1252 is the commonest Windows form (the PS 5.1 ANSI
decode CLAUDE.md names) and turns an em-dash into U+00E2 U+20AC U+201D,
which the latin-1-only ladder walked past. cp1252 is decoded the way
WINDOWS does it, undefined bytes included (_windows_1252_table).

This script keeps itself 7-bit ASCII (codepoints via chr(), not the
literal glyphs) so it does not need to be its own exclusion for that
reason - it is still skipped to avoid self-mutation mid-walk.

EXCLUSIONS (immutable history / non-text / not RC's prose, per the
standing don't-rewrite-history rule + CLAUDE.md carve-out). Paths are
matched REPO-RELATIVE, so the checkout's own location never matters:
  - any repo-relative path component '_archive'
  - *.log, *.log.N (append-only operational history), *.jsonl ledgers
  - binary / generated: .pyc .pyd .db .db-shm .db-wal .png .jpg .jpeg
    .gif .ico .zip .exe .dll .lnk .woff .woff2 .ttf .bin .so .o
  - tracked THIRD-PARTY MIRRORS (_THIRD_PARTY_RES): data/meta/ddragon_*
    and the per-patch Daemon Slayer extractions of DDragon / Meraki /
    wiki / CommunityDragon payloads. Riot's prose legitimately carries
    dashes and RC joins on it byte-for-byte; a refresh would undo any
    rewrite. RC-generated files beside them (build_orders_*.json,
    scenarios.json, ...) stay in scope.
  - symlinks (never followed for the read, never replaced on --apply)
  - this script itself (it documents the char in its own docstring)
A tracked path that cannot be read is COUNTED, not dropped, so the
report never claims a scan it did not make. On --apply a refused write
is counted and named, the run finishes, and the exit code is 1.

Usage:
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/strip_em_dashes.py            # dry-run (default): report only
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/strip_em_dashes.py --apply    # rewrite in place (atomic)
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

EM = chr(0x2014)   # em-dash
EN = chr(0x2013)   # en-dash
REPL = "-"

# How many rounds of latin-1 / cp1252 re-decoding to unwind. Two is what has
# actually been observed on disk; three is cheap insurance.
_MOJIBAKE_DEPTH = 3


def _windows_1252_table() -> tuple[str, ...]:
    """Byte -> char as WINDOWS decodes code page 1252.

    Python's strict cp1252 codec refuses 0x81 0x8D 0x8F 0x90 0x9D; Windows
    (PS 5.1 included, measured: GetEncoding(1252).GetString(0x9D) returns
    U+009D) maps each to the C1 control of the same value. An em-dash read
    as cp1252 once carries 0x9D in its UTF-8, so a second Windows pass DOES
    produce a real on-disk form; a strict decode would never model it.
    """
    out = []
    for b in range(256):
        try:
            out.append(bytes([b]).decode("cp1252"))
        except UnicodeDecodeError:
            out.append(chr(b))
    return tuple(out)


_CP1252 = _windows_1252_table()

# The single-byte decodes a UTF-8 file gets mis-read through on this fleet.
_MOJIBAKE_DECODERS = (
    lambda raw: raw.decode("latin-1"),
    lambda raw: "".join(_CP1252[b] for b in raw),
)


def _mojibake_ladder(ch: str, depth: int = _MOJIBAKE_DEPTH) -> list[str]:
    """Every mis-decoding of ch's UTF-8 bytes, up to ``depth`` rounds.

    Level 1 is the classic "encoded UTF-8, read as latin-1 or cp1252,
    saved again" corruption; level 2 is that accident applied twice, the
    codecs in any order; and so on. cp1252 is decoded the way Windows does
    it (see _windows_1252_table), so no branch stops early.
    """
    out: list[str] = []
    frontier = [ch]
    for _ in range(depth):
        nxt: list[str] = []
        for cur in frontier:
            raw = cur.encode("utf-8")
            for decode in _MOJIBAKE_DECODERS:
                rung = decode(raw)
                if rung not in out:
                    out.append(rung)
                    nxt.append(rung)
        frontier = nxt
    return out


# Longest first so a deeper rung is consumed before a shallower one that
# might share a prefix; real dashes are last and are single chars anyway.
DASHES: tuple[str, ...] = tuple(sorted(
    {EM, EN, *_mojibake_ladder(EM), *_mojibake_ladder(EN)},
    key=len, reverse=True,
))
# Cheap byte prefilter: every form's UTF-8 encoding.
_DASH_BYTES = tuple(d.encode("utf-8") for d in DASHES)
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import polled_json  # noqa: E402 - needs ROOT on sys.path first

# git-tracked enumeration already excludes everything gitignored
# (.pyc, ops/runtime state, web/data/ddragon mirror, logs if ignored,
# .venv, ...). These are the additional tracked-but-immutable carve-outs
# per the standing don't-rewrite-history rule + CLAUDE.md.
_SKIP_DIR_PARTS = {"_archive"}
_SKIP_EXT = {
    ".pyc", ".pyd", ".db", ".png", ".jpg", ".jpeg", ".gif", ".ico",
    ".zip", ".exe", ".dll", ".lnk", ".woff", ".woff2", ".ttf", ".bin",
    ".so", ".o",
    # append-only operational ledgers (task_queue / bridge_log): logs
    # in JSON form, concurrently written by the running supervisor.
    ".jsonl",
}
# any *.log, *.log.1, *.log.3, supervisor.log.3, ...
_LOG_RE = re.compile(r"\.log(\.\d+)?$", re.IGNORECASE)
_SELF = Path(__file__).resolve()

# Tracked third-party mirrors, matched on the repo-relative POSIX path.
# data/meta/ddragon_*: the Data Dragon mirror (tests/test_data_meta_ascii.py
# SCOPE note). data/daemon_slayer/<patch>/: the DS extractor's verbatim
# DDragon / Meraki / wiki / CommunityDragon payloads, sourced in that dir's
# manifest.json; RC-generated siblings (build_orders_*, scenarios,
# pickban_targets, ...) are deliberately NOT listed.
_DS_MIRROR_STEMS = (
    "items", "champions", "champion_abilities", "items_meraki",
    "wiki_stats", "wiki_ability_stats", "cdragon_spell_stats",
    "cdragon_ability_ratios", "arena_augments", "cherry_augments",
    "mayhem_augments",
)
_THIRD_PARTY_RES = (
    re.compile(r"data/meta/ddragon_[^/]*\.json"),
    re.compile(r"data/daemon_slayer/\d+\.\d+\.\d+/(?:"
               + "|".join(_DS_MIRROR_STEMS) + r")\.json"),
)


def _rel_posix(path: Path) -> str | None:
    """``path`` relative to ROOT as a POSIX string; None if outside it."""
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return None


def _is_third_party(path: Path) -> bool:
    rel = _rel_posix(path)
    return rel is not None and any(r.fullmatch(rel) for r in _THIRD_PARTY_RES)


def _skip(path: Path) -> bool:
    if path.resolve() == _SELF:
        return True
    rel = _rel_posix(path)
    parts = Path(rel).parts if rel is not None else path.parts
    if set(parts) & _SKIP_DIR_PARTS:
        return True
    name = path.name.lower()
    if _LOG_RE.search(name):
        return True
    if name.endswith((".db-shm", ".db-wal")):
        return True
    return path.suffix.lower() in _SKIP_EXT


def _non_negative(value: str) -> int:
    n = int(value)
    if n < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {n}")
    return n


def strip_dashes(text: str) -> tuple[str, int]:
    """Replace every dash form (real + mojibake) with REPL.

    Returns (new_text, occurrences_replaced). Forms are applied
    longest-first so a deeply mangled rung is not shredded by a shallower
    partial match.
    """
    n = 0
    for d in DASHES:
        c = text.count(d)
        if c:
            n += c
            text = text.replace(d, REPL)
    return text, n


def _tracked_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT,
        capture_output=True, check=True, timeout=60,
    ).stdout
    return [ROOT / p for p in out.decode("utf-8").split("\0") if p]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true",
                    help="rewrite files in place (default: dry-run)")
    ap.add_argument("--top", type=_non_negative, default=15,
                    help="show N highest-count files (N >= 0)")
    args = ap.parse_args()

    by_ext: Counter[str] = Counter()
    per_file: list[tuple[int, str]] = []
    total_occ = 0
    files_changed = 0
    skipped_binary = 0
    skipped_mirror = 0
    skipped_link = 0
    unreadable = 0
    write_failures: list[tuple[str, str]] = []

    for p in _tracked_files():
        if _skip(p):
            continue
        if p.is_symlink():
            skipped_link += 1
            continue
        if _is_third_party(p):
            skipped_mirror += 1
            continue
        try:
            raw = p.read_bytes()
        except OSError:
            unreadable += 1
            continue
        if not any(b in raw for b in _DASH_BYTES):  # U+2014 / U+2013
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            skipped_binary += 1
            continue
        new, n = strip_dashes(text)
        if not n:
            continue
        total_occ += n
        files_changed += 1
        by_ext[p.suffix.lower() or "<none>"] += n
        rel = _rel_posix(p) or str(p)
        per_file.append((n, rel))
        if args.apply:
            try:
                polled_json.atomic_write_bytes(p, new.encode("utf-8"))
            except OSError as exc:
                write_failures.append((rel, type(exc).__name__))

    mode = "APPLIED" if args.apply else "DRY-RUN (no writes)"
    print(f"=== strip_em_dashes (em+en) {mode} ===")
    print(f"files with dashes    : {files_changed}")
    print(f"total occurrences    : {total_occ}")
    print(f"skipped (binary utf8): {skipped_binary}")
    print(f"skipped (3rd-party)  : {skipped_mirror}")
    print(f"skipped (symlink)    : {skipped_link}")
    print(f"skipped (unreadable) : {unreadable}")
    if args.apply:
        print(f"write failures       : {len(write_failures)}")
        for rel, kind in write_failures:
            print(f"  NOT WRITTEN ({kind})  {rel}")
    print("by extension:")
    for ext, c in by_ext.most_common():
        print(f"  {ext:<8} {c}")
    print(f"top {args.top} files by count:")
    for n, rel in sorted(per_file, reverse=True)[:args.top]:
        print(f"  {n:>6}  {rel}")
    return 1 if write_failures else 0


if __name__ == "__main__":
    sys.exit(main())
