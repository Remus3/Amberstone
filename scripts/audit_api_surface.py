r"""Report every Riot-adjacent HTTP endpoint the codebase touches, as CSV or Markdown.

scripts/audit_api_surface.py
----------------------------
Greps the codebase for every Riot-adjacent HTTP endpoint we touch (LCU,
Riot Web API, SGP, LiveClient) and emits a tabular CSV/Markdown report.

Why: Priority 9 of NEXT_SESSION_PLAN_2026-05-10.md. We want a single
source of truth for "which endpoints does RC actually call?" so we can:
  * Catch endpoints we should be using but aren't (Priority 8 mastery
    wiring is a known example).
  * Spot dead callers when an endpoint moves or changes auth.
  * Cross-reference docs/API.md for the internal :8888 surface.

Output:
  * stdout - Markdown report grouped by surface (LCU / Web / SGP /
    LiveClient / internal :8888).
  * --csv <path> - flat CSV with (surface, endpoint, file, line, snippet).
  * --md <path> - the Markdown report to a file instead of stdout.
  Both files are written with LF line endings on every OS, through a temp
  file, so a failed run never leaves a half-written report.

Exit codes: 0 the report covers every candidate file; 2 no report was written
(nothing to scan, or a candidate file could not be read - it is named on
stderr). A target that cannot be written is a traceback and exit 1.

Heuristics: we grep for endpoint-path literals in source files only; we
do NOT execute the HTTP layer. One row is one endpoint on one line. Fixture
and cache directories (SKIP_DIRS: data/, logs/, ops/ and more), `_archive`
directories and gitignored files are not scanned; tests/ and docs/ are. An
interpolation (`{puuid}`, `${id}`, `{quote(x, safe='')}`) is listed as
`{...}`, so one endpoint keeps one key however a caller spells its argument.

Not seen: a path whose root prefix is not literal in source, a dashboard route
behind a base-URL variable (`{base}/api/state`), LCU asset image paths
(`/lol-game-data/assets/ASSETS/...`).

Usage:
  python scripts\audit_api_surface.py
  python scripts\audit_api_surface.py --csv data/api_surface.csv
  python scripts\audit_api_surface.py --surface lcu  # one surface only
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import polled_json  # noqa: E402  (after sys.path insert)

# Exclude directories that contain fixtures, vendored data, or dated artifacts.
# `.claude` holds the agent worktrees (~40 full copies of the repo): MEASURED
# 2026-09-19, 112115 of the 117223 files the old walk returned sat under
# `.claude/worktrees`, so every callsite in the report was counted once per
# worktree. Not source; never scanned.
SKIP_DIRS = {
    ".git", ".github", ".claude", "__pycache__", "node_modules", ".playwright-mcp",
    "data", "logs", "ops", "ds_cache", "rewind_cache",
}
SKIP_PARTS = {"_archive"}
SKIP_FILE_SUFFIXES = {".log", ".jsonl", ".db", ".db-wal", ".db-shm",
                      ".png", ".jpg", ".jpeg", ".gif", ".ico",
                      ".pyc", ".pyo", ".mp4", ".webm"}
SKIP_FILES = {
    "audit_api_surface.py",   # this script
    "WAKEUP_NOTES.md",
    "ROADMAP.md",
    "BACKLOG.md",
    "AUDIT_PHASE_2_STATUS.md",
    "NEXT_SESSION_PLAN_2026-05-10.md",
    "CHANGELOG.md",
}

# An interpolation: {name}, ${name} or {any(expression, safe='')}.
_HOLE = r"\$?\{[^{}\n]*\}"
# The rest of a path after a "/": whole interpolations and path characters.
_REST = rf"(?:{_HOLE}|[A-Za-z0-9_\-/.$])+"
# A route on RC's own dashboard may be spelled with its loopback origin.
_DASHBOARD = rf"(?:https?://(?:127\.0\.0\.1|localhost|{_HOLE}):8888)?"

# (surface, regex) pairs. Group 1 is the endpoint path; `_endpoint` trims it.
# Within a surface no two patterns may match the same path: each match is a
# callsite in the report.
PATTERNS: dict[str, list[re.Pattern]] = {
    "lcu": [
        # /lol-<plugin>/vN, with or without a path after it. The game-data
        # plugin puts an "assets" segment before its version.
        re.compile(rf"""(/lol-[a-z0-9\-]+(?:/assets)?/v\d+(?:/{_REST})?)"""),
        re.compile(rf"""(/riotclient/{_REST})"""),
        re.compile(rf"""(/entitlements/v\d+(?:/{_REST})?)"""),
    ],
    "web": [
        # /lol/<service>/vN, /tft/<service>/vN, /riot/account/v1: every
        # product family, so a new service is listed without an edit here.
        re.compile(rf"""(/(?:lol|tft|riot)/[a-z0-9\-]+/v\d+(?:/{_REST})?)"""),
    ],
    "sgp": [
        # The match-history service behind the client's session token.
        re.compile(rf"""(/match-history-query/v\d+(?:/{_REST})?)"""),
    ],
    "liveclient": [
        # LiveClient runs on 127.0.0.1:2999 - endpoints under /liveclientdata/.
        re.compile(rf"""(/liveclientdata/{_REST})"""),
    ],
    "internal": [
        # RC's own dashboard surface - distinguish from the upstream surfaces.
        # docs/API.md is the canonical list; this regex catches Python/JS
        # references to local routes so we can cross-check that doc. The path
        # must open a string; what follows it (a query string, the closing
        # quote) does not matter.
        re.compile(rf"""['"`]{_DASHBOARD}(/api/{_REST})"""),
    ],
}

