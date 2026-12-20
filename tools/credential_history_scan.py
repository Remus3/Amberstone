# arch: credential-shape scan over git HISTORY (blobs), pre-push + full | section=tools | frozen=no
"""Credential-shape scan over git OBJECTS, not the working tree (RM-492).

`tools/credential_patterns.py` was wired only as a Claude PostToolUse hook, so
it saw the file an agent just wrote and nothing else: absent in a fresh clone,
absent under `--no-verify`, and blind to every blob already in history - on a
PUBLIC repository. This tool runs the same patterns over blob CONTENT read
straight from the object store:

    --pre-push REMOTE [URL]   refs on stdin (git's pre-push format); scans the
                              lines the push ADDS (every commit, merges
                              included, `-p -U0`).
                              Wired in `.githooks/pre-push`, which a fresh
                              clone gets from `python scripts/install_hooks.py`.
                              No baseline: new content is never pre-accepted;
                              a genuine fixture line carries the PRAGMA.
    --all                     every blob reachable from any ref, against the
                              reviewed baseline. The one-off / CI-shaped
                              audit. Prints a measured runtime (2026-10-04:
                              55848 blobs, 52365 scanned, 2974 over the 1 MB
                              ALL_MAX_BLOB_BYTES cap, 405 s).

    --leak-sweep [REV]        every file tracked at REV (default HEAD) against
                              the LEAK classes only; prints counts by class,
                              exempt test/fixture hits counted apart. The
                              acceptance measure for MAIN 2246 ORDER section 3.

`--all` is an AUDIT, not a gate: the baseline is keyed by blob, so a later
version of a file that still carries a reviewed fixture is a new blob and
reports again until it is reviewed and added. The GATE is `--pre-push`.

LEAK CLASSES (MAIN 2246 ORDER sections 3-4; `credential_patterns.scan_leaks`).
`--pre-push` also halts on an ADDED line carrying private-LAN IPv4, a tailnet
address or DNS name, a Windows-generated host name, or a literal value from
this host's identity: the gitignored `ops/local_hosts.json` (read from the
main checkout when the push runs in a linked worktree) plus the live computer
name, or this checkout's absolute path under ANY drive letter (both spellings
of a junctioned root; PUBREPO 1f). User-profile paths are ADVISORY: reported,
never a halt.
Test code and fixtures are exempt by path (`credential_patterns.is_leak_exempt`).
No new hook wiring: `.githooks/pre-push` already runs `--pre-push`.

VALUES ARE NEVER EMITTED (the `credential_patterns` contract): a finding is
blob path + line + pattern class + arm. A known, reviewed historical hit is
accepted by listing its BLOB SHA and class in
`tools/credential_history_baseline.json` - a sha, never a value - so the
baseline cannot itself leak anything.

Exit codes match the sibling-name sweep: 0 clean, 2 HALT (findings), 3 FAULT
(the scan could not run - never a clean verdict).
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import string
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import credential_patterns as cp  # noqa: E402
from tools.sibling_name_sweep import (  # noqa: E402
    GitFault as _RangeFault,
    main_working_tree,
    resolve_push_ranges,
    stdin_revs,
)

BASELINE = ROOT / "tools" / "credential_history_baseline.json"
LOCAL_HOSTS_RELATIVE = Path("ops") / "local_hosts.json"
# The identity keys of ops/local_hosts.example.json. `_doc` and any key not
# listed here are never read as values.
_LOCAL_HOST_KEYS = ("tailnet_name", "tailnet_fqdn", "tailnet_ipv4", "lan_ipv4",
                    "lan_subnet", "cert_sans")
EXIT_CLEAN, EXIT_HALT, EXIT_FAULT = 0, 2, 3
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BATCH_FIELDS = ("objectname", "objecttype", "objectsize")  # cat-file --batch header
# Blobs over the cap are skipped and COUNTED in the report, never silently
# dropped. A push scans few blobs, so it uses the write-time hook's own 8 MB
# budget. The full-history audit cannot: measured 2026-10-04, RC's object
# store holds 57197 blobs / 13.6 GB, of which 3269 blobs over 1 MB carry
# 10.5 GB - versioned generated data (DS tables, scenario JSON), not files a
# credential is typed into. At 8 MB the --all pass ran >25 min CPU-bound; at
# 1 MB it scans every source/config blob ever committed.
PUSH_MAX_BLOB_BYTES = cp.MAX_SCAN_BYTES
ALL_MAX_BLOB_BYTES = 1_000_000
# Paths whose blobs are not text a secret is written into. Git-LFS pointers
# are tiny text and ARE scanned; the payload never enters this object store.
_SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".woff",
                  ".woff2", ".ttf", ".otf", ".zip", ".gz", ".7z", ".pdf",
                  ".exe", ".dll", ".pyd", ".db", ".sqlite", ".rofl", ".mp4",
                  ".wav", ".mp3", ".onnx", ".bin", ".pkl", ".npz")


_BINARY_HEAD = 8192  # how much of a blob is searched for a NUL


class GitFault(RuntimeError):
    pass


def _git(args: Sequence[str], stdin: bytes | None = None, root: Path = ROOT) -> bytes:
    # --no-replace-objects, here and in _read_blobs: a push sends the ORIGINAL
    # object, never the one refs/replace shows in its place.
    try:
        proc = subprocess.run(["git", "--no-replace-objects", *args], cwd=root, input=stdin,
                              capture_output=True, creationflags=_NO_WINDOW)
    except OSError as exc:
        raise GitFault(f"git {args[0]}: {exc}") from exc
    if proc.returncode != 0:
        raise GitFault(f"git {args[0]} exited {proc.returncode}: "
                       f"{proc.stderr.decode('utf-8', 'replace')[:300]}")
    return proc.stdout


def list_blobs(rev_args: Sequence[str], root: Path = ROOT,
               sizes: dict[str, int] | None = None) -> dict[str, str]:
    """{blob_sha: first path seen} for every blob reachable from rev_args.

    When ``sizes`` is given it is filled with {blob_sha: size in bytes}, so an
    over-cap blob can be skipped without streaming it through the pipe.
    """
    # Same feed as added_lines (S144-Q-128): a plain-rev range goes on stdin
    # (Windows command-line cap); `--all` / `--not` stay on argv.
    feed = stdin_revs(rev_args)
    out = _git(["rev-list", "--objects",
                *(["--stdin"] if feed is not None else rev_args)],
               stdin=feed.encode() if feed is not None else None, root=root)
    candidates: dict[str, str] = {}
    for line in out.decode("utf-8", "replace").splitlines():
        sha, _, path = line.partition(" ")
        if path and sha not in candidates:
            candidates[sha] = path
    if not candidates:
        return {}
    check = _git(["cat-file",
                  "--batch-check=%(objectname) %(objecttype) %(objectsize)"],
                 stdin=("\n".join(candidates) + "\n").encode(), root=root)
    blobs = {}
    for line in check.decode().splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] == "blob":
            blobs[parts[0]] = candidates[parts[0]]
            if sizes is not None:
                sizes[parts[0]] = int(parts[2])
    return blobs


def _read_blobs(shas: Sequence[str], root: Path = ROOT,
                max_bytes: int = PUSH_MAX_BLOB_BYTES) -> Iterable[tuple[str, bytes | None]]:
    """Stream (sha, content) via one `cat-file --batch`; None when skipped."""
    if not shas:
        return
    proc = subprocess.Popen(["git", "--no-replace-objects", "cat-file", "--batch"], cwd=root,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    assert proc.stdin
    assert proc.stdout
    stdin = proc.stdin

    def _feed() -> None:
        # One feeder thread instead of a write/flush/read round trip per
        # blob: the per-blob handshake measured >10 min over RC's history.
        try:
            stdin.write(("\n".join(shas) + "\n").encode())
            stdin.close()
        except OSError:
            pass

    feeder = threading.Thread(target=_feed, daemon=True)
    feeder.start()
    try:
        for sha in shas:
            header = proc.stdout.readline().decode("ascii", "replace").split()
            # S144-T-2869: the reply must name THIS object with a digit size,
            # and the body must arrive whole. A short read (git died mid-blob)
            # or an out-of-step reply was scanned as if it were the blob.
            name, kind, size_text = [*header, "", "", ""][:3]
            if (len(header) != len(_BATCH_FIELDS) or name != sha
                    or kind == "missing" or not size_text.isdigit()):
                raise GitFault(f"cat-file could not read {sha}")
            size = int(size_text)
            data = proc.stdout.read(size)
            if len(data) != size or proc.stdout.read(1) != b"\n":
                msg = f"cat-file returned a short read for {sha}"
                raise GitFault(msg)
            yield sha, (None if size > max_bytes else data)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=30)
        feeder.join(timeout=5)
        proc.stdout.close()


def _blob_text(data: bytes) -> str | None:
    """Return a blob's text, UTF-16 included; None when it is binary."""
    text = cp.decode_bytes(data)
    return None if "\0" in text[:_BINARY_HEAD] else text


