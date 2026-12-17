r"""One-shot + reusable maintenance: replace U+2500 BOX DRAWINGS LIGHT
HORIZONTAL with ASCII hyphen-minus in operator-granted target files.

Background (item 176, 2026-05-24): two FROZEN files contain bulk U+2500
chars used in intentional docstring tree-drawing:
    ops/rc_supervisor.py     58 U+2500 chars
    ops/rc_self_monitor.py   484 U+2500 chars

The operator authorized "Grant + sweep" of these two files via the
--allow-frozen flag this run, normalizing the box-drawing horizontal rule
to plain ASCII '-' (the visual rule still reads as a separator).

WHY THIS TOOL IS NARROW-SCOPE (explicit file list, not repo-wide walk):
U+2500 appears intentionally in many non-frozen authored files across the
repo (test fixtures, docstrings, ASCII-art separators in 207+ tracked
files totalling ~54,000 occurrences as of 2026-05-24). Unlike smart quotes
or em-dashes (which are banned globally by the CLAUDE.md hard rule),
U+2500 is NOT a banned codepoint. Sweeping it repo-wide would corrupt
intentional ASCII-art across the codebase. Therefore this tool takes an
EXPLICIT comma-separated path list via --allow-frozen (which doubles as
"explicit allowlist"), and refuses to walk the repo blindly.

REPLACEMENT:
    U+2500 BOX DRAWINGS LIGHT HORIZONTAL  -> 0x2D '-' (ASCII hyphen-minus)
    UTF-8 bytes:  e2 94 80  -> 2d   (3 bytes -> 1 byte)

The visual width changes (the box-drawing glyph is roughly the width of
an em-dash; ASCII '-' is narrower), but the SEMANTIC intent of a
horizontal separator rule is preserved. Tree-drawing patterns like
'+------+' become '+------+' (unchanged) since they used ASCII to begin
with; ASCII-art like '----' (built from U+2500) becomes '----' which still
reads as a rule.

ATOMIC WRITE: core.polled_json.atomic_write_bytes (fsync, WinError 5
retry, no scratch left behind on a refused rename; RM-258).

EXCLUSIONS: the tool refuses to operate on any file NOT listed in
--allow-frozen. There is no implicit walk. _HARD_SKIP_FROZEN is the
defense-in-depth set: any path in that frozenset is NEVER rewritten
regardless of the flag. It is matched on the RESOLVED repo-relative
POSIX path, so './x', 'sub/../x' and a backslash spelling cannot walk
past it. Currently empty so all listed files are operator-grantable;
bump ONLY with explicit operator authorization for a specific path
that must never be touched even by accidental grant.

CONTAINMENT (S144-T-2369, S144-T-2370): a listed path (repo-relative, or
absolute) must resolve to a regular file INSIDE the repo root. A path
that escapes the root ('..' or an absolute path elsewhere) is refused as
"outside-root", a symlink as "symlink" (it was followed for the read and
then replaced by a regular file), a directory as "not-a-file". A file
that is not valid UTF-8 is refused before counting ("decode-fail"): the
three bytes are only U+2500 in a UTF-8 file. A path listed twice (any
spelling of one file) is swept once (S144-T-2373).

Usage:
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/strip_u2500.py --allow-frozen ops/rc_supervisor.py,ops/rc_self_monitor.py
                          # rewrite the named files in place (atomic),
                          # report per-file pre/post counts
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/strip_u2500.py --allow-frozen ops/rc_supervisor.py --dry-run
                          # dry-run: report counts, no writes

Exit codes (S144-T-2371, S144-T-2372):
    0  if any file was rewritten (or, in --dry-run, any file would have
       been) and every listed file was processed
    1  if --allow-frozen was empty OR no listed file contained U+2500
    2  if any listed file could not be swept (missing, outside-root,
       symlink, not-a-file, read-fail, decode-fail, ascii-mismatch,
       write-fail); every other listed file is still swept first, and a
       refused write leaves that file's bytes as they were

This script keeps itself 7-bit ASCII (codepoints constructed via \xNN
byte literals; no literal U+2500 glyph in the source) so it does not
self-trip the drift guard.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# UTF-8 byte sequence for U+2500 BOX DRAWINGS LIGHT HORIZONTAL.
# Constructed via \xNN byte escapes so this source file stays 7-bit ASCII.
U2500_BYTES = b"\xe2\x94\x80"
ASCII_HYPHEN = b"\x2d"  # ASCII '-'

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import polled_json  # noqa: E402 - needs ROOT on sys.path first

# HARD SKIP: paths in this set are NEVER rewritten, even when listed in
# --allow-frozen. Defense-in-depth defaulted to empty so any frozen file
# is operator-grantable via the flag. Bump ONLY with explicit operator
# authorization for a specific path that must never be touched even by
# accidental grant (mirrors strip_smart_quotes.py + repair_mojibake.py
# precedent).
_HARD_SKIP_FROZEN: frozenset[str] = frozenset()

# Statuses that skip a listed file without failing the run (exit 2 is for
# every other skip status; S144-T-2371).
_NOT_A_FAILURE: frozenset[str] = frozenset({"no-hits", "hard-skip"})


def _count_u2500(raw: bytes) -> int:
    return raw.count(U2500_BYTES)


def _is_utf8(data: bytes) -> bool:
    """Return True when the bytes decode as UTF-8 (a leading BOM included)."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _resolve_target(rel_posix: str) -> tuple[Path | None, str]:
    """Return (the contained regular file, "") or (None, the refusal status)."""
    root = ROOT.resolve()
    candidate = root / rel_posix
    try:
        is_link = candidate.is_symlink()
        abs_path = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        return (None, "missing")
    try:
        key = abs_path.relative_to(root).as_posix()
    except ValueError:
        return (None, "outside-root")
    status = ""
    if key in _HARD_SKIP_FROZEN:
        status = "hard-skip"
    elif is_link:
        status = "symlink"
    elif not abs_path.is_file():
        status = "not-a-file"
    return (None if status else abs_path, status)