SURFACE_TITLES = {
    "lcu": "LCU (League Client) - `https://127.0.0.1:<port>`",
    "web": "Riot Web API - `https://<region>.api.riotgames.com`",
    "sgp": "SGP (League session gateway) - `https://<shard>.pp.sgp.pvp.net`",
    "liveclient": "LiveClient API - `https://127.0.0.1:2999`",
    "internal": "Internal RC dashboard - `https://127.0.0.1:8888`",
}

# Where a backtick opens a string. Elsewhere it is prose markup.
TEMPLATE_SUFFIXES = {".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".html"}

# Files to scan - restrict to source extensions so we don't grep through
# binary data, lockfiles, etc.
SCAN_SUFFIXES = TEMPLATE_SUFFIXES | {
    ".py", ".ps1", ".bat", ".md", ".json", ".yaml", ".yml", ".sh",
}


def _warn(message: str) -> None:
    """Write one line to stderr, so a captured stdout report stays clean."""
    sys.stderr.write(f"audit_api_surface: {message}\n")


def _git_ignored() -> tuple[frozenset[str], frozenset[str]]:
    """(ignored dirs, ignored files) as root-relative posix paths, as git reports them.

    SKIP_DIRS is a hand list and lags the .gitignore: MEASURED 2026-10-27
    (RM-988), 2924 of the 6613 files the walk returned in the main checkout
    were gitignored (python-embed/, moon_sync_inbox/, .superpowers/ and more),
    and a sibling's note in moon_sync_inbox/ put an endpoint RC never calls
    into the report. One git call is the authority: `--directory` collapses an
    ignored dir to one "dir/" entry, and a file-pattern ignore outside such a
    dir comes back as a bare file entry. Outside a git work tree, or if git is
    missing, both sets are empty, the walk falls back to the name lists, and
    stderr says so.
    Same shape as tools/gen_archmap.py `_git_ignored` (RM-985, RM-989).
    """
    try:
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z", "--others", "--ignored",
             "--exclude-standard", "--directory"],
            capture_output=True,
            timeout=60,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _warn(f"git failed ({type(exc).__name__}); gitignored files may be counted")
        return frozenset(), frozenset()
    if proc.returncode != 0:
        _warn(f"git exited {proc.returncode}; gitignored files may be counted")
        return frozenset(), frozenset()
    entries = [e for e in proc.stdout.decode("utf-8", errors="replace").split("\0") if e]
    dirs = frozenset(e.rstrip("/") for e in entries if e.endswith("/"))
    files = frozenset(e for e in entries if not e.endswith("/"))
    return dirs, files