def load_baseline(path: Path = BASELINE) -> set[tuple[str, str]]:
    """{(blob sha, class)} accepted by the reviewed baseline; absent = empty.

    Raises:
        ValueError: the baseline is not the documented shape; the caller
            reports FAULT (S144-T-2870: it ended the audit in a traceback).

    """
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    rows = doc.get("accepted", []) if isinstance(doc, dict) else None
    pairs = [_baseline_pair(row) for row in rows] if isinstance(rows, list) else [None]
    if None in pairs:
        msg = "baseline is not {'accepted': [{'blob': str, 'class': str}]}"
        raise ValueError(msg)
    return set(pairs)


def _baseline_pair(row: object) -> tuple[str, str] | None:
    """(blob, class) of one baseline row; None when either is not a string."""
    if isinstance(row, dict):
        blob, cls = row.get("blob"), row.get("class")
        if isinstance(blob, str) and isinstance(cls, str):
            return blob, cls
    return None


def scan_blobs(blobs: dict[str, str], baseline: set[tuple[str, str]],
               root: Path = ROOT, max_bytes: int = PUSH_MAX_BLOB_BYTES,
               sizes: dict[str, int] | None = None,
               ) -> tuple[list[tuple[str, str, cp.Finding]], dict]:
    """Return (findings as (blob, path, Finding), stats). Never a value."""
    stats = {"blobs": len(blobs), "scanned": 0, "skipped_binary": 0,
             "skipped_large": 0, "baselined": 0, "cap": max_bytes}
    todo = []
    for sha, path in blobs.items():
        if path.lower().endswith(_SKIP_SUFFIXES):
            stats["skipped_binary"] += 1
        elif sizes is not None and sizes.get(sha, 0) > max_bytes:
            stats["skipped_large"] += 1
        else:
            todo.append(sha)
    hits = []
    for sha, data in _read_blobs(todo, root=root, max_bytes=max_bytes):
        if data is None:
            stats["skipped_large"] += 1
            continue
        text = _blob_text(data)
        if text is None:
            stats["skipped_binary"] += 1
            continue
        stats["scanned"] += 1
        for f in cp.scan_text(text):
            if (sha, f.pattern_class) in baseline:
                stats["baselined"] += 1
                continue
            hits.append((sha, blobs[sha], f))
    return hits, stats