def _unique_paths(paths: list[str]) -> list[str]:
    """Return the stripped non-empty paths, any repeat of one file dropped."""
    seen: set[Path] = set()
    kept: list[str] = []
    for rel in filter(None, (p.strip() for p in paths)):
        try:
            key = (ROOT / rel).resolve()
        except (OSError, RuntimeError):
            key = ROOT / rel
        if key not in seen:
            seen.add(key)
            kept.append(rel)
    return kept


def _process_file(rel_posix: str, dry_run: bool) -> tuple[int, int, str]:
    """Return (pre_count, post_count, status_msg) for one path.

    status_msg is one of: "rewritten", "dry-run", "no-hits", "hard-skip",
    "missing", "outside-root", "symlink", "not-a-file", "read-fail",
    "decode-fail", "ascii-mismatch", "write-fail". A "write-fail" leaves
    the file as it was, so its post_count is its pre_count.
    """
    abs_path, status = _resolve_target(rel_posix)
    if abs_path is None:
        return (0, 0, status)
    try:
        raw = abs_path.read_bytes()
    except OSError:
        return (0, 0, "read-fail")
    if not _is_utf8(raw):
        # The three bytes are only U+2500 in a UTF-8 file; refuse, uncounted.
        return (0, 0, "decode-fail")
    pre = _count_u2500(raw)
    if pre == 0:
        return (0, 0, "no-hits")
    new = raw.replace(U2500_BYTES, ASCII_HYPHEN)
    post = _count_u2500(new)
    if post != 0 or not _is_utf8(new):
        # Cannot happen for a UTF-8 input given the replace() call, but
        # defense-in-depth: never write a result that is not clean UTF-8.
        return (pre, post, "ascii-mismatch")
    if dry_run:
        return (pre, post, "dry-run")
    try:
        polled_json.atomic_write_bytes(abs_path, new)
    except OSError as exc:
        # A refused swap leaves the source in place (RM-258); report it and
        # let main() sweep the rest of the list (S144-T-2372).
        sys.stderr.write(f"write refused for {rel_posix}: {exc}\n")
        return (pre, pre, "write-fail")
    return (pre, post, "rewritten")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Replace U+2500 box-drawing horizontal with ASCII '-' in "
            "operator-granted target files. Refuses to walk the repo "
            "blindly; --allow-frozen is REQUIRED."
        )
    )
    ap.add_argument(
        "--allow-frozen",
        type=str,
        default="",
        help=(
            "comma-separated repo-relative POSIX paths to sweep "
            "(REQUIRED - this tool does NOT walk the repo). "
            "Paths in _HARD_SKIP_FROZEN are still NEVER rewritten "
            "regardless of this flag."
        ),
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="report counts only; do not rewrite",
    )
    args = ap.parse_args()

    raw_list = _unique_paths(args.allow_frozen.split(","))
    if not raw_list:
        print(
            "ERROR: --allow-frozen is REQUIRED. This tool does not walk "
            "the repo blindly because U+2500 is intentional ASCII-art in "
            "many non-frozen files. Pass an explicit comma-separated "
            "path list.",
            file=sys.stderr,
        )
        return 1

    allow_frozen = []
    hard_skipped = []
    for p in raw_list:
        # Matched on the resolved path, not the spelling (S144-T-2374).
        if _resolve_target(p)[1] == "hard-skip":
            hard_skipped.append(p)
        else:
            allow_frozen.append(p)

    mode = "DRY-RUN (no writes)" if args.dry_run else "APPLIED"
    print(f"=== strip_u2500 {mode} ===")
    print("signature (hex)     : e2 94 80  (U+2500 BOX DRAWINGS LIGHT HORIZONTAL)")
    print("replacement (hex)   : 2d        (ASCII hyphen-minus '-')")
    print(f"target files        : {len(allow_frozen)}")
    if hard_skipped:
        print(
            f"HARD-SKIP from --allow-frozen (override IGNORED): {sorted(hard_skipped)}"
        )

    total_pre = 0
    total_post = 0
    rewritten = 0
    skipped = 0
    failed = 0
    print("per-file results:")
    for rel in allow_frozen:
        pre, post, status = _process_file(rel, args.dry_run)
        total_pre += pre
        total_post += post
        marker = ""
        if status in ("rewritten", "dry-run"):
            rewritten += 1
        else:
            skipped += 1
            failed += status not in _NOT_A_FAILURE
            marker = f"  [{status}]"
        print(f"  pre={pre:>6}  post={post:>6}  {rel}{marker}")

    print(f"total pre-count     : {total_pre}")
    print(f"total post-count    : {total_post}")
    print(f"files rewritten     : {rewritten}")
    print(f"files skipped       : {skipped}")
    if failed:
        sys.stderr.write(
            f"ERROR: {failed} listed file(s) could not be swept; see the "
            "[status] markers above.\n",
        )
        return 2
    if total_pre == 0:
        print(
            "WARNING: no listed file contained U+2500. Nothing to sweep.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
