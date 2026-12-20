r"""Remap abbreviated commit-SHA citations in authored docs after a history rewrite.

`git filter-repo` rewrites every commit id in the repository. Any doc that
cites a SHA is therefore stale the instant the rewrite lands - and this repo
cites a lot of them, overwhelmingly in `docs/LEDGER.md`. Left alone, the
rewrite would convert a mostly-resolvable citation record into a wholly
unresolvable one in a single step.

filter-repo writes `.git/filter-repo/commit-map`, a two-column
`<old-sha> <new-sha>` table covering every commit it saw. A commit that the
rewrite DROPPED maps to forty zeros. That distinction is the whole reason this
tool reports rather than just substitutes: a dropped commit's citation cannot
be repaired, and silently leaving it looks identical to a citation that was
never touched.

Design notes worth keeping:

- Citations are abbreviated to 7-40 hex chars, so the map is indexed by
  PREFIX. A prefix that matches two different old commits is reported as
  ambiguous and left alone rather than guessed at. A map row whose old sha is
  listed twice with two different new shas is ambiguous too, never last-wins,
  and a row that is not two 40-hex shas is not loaded (S144-T-2852).
- The replacement is abbreviated to the SAME LENGTH as the text it replaces,
  so an 8-char citation stays 8 chars and the prose does not reflow.
- Not every 7-40 char hex run is a SHA. The default pattern requires the run
  to be delimited by a non-word-character boundary, and `--require-backticks`
  narrows further to the repo's dominant `` `sha` `` citation style.
- Dry run is the default. `--apply` is required to write.
- Docs are read as raw UTF-8 bytes, so a CRLF or lone-CR line ending is
  written back exactly as it was read (S144-T-2848).
- Every input is read, and the `--skip-resolvable` check finished, BEFORE the
  first write: an unreadable file, a bad map or a failed git check refuses
  the whole run with exit 2 and writes nothing (S144-T-2849..2851).

Usage:
    python tools/rewrite_sha_citations.py --map .git/filter-repo/commit-map \
        docs/LEDGER.md docs/ORCHESTRATION_PLAN.md
    python tools/rewrite_sha_citations.py --map <path> --apply <files...>

Any run AFTER the rewrite itself (RM-501) must pass `--skip-resolvable .`,
so a citation that already names a live commit is never remapped.

Exit codes: 0 clean, 1 at least one citation names a DROPPED commit,
2 refused (bad map, unreadable file, failed git check, bad argument).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import polled_json  # noqa: E402

ZERO_SHA = "0" * 40
# 7 is git's historical default abbreviation; 40 is a full sha.
# Boundary is ANY word character, not just hex (RM-501): with a hex-only
# boundary "feedbac" inside "feedback_x" was a candidate citation.
SHA_RE = re.compile(r"(?<![0-9A-Za-z_])([0-9a-f]{7,40})(?![0-9A-Za-z_])")
BACKTICKED_SHA_RE = re.compile(r"(?<=`)([0-9a-f]{7,40})(?=`)")
_FULL_SHA_RE = re.compile(r"[0-9a-f]{40}")
# `git cat-file --batch-check` reply for an input that names a commit:
# "<sha1 or sha256> commit <size>". Anything else is not live.
_LIVE_REPLY_RE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64}) commit \d+")
_GIT_TIMEOUT_S = 120
_MAP_COLUMNS = 2  # a commit-map row is "<old> <new>"
_STATUSES = ("ok", "unknown", "ambiguous", "dropped", "skipped")


class SkipCheckError(RuntimeError):
    """The --skip-resolvable git check could not be trusted; refuse the run."""


class CommitMap:
    """Old-sha prefix lookup over a filter-repo commit-map."""

    def __init__(self, pairs: dict[str, str],
                 conflicts: frozenset[str] = frozenset()) -> None:
        """Wrap ``old -> new`` pairs; ``conflicts`` are olds listed with two news."""
        self._pairs = pairs
        self._conflicts = conflicts

    @classmethod
    def from_file(cls, path: Path) -> CommitMap:
        """Load a commit-map.

        Raises:
            ValueError: the map is not UTF-8 or holds no usable row (OSError
                propagates when it cannot be read at all).

        """
        pairs: dict[str, str] = {}
        conflicts: set[str] = set()
        for raw in path.read_bytes().decode("utf-8").splitlines():
            parts = raw.split()
            if len(parts) != _MAP_COLUMNS:
                continue
            old, new = parts[0].lower(), parts[1].lower()
            # Skips filter-repo's literal "old new" header and any junk row.
            if not (_FULL_SHA_RE.fullmatch(old) and _FULL_SHA_RE.fullmatch(new)):
                continue
            if pairs.get(old, new) != new:
                conflicts.add(old)
            pairs[old] = new
        if not pairs:
            raise ValueError(f"no usable old/new pairs found in {path}")
        return cls(pairs, frozenset(conflicts))

    def resolve(self, prefix: str) -> tuple[str, str]:
        """Return (status, new_sha) for an abbreviated old sha.

        status is one of: "ok", "unknown", "ambiguous", "dropped".
        """
        prefix = prefix.lower()
        exact = self._pairs.get(prefix)
        if exact is not None:
            olds = [prefix]
        else:
            olds = [old for old in self._pairs if old.startswith(prefix)]
        if not olds:
            return ("unknown", "")
        if any(old in self._conflicts for old in olds):
            return ("ambiguous", "")
        # Deduplicate: several old commits can rewrite onto one new commit.
        matches = sorted({self._pairs[old] for old in olds})
        if len(matches) > 1:
            return ("ambiguous", "")
        new = matches[0]
        if new == ZERO_SHA:
            return ("dropped", "")
        return ("ok", new)


def rewrite_text(text: str, cmap: CommitMap, pattern: re.Pattern[str],
                 skip: Callable[[str], bool] | None = None,
                 ) -> tuple[str, dict[str, int], list[tuple[int, str, str]]]:
    """Return (new_text, stats, problems). Pure - does no IO.

    ``skip(token)`` returning True leaves that token untouched and counts it
    as "skipped". RM-501: run long after the rewrite, a doc mixes dead
    pre-rewrite citations with live post-rewrite ones, and a live sha whose
    prefix also matches an OLD key must never be remapped.
    """
    stats = dict.fromkeys(_STATUSES, 0)
    problems: list[tuple[int, str, str]] = []

    # Precompute line numbers so a problem can be reported as file:line.
    line_starts = [0] + [m.end() for m in re.finditer(r"\n", text)]

    def line_of(pos: int) -> int:
        lo, hi = 0, len(line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if line_starts[mid] <= pos:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    def sub(m: re.Match[str]) -> str:
        token = m.group(1)
        if skip is not None and skip(token):
            stats["skipped"] += 1
            return token
        status, new = cmap.resolve(token)
        stats[status] += 1
        if status != "ok":
            problems.append((line_of(m.start(1)), token, status))
            return token
        return new[: len(token)]

    return pattern.sub(sub, text), stats, problems


def resolvable_in_repo(tokens: set[str], repo: Path) -> set[str]:
    """Tokens that name a commit in ``repo`` right now (one batch call).

    Raises SkipCheckError when git fails, times out, is absent, or answers in
    a shape this parser does not know: a live token misread as dead would be
    remapped onto a different commit, so an untrusted answer refuses the run
    instead of skipping nothing (S144-T-2851).

    Raises:
        SkipCheckError: the check could not be trusted.

    """
    toks = sorted(tokens)
    if not toks:
        return set()
    try:
        raw = subprocess.run(
            ["git", "-C", str(repo), "cat-file", "--batch-check"],
            # Bytes in: a text-mode stdin would send each "\n" as "\r\n" on Windows (RM-481, S144-P-1076).
            input="".join(f"{t}^{{commit}}\n" for t in toks).encode("utf-8"),
            capture_output=True, check=True, timeout=_GIT_TIMEOUT_S,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except subprocess.CalledProcessError as exc:
        msg = f"git cat-file exited {exc.returncode} in {repo}"
        raise SkipCheckError(msg) from exc
    except subprocess.TimeoutExpired as exc:
        msg = f"git cat-file timed out after {_GIT_TIMEOUT_S}s in {repo}"
        raise SkipCheckError(msg) from exc
    except OSError as exc:
        msg = f"git could not be run ({type(exc).__name__})"
        raise SkipCheckError(msg) from exc
    out = raw.decode("utf-8", "replace").splitlines()
    # One output line per input line, in order.
    if len(out) != len(toks):
        msg = f"git cat-file answered {len(out)} lines for {len(toks)} tokens"
        raise SkipCheckError(msg)
    live: set[str] = set()
    for tok, line in zip(toks, out, strict=True):
        if _LIVE_REPLY_RE.fullmatch(line):
            live.add(tok)
        elif line not in {f"{tok}^{{commit}} missing", f"{tok}^{{commit}} ambiguous"}:
            msg = f"unexpected git cat-file reply for {tok}"
            raise SkipCheckError(msg)
    return live


def _non_negative_int(raw: str) -> int:
    value = int(raw)
    if value < 0:
        msg = "must be 0 or more"
        raise argparse.ArgumentTypeError(msg)
    return value


def _fail(message: str) -> int:
    sys.stderr.write(f"error: {message}\n")
    return 2


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--map", required=True, type=Path,
                    help="path to .git/filter-repo/commit-map")
    ap.add_argument("--apply", action="store_true",
                    help="write the files (default is a dry run)")
    ap.add_argument("--require-backticks", action="store_true",
                    help="only rewrite shas already wrapped in backticks")
    ap.add_argument("--max-problems", type=_non_negative_int, default=25,
                    help="how many unresolvable citations to print per file")
    ap.add_argument("--skip-resolvable", type=Path, metavar="REPO",
                    help="leave alone every token that already names a commit "
                         "in REPO (use for any run after the rewrite itself)")
    return ap.parse_args(argv)


def _read_docs(files: list[Path]) -> tuple[list[tuple[Path, str]], str]:
    """Read every named doc up front; return (docs, error) - error "" when all read.

    A path named twice is read once. A missing path is reported and skipped.
    """
    docs: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    for path in files:
        key = path.resolve()
        if key in seen:
            continue
        seen.add(key)
        if not path.exists():
            print(f"SKIP  {path} (does not exist)")
            continue
        try:
            docs.append((path, path.read_bytes().decode("utf-8")))
        except (OSError, UnicodeDecodeError) as exc:
            return docs, f"cannot read {path} ({type(exc).__name__}); nothing written"
    return docs, ""


def _report(path: Path, stats: dict[str, int],
            problems: list[tuple[int, str, str]], args: argparse.Namespace) -> None:
    verb = "would remap" if not args.apply else "remapped"
    print(f"{path}: {verb} {stats['ok']}, "
          f"dropped {stats['dropped']}, unknown {stats['unknown']}, "
          f"ambiguous {stats['ambiguous']}, skipped {stats['skipped']}")
    for line_no, token, status in problems[: args.max_problems]:
        print(f"  {path}:{line_no}: {token} -> {status.upper()}")
    if len(problems) > args.max_problems:
        print(f"  ... and {len(problems) - args.max_problems} more")


def main(argv: list[str] | None = None) -> int:
    """Run the remap; see the module docstring for the exit codes."""
    args = _parse_args(argv)

    try:
        cmap = CommitMap.from_file(args.map)
    except (OSError, ValueError) as exc:
        return _fail(f"cannot load --map {args.map} ({type(exc).__name__}): {exc}")
    pattern = BACKTICKED_SHA_RE if args.require_backticks else SHA_RE

    docs, read_error = _read_docs(args.files)
    if read_error:
        return _fail(read_error)

    skip = None
    if args.skip_resolvable is not None:
        tokens: set[str] = set()
        for _path, text in docs:
            tokens.update(pattern.findall(text))
        try:
            skip = resolvable_in_repo(tokens, args.skip_resolvable).__contains__
        except SkipCheckError as exc:
            return _fail(f"--skip-resolvable check failed: {exc}; nothing written")

    totals = dict.fromkeys(_STATUSES, 0)
    writes: list[tuple[Path, str]] = []
    for path, original in docs:
        updated, stats, problems = rewrite_text(original, cmap, pattern, skip)
        for k in totals:
            totals[k] += stats[k]
        _report(path, stats, problems, args)
        if updated != original:
            writes.append((path, updated))

    if args.apply:
        for path, updated in writes:
            # Atomic write through the shared writer (fsync, WinError 5
            # retry, no scratch left behind): readers poll mid-write.
            # UTF-8 bytes verbatim, line endings exactly as read.
            polled_json.atomic_write_text(path, updated)

    print(f"\nTOTAL: remapped {totals['ok']}, dropped {totals['dropped']}, "
          f"unknown {totals['unknown']}, ambiguous {totals['ambiguous']}, "
          f"skipped {totals['skipped']}")
    if not args.apply and writes:
        print("dry run - nothing written. Re-run with --apply.")
    # A dropped citation is a real, permanent loss and should be visible in
    # the exit code so a wrap script cannot skip past it.
    return 1 if totals["dropped"] else 0


if __name__ == "__main__":
    sys.exit(main())