def _report(hits, stats, elapsed: float) -> None:
    for sha, path, f in hits:
        print(f"  {path}:{f.line_no}  blob={sha[:12]} class={f.pattern_class} "
              f"arm={f.arm}", file=sys.stderr)
    print(f"[credential-history] {len(hits)} finding(s); {stats['scanned']} "
          f"blob(s) scanned of {stats['blobs']} ({stats['skipped_binary']} "
          f"binary, {stats['skipped_large']} over {stats['cap']} bytes, "
          f"{stats['baselined']} baselined) in {elapsed:.1f}s",
          file=sys.stderr)


def run(rev_args_list: Sequence[Sequence[str]], root: Path = ROOT,
        baseline_path: Path = BASELINE,
        max_bytes: int = PUSH_MAX_BLOB_BYTES) -> int:
    t0 = time.monotonic()
    try:
        blobs: dict[str, str] = {}
        sizes: dict[str, int] = {}
        for rev_args in rev_args_list:
            for sha, path in list_blobs(rev_args, root=root, sizes=sizes).items():
                blobs.setdefault(sha, path)
        hits, stats = scan_blobs(blobs, load_baseline(baseline_path), root=root,
                                 max_bytes=max_bytes, sizes=sizes)
    except (GitFault, OSError, ValueError, KeyError) as exc:
        print(f"[credential-history] FAULT - scan did not run: {exc}. This is "
              "not a clean verdict.", file=sys.stderr)
        return EXIT_FAULT
    _report(hits, stats, time.monotonic() - t0)
    if hits:
        print("[credential-history] HALT - credential-shaped content in the "
              "objects above. Remove it from history, or if it is a reviewed "
              "fixture add its blob sha + class to "
              "tools/credential_history_baseline.json.", file=sys.stderr)
        return EXIT_HALT
    return EXIT_CLEAN