def iter_source_files() -> list[Path]:
    """Candidate source files under ROOT, excluding fixture/data dirs, sorted.

    Scoping, not filtering: the walk PRUNES. A directory whose name is in
    SKIP_DIRS or SKIP_PARTS is removed from os.walk's dirnames in place and
    never entered. The pre-fix `ROOT.rglob("*")` + parts-filter enumerated
    every directory under the repo root before the filter ran (same defect
    family as core/hot_reload.py and tools/gen_archmap.py). File-level
    filters (suffix, name) are unchanged. A directory git reports as ignored
    is pruned the same way, and an ignored file is skipped (`_git_ignored`).
    """
    ignored_dirs, ignored_files = _git_ignored()
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel = Path(dirpath).relative_to(ROOT).as_posix()
        prefix = "" if rel == "." else rel + "/"
        # Prune in place: a skipped directory is never descended.
        dirnames[:] = [
            n for n in dirnames
            if n not in SKIP_DIRS and n not in SKIP_PARTS
            and prefix + n not in ignored_dirs
        ]
        for name in filenames:
            if prefix + name in ignored_files:
                continue
            path = Path(dirpath, name)
            suffix = path.suffix.lower()
            if suffix in SKIP_FILE_SUFFIXES:
                continue
            if name in SKIP_FILES:
                continue
            if suffix not in SCAN_SUFFIXES:
                continue
            out.append(path)
    return sorted(out)


def _endpoint(raw: str) -> str:
    """Return the report key for a matched path."""
    # `/api/last-match${qs}`: an interpolation glued to the end of a name is a
    # query string, not a path segment.
    path = re.sub(r"(?<=[A-Za-z0-9])\$\{[^{}]*\}$", "", raw)
    return re.sub(_HOLE, "{...}", path).rstrip(".")


def scan_file(path: Path, surfaces: list[str]) -> list[dict]:
    """Return one row per endpoint per line of ``path`` for the requested surfaces."""
    # An unreadable file raises OSError: the caller decides, because a skipped
    # file would make the report read as complete.
    rows: list[dict] = []
    templates = path.suffix.lower() in TEMPLATE_SUFFIXES
    text = path.read_text(encoding="utf-8", errors="replace")
    # Not splitlines(): it also breaks on form feeds and U+2028, which shifts
    # every later line number away from what an editor shows.
    for i, line in enumerate(text.split("\n"), 1):
        for surface in surfaces:
            # A dict, not a set: rows keep the order of the line.
            found = {
                _endpoint(m.group(1)): None
                for pat in PATTERNS[surface]
                for m in pat.finditer(line)
                if templates or not m.group(0).startswith("`")
            }
            rows.extend({
                "surface": surface,
                "endpoint": endpoint,
                "file": path.relative_to(ROOT).as_posix(),
                "line": i,
                "snippet": line.strip()[:160],
            } for endpoint in found)
    return rows


def aggregate(rows: list[dict]) -> dict:
    """Group rows by (surface, endpoint) for the markdown summary."""
    out: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        out[(r["surface"], r["endpoint"])].append(r)
    return out


