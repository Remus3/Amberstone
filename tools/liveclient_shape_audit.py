"""Live Client shape audit (RM-601, directive X-01).

Provenance: idea from external reference E (re-implemented from the behaviour
description only; no code taken).

Re-parses one or more locally CAPTURED ``/liveclientdata/allgamedata`` JSON
payloads and prints three lists:

1. EVENT NAMES WITH NO RC CONSUMER - every ``EventName`` value seen in the
   captures that no RC source file consumes.
2. MODELLED FIELDS WITH THE WRONG JSON TYPE - fields RC models (``SCHEMA``
   below) whose observed JSON type differs from the expected one, e.g.
   ``Stolen`` arriving as the string "True" instead of a bool.
3. KEYS NOTHING READS - payload key names that appear nowhere in RC source.

Captures name other players. Keep them in a GITIGNORED path (for example
``ops/runtime/liveclient_captures/``) and never commit one; committed test
fixtures are synthetic and name-scrubbed.

How "consumed" is derived (a static, deliberately loose heuristic)
------------------------------------------------------------------
The scan walks the RC source directories in ``SOURCE_DIRS`` plus the ``.py``
files at the repo root, skipping ``tests/`` and ``tools/`` (so test fixtures,
allowlists and this tool's own schema never count as a consumer).

* An EventName counts as CONSUMED when it appears as a quoted string literal
  (single or double quotes, exact match) in any scanned ``.py`` / ``.js`` file
  that also contains the token ``EventName``. That is how every RC consumer
  is written today (``ev.get("EventName") == "DragonKill"``, or a name map
  next to such a read). It over-approximates (a literal in such a file need
  not be compared against EventName), so a name reported UNCONSUMED really
  has no literal anywhere near an EventName read.
* A payload KEY counts as READ when its name appears as a quoted literal in
  any scanned file, or (``.js`` only) as a ``.name`` property access. Also an
  over-approximation, so "unread" is a strong claim.

Usage::

    python tools/liveclient_shape_audit.py <capture.json | dir-of-captures>

A capture may be the raw allgamedata object or a ``{"data": {...}}`` wrapper
(the relay cache shape). Exit code is 0; this is a report, not a gate (the
gate over the SYNTHETIC fixture is tests/test_liveclient_shape_audit_rm601.py).

Input hardening (s144 true-audit, S144-T-1609..1615; tests in
tests/test_liveclient_shape_audit_true_audit_s144t445.py):

* A file counts as a payload only when, after the wrapper unwrap, it is a JSON
  object carrying at least one allgamedata top-level key (``ALLGAMEDATA_KEYS``).
  A null relay wrapper, ``{}`` or a side file is skipped, not counted.
* A file that cannot be read, is not JSON, nests deeper than ``json`` can
  parse, or is over ``MAX_CAPTURE_BYTES`` is skipped; the CLI names every
  skipped file and its reason on stderr.
* The payload walk is iterative, so any depth ``json`` parsed is walked.
* NaN / Infinity (and ``1e400``, which parses to inf) are typed
  ``nonfinite`` and so reported against a modelled number field.
* Report rows are ASCII (payload text backslash-escaped), and a mismatch
  example prints a container as its shape only and truncates a long scalar,
  so a mis-typed roster never dumps player rows into the report.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

try:
    from tools.hand_saved_text import read_hand_saved
except ImportError:  # run as a script: tools/ is sys.path[0]
    from hand_saved_text import read_hand_saved

REPO_ROOT = Path(__file__).resolve().parent.parent

SOURCE_DIRS = ("app", "coaches", "core", "dashboard", "game_reader", "lcu",
               "modes", "modules", "coach_integration", "web/js")
_SKIP_PARTS = {"__pycache__", "node_modules", "_archive", "tests", "tools"}

_QUOTED = re.compile(r"""["']([A-Za-z_][A-Za-z0-9_]*)["']""")
_JS_PROP = re.compile(r"\.([A-Za-z_][A-Za-z0-9_]*)")
_INT_KEY = re.compile(r"-?[0-9]+")

# Top-level keys of a /liveclientdata/allgamedata object; a loaded JSON object
# carrying none of them is not a capture (S144-T-1611).
ALLGAMEDATA_KEYS = ("activePlayer", "allPlayers", "events", "gameData")
# A real allgamedata capture is well under 1 MiB; anything past this is not
# one and is skipped unread rather than loaded whole (S144-T-1615).
MAX_CAPTURE_BYTES = 32 * 1024 * 1024
# Longest scalar example kept in a type-mismatch row (S144-T-1613).
_EXAMPLE_MAX = 40

_NUM = "number"
# Modelled field path -> expected JSON type. "[]" marks a list element.
# Expected types are the documented wire types; "number" = int or float.
SCHEMA: dict[str, str] = {
    "activePlayer": "object",
    "activePlayer.level": "int",
    "activePlayer.currentGold": _NUM,
    "activePlayer.summonerName": "str",
    "allPlayers": "list",
    "allPlayers[].championName": "str",
    "allPlayers[].team": "str",
    "allPlayers[].level": "int",
    "allPlayers[].isDead": "bool",
    "allPlayers[].respawnTimer": _NUM,
    "allPlayers[].items": "list",
    "allPlayers[].items[].itemID": "int",
    "allPlayers[].scores": "object",
    "allPlayers[].scores.kills": "int",
    "allPlayers[].scores.deaths": "int",
    "allPlayers[].scores.assists": "int",
    "allPlayers[].scores.creepScore": "int",
    "allPlayers[].scores.wardScore": _NUM,
    "events": "object",
    "events.Events": "list",
    "events.Events[].EventID": "int",
    "events.Events[].EventName": "str",
    "events.Events[].EventTime": _NUM,
    "events.Events[].KillerName": "str",
    "events.Events[].VictimName": "str",
    "events.Events[].Assisters": "list",
    "events.Events[].DragonType": "str",
    "events.Events[].Stolen": "bool",
    "events.Events[].TurretKilled": "str",
    "events.Events[].InhibKilled": "str",
    "gameData": "object",
    "gameData.gameTime": _NUM,
    "gameData.gameMode": "str",
    "gameData.mapNumber": "int",
}


def _json_type(v: object) -> str:
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        # No JSON encoder emits NaN / Infinity, and "1e400" parses to inf:
        # either is a wire anomaly, never a valid number (S144-T-1614).
        return "float" if math.isfinite(v) else "nonfinite"
    if isinstance(v, str):
        return "str"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "object"
    return "null" if v is None else type(v).__name__


def _type_ok(expected: str, got: str) -> bool:
    if expected == _NUM:
        return got in ("int", "float")
    return expected == got


def _object_shaped_list(v: object) -> bool:
    return (isinstance(v, dict) and bool(v)
            and all(isinstance(k, str) and _INT_KEY.fullmatch(k) for k in v))


# -- source scan ---------------------------------------------------------------

def _source_files(root: Path):
    for rel in SOURCE_DIRS:
        base = root / rel
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if p.suffix not in (".py", ".js") or not p.is_file():
                continue
            if _SKIP_PARTS.intersection(p.relative_to(root).parts):
                continue
            yield p
    for p in sorted(root.glob("*.py")):
        yield p


def scan_source(root: Path = REPO_ROOT) -> tuple[set[str], set[str]]:
    """Return (event_literals, key_names) per the module docstring method."""
    event_literals: set[str] = set()
    key_names: set[str] = set()
    for p in _source_files(root):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lits = set(_QUOTED.findall(text))
        key_names |= lits
        if p.suffix == ".js":
            key_names |= set(_JS_PROP.findall(text))
        if "EventName" in text:
            event_literals |= lits
    return event_literals, key_names


def consumed_event_names(root: Path = REPO_ROOT) -> set[str]:
    return scan_source(root)[0]


# -- payload walk --------------------------------------------------------------

def _load_one(f: Path) -> tuple[dict | None, str]:
    """(payload, "") for an allgamedata capture, else (None, skip reason)."""
    try:
        if f.stat().st_size > MAX_CAPTURE_BYTES:
            return None, "too large"
        text = read_hand_saved(f)
    except UnicodeDecodeError:
        return None, "not UTF-8 or UTF-16 text"
    except OSError:
        return None, "unreadable"
    try:
        obj = json.loads(text)
    except RecursionError:
        return None, "nested too deep"
    except ValueError:
        return None, "not JSON"
    if (isinstance(obj, dict) and "gameData" not in obj
            and isinstance(obj.get("data"), dict)):
        obj = obj["data"]
    if not isinstance(obj, dict) or not any(k in obj for k in ALLGAMEDATA_KEYS):
        return None, "not an allgamedata object"
    return obj, ""


def load_payloads(path: Path, skipped: list | None = None) -> list[dict]:
    """Load one capture or every ``*.json`` in a directory (non-recursive).

    A file that is not an allgamedata capture is left out; when ``skipped``
    is a list, one ``(file name, reason)`` pair is appended per such file.
    """
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    out: list[dict] = []
    for f in files:
        obj, reason = _load_one(f)
        if obj is None:
            if skipped is not None:
                skipped.append((f.name, reason))
            continue
        out.append(obj)
    return out


def _walk(node: object, path: str, sink: list) -> None:
    """Append (path, key, value) for every dict entry under ``node``.

    Pre-order, depth-first, in key order. Iterative (an explicit stack of
    iterators), so a payload nested as deep as ``json`` can parse never
    raises RecursionError here (S144-T-1610).
    """
    stack: list = [(iter((node,)), path, True)]
    while stack:
        it, base, bare = stack[-1]
        nxt = next(it, _END)
        if nxt is _END:
            stack.pop()
            continue
        if bare:
            cur, cur_path = nxt, base
        else:
            k, cur = nxt
            if not isinstance(k, str) or k.startswith("_"):
                continue
            cur_path = f"{base}.{k}" if base else k
            sink.append((cur_path, k, cur))
        if isinstance(cur, list) or _object_shaped_list(cur):
            items = cur if isinstance(cur, list) else list(cur.values())
            stack.append((iter(items), cur_path + "[]", True))
        elif isinstance(cur, dict):
            stack.append((iter(cur.items()), cur_path, False))


_END = object()


def event_names(payloads: list[dict]) -> set[str]:
    names: set[str] = set()
    for pl in payloads:
        sink: list = []
        _walk(pl, "", sink)
        for path, _k, v in sink:
            if path == "events.Events[].EventName" and isinstance(v, str):
                names.add(v)
    return names


def audit(payloads: list[dict], root: Path = REPO_ROOT) -> dict:
    """The three report lists, each sorted, as a dict."""
    event_literals, key_names = scan_source(root)
    seen_events: set[str] = set()
    mismatches: dict[tuple[str, str, str], list] = {}
    unread: set[str] = set()
    for pl in payloads:
        sink: list = []
        _walk(pl, "", sink)
        for path, key, v in sink:
            if path == "events.Events[].EventName" and isinstance(v, str):
                seen_events.add(v)
            want = SCHEMA.get(path)
            if want is not None:
                got = _json_type(v)
                if not _type_ok(want, got):
                    bucket = mismatches.setdefault((path, want, got), [])
                    if len(bucket) < 3 and v not in bucket:
                        bucket.append(v)
            if key not in key_names:
                unread.add(path)
    return {
        "unconsumed_events": sorted(seen_events - event_literals),
        "type_mismatches": [
            f"{p}: expected {w}, got {g} (e.g. {', '.join(_example(x) for x in ex)})"
            for (p, w, g), ex in sorted(mismatches.items())
        ],
        "unread_keys": sorted(unread),
    }


def _example(v: object) -> str:
    """One bounded, ASCII example value for a type-mismatch row.

    A container prints as its shape only: a roster sent as an object would
    otherwise dump every player row (riot ids included) onto one line. A
    scalar is ``ascii()``-escaped and cut to ``_EXAMPLE_MAX`` characters
    (S144-T-1612, S144-T-1613).
    """
    if isinstance(v, dict):
        return f"<object, {len(v)} keys>"
    if isinstance(v, list):
        return f"<list, {len(v)} items>"
    text = ascii(v)
    if len(text) > _EXAMPLE_MAX:
        text = text[:_EXAMPLE_MAX] + "..."
    return text


def _ascii_row(row: object) -> str:
    """Backslash-escape any non-ASCII payload text (S144-T-1612)."""
    return str(row).encode("ascii", "backslashreplace").decode("ascii")


def format_report(rep: dict, n_payloads: int) -> str:
    """The three lists as plain text; every byte is ASCII whatever the payload."""
    lines = [f"Live Client shape audit over {n_payloads} payload(s)"]
    for title, key in (("EventName values with no RC consumer", "unconsumed_events"),
                       ("Modelled fields with a mismatched JSON type", "type_mismatches"),
                       ("Keys nothing in RC reads", "unread_keys")):
        rows = rep[key]
        lines.append("")
        lines.append(f"== {title} ({len(rows)}) ==")
        if rows:
            lines.extend(f"  {_ascii_row(r)}" for r in rows)
        else:
            lines.append("  (none)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", help="captured allgamedata JSON file or a directory of them")
    args = ap.parse_args(argv)
    skipped: list = []
    payloads = load_payloads(Path(args.path), skipped=skipped)
    if skipped:
        names = ", ".join(f"{name} ({reason})" for name, reason in skipped)
        print(_ascii_row(f"skipped {len(skipped)} capture(s): {names}"),
              file=sys.stderr)
    if not payloads:
        print(_ascii_row(f"no readable allgamedata payloads at {args.path}"),
              file=sys.stderr)
        return 0
    print(format_report(audit(payloads), len(payloads)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