def _have(sha: str, root: Path = ROOT) -> bool:
    try:
        _git(["cat-file", "-e", sha + "^{commit}"], root=root)
        return True
    except GitFault:
        return False


def added_lines(rev_args: Sequence[str], root: Path = ROOT) -> dict[tuple[str, str], list[str]]:
    """{(commit, path): [added line, ...]} for every commit in the range.

    Pre-push scans what the push ADDS, not whole blobs: a blob-level scan would
    re-flag every reviewed fixture each time an unrelated line in its file
    changed, and a gate that halts on old content gets bypassed. A secret
    introduced by the push is, by definition, on an added line.
    """
    # A new ref's range is `<sha> ^a ^b ...` (one word per advertised sha), so
    # a plain-rev list goes on stdin rather than argv (Windows command-line cap).
    feed = stdin_revs(rev_args)
    # Each option keeps added text from being hidden (S144-T-2867, S144-T-3273):
    #   the prefixes    a user's diff.noprefix printed `+++ path` with no `b/`
    #   --text          "Binary files differ" for UTF-16, a NUL, a -diff path
    #   --no-textconv   a diff driver's command output instead of the content
    #   --root          log.showRoot=false prints no diff for a root commit
    #   -c              a merge commit's own content, in no parent's diff
    out = _git(["log", "--format=%x01%H", "-p", "-c", "--root", "--unified=0",
                "--text", "--no-textconv", "--full-index",
                "--no-color", "--no-ext-diff", "--no-renames",
                "--src-prefix=a/", "--dst-prefix=b/",
                *(["--stdin"] if feed is not None else rev_args)],
               stdin=feed.encode() if feed is not None else None, root=root)
    patch = _PatchLines()
    for raw in _plain(out).split("\n"):
        patch.feed(raw)
    for key, index in patch.unread.items():
        patch.found[key] = _merge_added(index, root)
    return {key: lines for key, lines in patch.found.items() if lines}


def _plain(data: bytes) -> str:
    """Decode patch or blob bytes, with the NULs of UTF-16 text taken out.

    Every pattern is ASCII, and UTF-16 ASCII without its NULs is plain ASCII.
    """
    return data.decode("utf-8", "replace").replace("\0", "")


def _merge_added(index: str, root: Path) -> list[str]:
    """Return the added lines of a merged file a combined diff will not print.

    `--text` does not reach a combined diff: it still says "Binary files
    differ". ``index`` is its `<parent>,<parent>..<result>` line; a line is
    added when no parent has it.
    """
    parents, _, result = index.partition("..")
    shas = [sha for sha in dict.fromkeys([result, *parents.split(",")])
            if sha.strip("0")]
    blobs = {sha: [line.rstrip("\r") for line in _plain(data or b"").split("\n")]
             for sha, data in _read_blobs(shas, root=root, max_bytes=sys.maxsize)}
    known = {line for sha in shas if sha != result for line in blobs[sha]}
    return [line for line in blobs.get(result, []) if line and line not in known]