def _write_whole(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` in one step, LF kept, old file safe on failure."""
    polled_json.atomic_write_text(path, text)


def write_csv(rows: list[dict], path: Path) -> None:
    # lineterminator: the csv default is "\r\n" on every OS, and the CSV is
    # tracked (data/api_surface.csv, eol=lf). RM-481 residual.
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=["surface", "endpoint", "file", "line", "snippet"],
                       lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    _write_whole(path, buf.getvalue())


def _code_cell(snippet: str) -> str:
    """Return ``snippet`` as one markdown code span that is safe in a table cell."""
    # The fence is longer than any backtick run inside, and a snippet that starts
    # or ends with a backtick is padded, as CommonMark requires.
    longest = max((len(run) for run in re.findall(r"`+", snippet)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if snippet.startswith("`") or snippet.endswith("`") else ""
    return f"{fence}{pad}{snippet}{pad}{fence}".replace("|", r"\|")


def render_markdown(grouped: dict) -> str:
    """Return a markdown report grouped by surface."""
    by_surface: dict[str, list[tuple[str, list[dict]]]] = defaultdict(list)
    for (surface, endpoint), entries in grouped.items():
        by_surface[surface].append((endpoint, entries))

    lines: list[str] = [
        "# API surface audit",
        "",
        "Generated by `scripts/audit_api_surface.py` - Priority 9 of",
        "`NEXT_SESSION_PLAN_2026-05-10.md`. Each section lists endpoints",
        "RC's source code references, with caller file + line.",
        "",
        "**Limitations:** grep-only (no runtime tracing); dynamic paths whose",
        "root prefix is not literal in source will be missed. Cross-check",
        "`docs/API.md` for the internal dashboard surface - it's the",
        "canonical list for `/api/*` routes.",
        "",
    ]
    for surface, title in SURFACE_TITLES.items():
        if surface not in by_surface:
            continue
        endpoints = sorted(by_surface[surface], key=lambda e: e[0])
        lines.append(f"## {title}")
        lines.append("")
        lines.append(f"_{len(endpoints)} distinct endpoints across "
                     f"{sum(len(e[1]) for e in endpoints)} callsites_")
        lines.append("")
        for endpoint, entries in endpoints:
            lines.append(f"### `{endpoint}`")
            lines.append("")
            lines.append("| File | Line | Snippet |")
            lines.append("|------|------|---------|")
            # cap at 8 callsites per endpoint to keep doc readable
            shown = entries[:8]
            lines.extend(
                f"| `{e['file']}` | {e['line']} | {_code_cell(e['snippet'])} |"
                for e in shown
            )
            if len(entries) > 8:
                lines.append(f"| ... | | _{len(entries) - 8} more callsites omitted_ |")
            lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.strip(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--csv", default="",
                        help="Write CSV output to this path (in addition to stdout markdown)")
    parser.add_argument("--surface",
                        choices=tuple(PATTERNS),
                        action="append",
                        help="Restrict scan to a single surface (repeatable)")
    parser.add_argument("--md", default="",
                        help="Write markdown report to this path instead of stdout")
    args = parser.parse_args()

    # dict.fromkeys: a surface named twice is still one scan.
    surfaces = list(dict.fromkeys(args.surface or PATTERNS))
    files = iter_source_files()
    if not files:
        _warn(f"no source files under {ROOT}; no report written")
        return 2
    rows: list[dict] = []
    unreadable = 0
    for f in files:
        try:
            rows.extend(scan_file(f, surfaces))
        except FileNotFoundError:
            continue  # deleted since the walk: it has no callsites
        except OSError as exc:
            unreadable += 1
            _warn(f"cannot read {f.relative_to(ROOT).as_posix()} ({type(exc).__name__})")
    if unreadable:
        _warn(f"{unreadable} file(s) not scanned; no report written")
        return 2

    grouped = aggregate(rows)
    md = render_markdown(grouped)

    if args.md:
        out = Path(args.md)
        _write_whole(out, md)
        print(f"Wrote markdown report -> {out}", file=sys.stderr)
    else:
        # A snippet can hold any character; a cp1252 console or pipe cannot.
        # Escape what it lacks instead of dying after the whole scan.
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        sys.stdout.write((md + "\n").encode(encoding, "backslashreplace").decode(encoding))

    if args.csv:
        out = Path(args.csv)
        write_csv(rows, out)
        print(f"Wrote CSV -> {out} ({len(rows)} rows)", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