class _PatchLines:
    """Collects added lines from `git log -p -c` output, one line at a time."""

    def __init__(self) -> None:
        self.found: dict[tuple[str, str], list[str]] = {}
        # Merged files git printed no lines for: {(commit, path): index line}.
        self.unread: dict[tuple[str, str], str] = {}
        self._commit = self._path = self._index = ""
        self._in_header = False
        self._marks = "+"  # one column per parent

    def feed(self, raw: str) -> None:
        if raw.startswith("\x01"):
            self._commit, self._path = raw[1:].strip(), ""
            self._in_header = False
        elif raw.startswith("diff --"):
            # Only a combined header names its path here: `diff --combined p`.
            _, kind, target = raw.split(" ", 2)
            combined = kind in _COMBINED
            self._path = _unquote_path(target) if combined else ""
            self._index, self._in_header = "", True
        elif self._in_header:
            self._header(raw)
        elif raw.startswith(self._marks) and self._wanted():
            line = raw[len(self._marks):].rstrip("\r")
            self.found.setdefault((self._commit, self._path), []).append(line)

    def _header(self, raw: str) -> None:
        # S144-T-2866: `+++ ` is a header only between `diff --` and the first
        # `@@`. An ADDED line whose content starts `++ ` also prints as
        # `+++ ...`; it was read as a header, blanking the path (every later
        # added line dropped) or pointing it at an exempt one.
        if raw.startswith("+++ "):
            self._path = _diff_target_path(raw[4:])
        elif raw.startswith("index "):
            self._index = raw.split(" ")[1]
        elif raw.startswith("@@"):
            self._in_header = False
            self._marks = "+" * (len(raw) - len(raw.lstrip("@")) - 1)
        elif raw == "Binary files differ" and self._wanted():
            self.unread[self._commit, self._path] = self._index

    def _wanted(self) -> bool:
        return bool(self._path) and not self._path.lower().endswith(_SKIP_SUFFIXES)


_COMBINED = ("--combined", "--cc")
_C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13,
              '"': 34, "\\": 92}
_OCTAL_DIGITS = 3  # git writes a byte as exactly three octal digits
_UNPARSED_PATH = "<unparsed-path>"
_QUOTE = '"'
_DST_PREFIX = "b/"


def _c_unquote(body: str) -> str | None:
    """Undo git's C-style path quoting; None when the escape is not git's."""
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out += ch.encode("utf-8")
            i += 1
            continue
        nxt = body[i + 1:i + 2]
        octal = body[i + 1:i + 1 + _OCTAL_DIGITS]
        if nxt in _C_ESCAPES:
            out.append(_C_ESCAPES[nxt])
            i += 2
        elif _is_octal_byte(octal):
            out.append(int(octal, 8))
            i += 1 + _OCTAL_DIGITS
        else:
            return None
    return out.decode("utf-8", "replace")


def _is_octal_byte(text: str) -> bool:
    """Tell whether ``text`` is three octal digits naming one byte (000-377)."""
    return (len(text) == _OCTAL_DIGITS and text[0] in "0123"
            and all(c in string.octdigits for c in text))


def _diff_target_path(target: str) -> str:
    """Return the repo path of a `+++ ` target; "" for /dev/null (S144-T-2867).

    git C-quotes a path holding a tab, a double quote, a backslash, a control
    character or (under the default core.quotePath) any non-ASCII byte, and
    appends a TAB to a name holding a space. A target that cannot be parsed
    still yields a label, so its added lines are scanned, never dropped, and
    the label is not a test or fixture path, so it is never leak-exempt.
    """
    if target == "/dev/null":
        return ""
    target = _unquote_path(target)
    path = target.removeprefix(_DST_PREFIX)
    return path if path and path != target else _UNPARSED_PATH


def _unquote_path(target: str) -> str:
    """Undo git's quoting or trailing TAB; a label when it cannot be parsed."""
    if target.startswith(_QUOTE) and target.endswith(_QUOTE) and target != _QUOTE:
        return _c_unquote(target[1:-1]) or _UNPARSED_PATH
    return target.removesuffix("\t")


def _chunks(lines: Sequence[str], cap: int) -> Iterable[tuple[int, str]]:
    """Split added lines into pieces of at most ``cap`` chars, on line breaks.

    A single line longer than ``cap`` is its own piece, scanned whole.

    Yields:
        (line offset of the piece, the piece's text).

    """
    start, size = 0, 0
    for i, line in enumerate(lines):
        if i > start and size + len(line) + 1 > cap:
            yield start, "\n".join(lines[start:i])
            start, size = i, 0
        size += len(line) + 1
    if start < len(lines):
        yield start, "\n".join(lines[start:])


def _scan_added(lines: Sequence[str], cap: int | None = None) -> list[cp.Finding]:
    """Credential findings over every added line, true line numbers kept.

    S144-T-2868: the text used to be cut at the cap, so the tail of a large
    added file was neither scanned nor counted.
    """
    cap = PUSH_MAX_BLOB_BYTES if cap is None else cap
    return [f._replace(line_no=f.line_no + offset)
            for offset, text in _chunks(lines, cap)
            for f in cp.scan_text(text)]


def _local_hosts_path(root: Path) -> Path:
    """The gitignored per-host config; a linked worktree reads the main tree's."""
    local = root / LOCAL_HOSTS_RELATIVE
    if local.exists():
        return local
    main = main_working_tree(root)
    if main is not None and (main / LOCAL_HOSTS_RELATIVE).exists():
        return main / LOCAL_HOSTS_RELATIVE
    return local


def local_leak_values(root: Path = ROOT, env: Mapping[str, str] | None = None,
                      hostname: str | None = None) -> tuple[str, ...]:
    """Return this host's literal identity values. NEVER printed by any caller.

    The identity keys of the gitignored ``ops/local_hosts.json`` plus the live
    computer name (``COMPUTERNAME`` and ``socket.gethostname()``; CLAUDE.md:
    never record it, probe it live). Placeholders, loopback and documentation
    addresses are dropped by ``credential_patterns.usable_leak_value``. An
    absent or malformed config contributes nothing; it is not a fault.
    """
    env = os.environ if env is None else env
    raw: list[str] = []
    try:
        doc = json.loads(_local_hosts_path(Path(root)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    if isinstance(doc, dict):
        for key in _LOCAL_HOST_KEYS:
            item = doc.get(key)
            raw.extend(i for i in (item if isinstance(item, list) else [item])
                       if isinstance(i, str))
    raw.append(env.get("COMPUTERNAME", "") or "")
    if hostname is None:
        try:
            hostname = socket.gethostname()
        except OSError:
            hostname = ""
    raw.append(hostname or "")
    out: list[str] = []
    seen: set[str] = set()
    for raw_value in raw:
        value = raw_value.strip()
        if cp.usable_leak_value(value) and value.lower() not in seen:
            seen.add(value.lower())
            out.append(value)
    return tuple(out)


def checkout_leak_paths(root: Path = ROOT) -> tuple[str, ...]:
    """Every spelling of this checkout's absolute path (and the main tree's)."""
    bases = [Path(root)]
    main = main_working_tree(Path(root))
    if main is not None:
        bases.append(main)
    out: list[str] = []
    for base in bases:
        try:
            resolved = str(base.resolve())
        except OSError:
            continue
        for variant in cp.checkout_path_variants(resolved):
            if variant not in out:
                out.append(variant)
    return tuple(out)


def _split_leaks(path: str, text: str, values: Sequence[str],
                 checkout_paths: Sequence[str]) -> tuple[list, list]:
    """(gate findings, advisory findings) for one path's text; [] when exempt."""
    if cp.is_leak_exempt(path):
        return [], []
    gate, advisory = [], []
    for f in cp.scan_leaks(text, tuple(values), tuple(checkout_paths)):
        (advisory if cp.is_advisory(f) else gate).append(f)
    return gate, advisory


def run_push(rev_args_list: Sequence[Sequence[str]], root: Path = ROOT,
             leak_values: Sequence[str] | None = None,
             checkout_paths: Sequence[str] | None = None) -> int:
    t0 = time.monotonic()
    hits = []
    leak_hits = []
    advisory = []
    lines_scanned = 0
    try:
        if leak_values is None:
            leak_values = local_leak_values(root)
        if checkout_paths is None:
            checkout_paths = checkout_leak_paths(root)
        seen: set[tuple[str, str]] = set()
        for rev_args in rev_args_list:
            for key, lines in added_lines(rev_args, root=root).items():
                if key in seen:
                    continue
                seen.add(key)
                lines_scanned += len(lines)
                hits.extend((key[0], key[1], f) for f in _scan_added(lines))
                for offset, text in _chunks(lines, PUSH_MAX_BLOB_BYTES):
                    gate, adv = _split_leaks(key[1], text, leak_values,
                                             checkout_paths)
                    leak_hits.extend((key[0], key[1],
                                      f._replace(line_no=f.line_no + offset))
                                     for f in gate)
                    advisory.extend((key[0], key[1],
                                     f._replace(line_no=f.line_no + offset))
                                    for f in adv)
    except (GitFault, OSError, ValueError) as exc:
        print(f"[credential-history] FAULT - push scan did not run: {exc}. "
              "This is not a clean verdict.", file=sys.stderr)
        return EXIT_FAULT
    for commit, path, f in hits + leak_hits:
        print(f"  {path}  commit={commit[:12]} added-line#{f.line_no} "
              f"class={f.pattern_class} arm={f.arm}", file=sys.stderr)
    for commit, path, f in advisory:
        print(f"  advisory {path}  commit={commit[:12]} added-line#{f.line_no} "
              f"class={f.pattern_class} arm={f.arm}", file=sys.stderr)
    print(f"[credential-history] push: {len(hits)} credential + {len(leak_hits)} "
          f"leak finding(s), {len(advisory)} advisory, over {lines_scanned} "
          f"added line(s) in {len(seen)} file-commit(s), "
          f"{time.monotonic() - t0:.1f}s", file=sys.stderr)
    if advisory:
        print("[leak-classes] advisory, not a halt: added lines carry a "
              "user-profile path. Prefer the %USERPROFILE% placeholder.",
              file=sys.stderr)
    if hits:
        print("[credential-history] HALT - the push ADDS credential-shaped "
              "content. Remove it, or mark a genuine fixture line with "
              f"`{cp.PRAGMA}`.", file=sys.stderr)
    if leak_hits:
        print("[leak-classes] HALT - the push ADDS network or machine identity "
              "(private LAN, tailnet, host name, checkout path). Code reads host "
              "values from the gitignored ops/local_hosts.json and derives the "
              "checkout root at run time; docs use an RFC 5737 address, <repo> "
              "or a named placeholder. Test and fixture paths are exempt.",
              file=sys.stderr)
    if hits or leak_hits:
        return EXIT_HALT
    return EXIT_CLEAN


def tracked_blobs(rev: str, root: Path = ROOT) -> list[tuple[str, str, int]]:
    """(blob sha, path, size) for every file tracked at ``rev``."""
    out = _git(["ls-tree", "-r", "-l", "-z", "--full-tree", rev], root=root)
    rows = []
    for record in out.decode("utf-8", "replace").split("\0"):
        meta, _, path = record.partition("\t")
        parts = meta.split()
        if not path or len(parts) != 4 or parts[1] != "blob":
            continue
        rows.append((parts[2], path, int(parts[3]) if parts[3].isdigit() else 0))
    return rows


def sweep_leaks(rev: str = "HEAD", root: Path = ROOT,
                leak_values: Sequence[str] | None = None,
                checkout_paths: Sequence[str] | None = None,
                max_bytes: int = PUSH_MAX_BLOB_BYTES) -> tuple[list, list, dict]:
    """(hits, exempt_hits, stats) over every file tracked at ``rev``.

    hits / exempt_hits are (path, Finding) - never a value. A blob shared by
    several paths is read once and attributed to each path.
    """
    if leak_values is None:
        leak_values = local_leak_values(root)
    if checkout_paths is None:
        checkout_paths = checkout_leak_paths(root)
    rows = tracked_blobs(rev, root=root)
    stats = {"files": len(rows), "scanned": 0, "skipped_binary": 0,
             "skipped_large": 0, "exempt_files": 0, "cap": max_bytes}
    todo: dict[str, list[str]] = {}
    for sha, path, size in rows:
        if path.lower().endswith(_SKIP_SUFFIXES):
            stats["skipped_binary"] += 1
        elif size > max_bytes:
            stats["skipped_large"] += 1
        else:
            todo.setdefault(sha, []).append(path)
    hits: list = []
    exempt: list = []
    values, paths = tuple(leak_values), tuple(checkout_paths)
    for sha, data in _read_blobs(list(todo), root=root, max_bytes=max_bytes):
        if data is None:
            stats["skipped_large"] += len(todo[sha])
            continue
        text = _blob_text(data)
        if text is None:
            stats["skipped_binary"] += len(todo[sha])
            continue
        findings = cp.scan_leaks(text, values, paths)
        for path in todo[sha]:
            stats["scanned"] += 1
            is_exempt = cp.is_leak_exempt(path)
            stats["exempt_files"] += int(is_exempt)
            (exempt if is_exempt else hits).extend((path, f) for f in findings)
    return hits, exempt, stats


def run_leak_sweep(rev: str = "HEAD", root: Path = ROOT,
                   leak_values: Sequence[str] | None = None,
                   checkout_paths: Sequence[str] | None = None) -> int:
    t0 = time.monotonic()
    try:
        hits, exempt, stats = sweep_leaks(rev, root=root, leak_values=leak_values,
                                          checkout_paths=checkout_paths)
    except (GitFault, OSError, ValueError) as exc:
        print(f"[leak-sweep] FAULT - sweep did not run: {exc}. This is not a "
              "clean verdict.", file=sys.stderr)
        return EXIT_FAULT
    gate = [(p, f) for p, f in hits if not cp.is_advisory(f)]
    advisory = [(p, f) for p, f in hits if cp.is_advisory(f)]
    for path, f in gate:
        print(f"  {path}:{f.line_no}  class={f.pattern_class} arm={f.arm}",
              file=sys.stderr)

    def _by_class(rows) -> str:
        lines = Counter(f.pattern_class for _p, f in rows)
        files = Counter(cls for _p, cls in {(p, f.pattern_class) for p, f in rows})
        return ", ".join(f"{c}={lines[c]} line(s)/{files[c]} file(s)"
                         for c in sorted(lines)) or "none"

    print(f"[leak-sweep] {rev}: {len(gate)} gate hit(s) outside test/fixture "
          f"paths; {len(advisory)} advisory; {len(exempt)} in exempt test/"
          f"fixture paths. {stats['scanned']} file(s) scanned of "
          f"{stats['files']} ({stats['skipped_binary']} binary, "
          f"{stats['skipped_large']} over {stats['cap']} bytes, "
          f"{stats['exempt_files']} exempt) in {time.monotonic() - t0:.1f}s",
          file=sys.stderr)
    print(f"[leak-sweep]   gate: {_by_class(gate)}", file=sys.stderr)
    print(f"[leak-sweep]   advisory: {_by_class(advisory)}", file=sys.stderr)
    print(f"[leak-sweep]   exempt: {_by_class(exempt)}", file=sys.stderr)
    return EXIT_HALT if gate else EXIT_CLEAN


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--all", action="store_true",
                   help="scan every blob reachable from any ref")
    g.add_argument("--pre-push", nargs="*", metavar="ARG",
                   help="remote name (and url); refs read from stdin")
    g.add_argument("--leak-sweep", nargs="?", const="HEAD", metavar="REV",
                   help="leak classes over every file tracked at REV (HEAD)")
    ns = ap.parse_args(argv)
    if ns.all:
        return run([["--all"]], max_bytes=ALL_MAX_BLOB_BYTES)
    if ns.leak_sweep is not None:
        return run_leak_sweep(ns.leak_sweep)
    remote = (ns.pre_push or ["origin"])[0]
    root = ROOT  # read at call time, not bound as a default at import
    lines = [ln for ln in sys.stdin.read().splitlines() if ln.strip()]
    # The sweep's shared resolver (S1, kit v19 parity): a new ref, or a remote
    # sha this clone lacks, is scanned against what `git ls-remote` advertises,
    # never against the local remote-tracking refs; ls-remote failing is FAULT.
    try:
        specs = resolve_push_ranges(root, lines, remote,
                                    have=lambda sha: _have(sha, root=root))
    except _RangeFault as exc:
        print(f"[credential-history] FAULT - push scan did not run: {exc}. "
              "This is not a clean verdict.", file=sys.stderr)
        return EXIT_FAULT
    ranges = [spec.args for spec in specs]
    if not ranges:
        return EXIT_CLEAN
    return run_push(ranges, root=root)


if __name__ == "__main__":
    sys.exit(main())
