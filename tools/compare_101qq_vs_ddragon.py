"""Align Tencent 101.qq.com hero IDs to RC's DDragon champion keys
(item 187 Slice G follow-up; ROADMAP L132).

Companion to tools/probe_101qq_hero_rank_double.py. Where the probe
script just SUMMARIZES the captured payload shape, this script tries to
build a complete `tencent_id -> ddragon_name` map and reports any
mismatches. Output is the canonical id_map.json the live duo-synergy
consumer `core/smoothed_rates_101qq.py` loads.

Trust boundary: the capture, the DDragon cache (index and champion.json)
and the override file are all untrusted. A wrong-shaped file reads as
absent and a junk entry or id is skipped, never a raise; an override file
that exists but cannot be used is named on stderr. `--out` refuses to
replace the id map when nothing aligned (exit 1, prior map kept).

Override hook: an optional `data/external/101qq_hero_id_map.json` file
of the same shape (overlaid LAST) lets the operator hand-correct
mismatches without re-running the comparison.

Standard library plus tools/hand_saved_text.py at import time. The `--out`
writer imports core.polled_json lazily (RM-258). ASCII-clean.

Usage:
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/compare_101qq_vs_ddragon.py --json C:/path/to/captured.json
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/compare_101qq_vs_ddragon.py --json ... --out data/external/101qq_id_map.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    from tools.hand_saved_text import read_hand_saved
except ImportError:  # run as a script: tools/ is sys.path[0]
    from hand_saved_text import read_hand_saved

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DDRAGON_CACHE_ROOT = _REPO_ROOT / "data" / "meta_build" / "ddragon"
_SEMVER_DIR_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


def _ddragon_champion_json() -> Path:
    """Newest cached champion.json under data/meta_build/ddragon/.

    Resolved via _index.json latest_pulled first, then the newest semver
    dir present - the cache keeps only current+previous patches (item 397
    retention), so a pinned patch dir rotates out from under a literal."""
    index = _read_json(_DDRAGON_CACHE_ROOT / "_index.json")
    ver = index.get("latest_pulled") if isinstance(index, dict) else None
    # Only a bare ASCII x.y.z names a cache dir: anything else (a number,
    # "../x", a trailing newline) would build a path outside the cache.
    if isinstance(ver, str) and _SEMVER_DIR_RE.fullmatch(ver):
        p = _DDRAGON_CACHE_ROOT / ver / "champion.json"
        if p.exists():
            return p
    dirs = [d for d in _DDRAGON_CACHE_ROOT.glob("*")
            if d.is_dir() and _SEMVER_DIR_RE.fullmatch(d.name)]
    dirs.sort(key=lambda d: tuple(int(x) for x in d.name.split(".")), reverse=True)
    for d in dirs:
        p = d / "champion.json"
        if p.exists():
            return p
    return _DDRAGON_CACHE_ROOT / "_absent" / "champion.json"
_OPERATOR_OVERRIDE = _REPO_ROOT / "data" / "external" / "101qq_hero_id_map.json"


def _read_json(path: Path) -> object:
    """Parse a JSON file; None when it is absent, unreadable or malformed."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    # UnicodeDecodeError and JSONDecodeError are ValueErrors; a too-deep
    # body raises RecursionError out of the decoder.
    except (OSError, ValueError, RecursionError):
        return None


def _norm_id(value: object) -> str | None:
    """Return a champion id or name as stripped text, or None for junk."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value) if value >= 0 else None
    if isinstance(value, float):
        # is_integer() is False for NaN and both infinities.
        return str(int(value)) if value >= 0 and value.is_integer() else None
    if isinstance(value, str):
        return value.strip() or None
    return None


def load_ddragon_keys() -> dict:
    """Return both id-keyed and name-keyed views of DDragon champions."""
    out: dict = {"by_id": {}, "by_name_lower": {}}
    raw = _read_json(_ddragon_champion_json())
    data = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(data, dict):
        return out
    for name, payload in data.items():
        if not isinstance(payload, dict) or not name.strip():
            continue
        key = _norm_id(payload.get("key"))
        if key is not None and key.isascii() and key.isdigit():
            out["by_id"][key] = name
        out["by_name_lower"][name.lower()] = name
    return out


def _clean_override(raw: object) -> dict:
    """Keep only text-keyed rows naming a non-blank champion."""
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        tid = _norm_id(k)
        if tid is not None and isinstance(v, str) and v.strip():
            out[tid] = v.strip()
    return out


def load_override() -> dict:
    """Operator's hand-corrections layered last. Schema: {tencent_id: ddragon_name}."""
    # A person edits this file, so an ignored one is named: silence would read
    # as "the correction did not help". Only an absent file is normal.
    try:
        raw = json.loads(read_hand_saved(_OPERATOR_OVERRIDE))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        problem = str(exc)
    else:
        if isinstance(raw, dict):
            return _clean_override(raw)
        problem = "not a JSON object"
    sys.stderr.write("WARNING: override file ignored: "
                     f"{_OPERATOR_OVERRIDE.name}: {problem}\n")
    return {}


def unwrap_envelope(payload: object) -> object:
    """Unwrap Tencent's `{code, data, message}` envelope if present.

    Item 198 capture (2026-05-26) showed the live shape is
    `{"code":0,"data":[{...pair-records...}],"message":"success"}` with
    pair records living in `data[]`. Returns `payload["data"]` when the
    envelope is detected (an empty list when `data` is neither a list nor
    a dict, as in an error envelope); otherwise returns `payload`."""
    if isinstance(payload, dict) and {"code", "data", "message"} <= payload.keys():
        data = payload["data"]
        return data if isinstance(data, (list, dict)) else []
    return payload


def _collect_ids(payload: object) -> list:
    """Return all champion IDs referenced in the payload.

    Handles both shapes:
    (a) dict-of-pairs (synthetic / hypothetical): top-level keys are IDs
    (b) list-of-pair-records (item 198 actual capture): each record has
        `championid1` + `championid2` numeric-string fields
    """
    raw: list = []
    if isinstance(payload, dict):
        raw.extend(payload)
    elif isinstance(payload, list):
        for rec in payload:
            if isinstance(rec, dict):
                raw.extend(rec.get(f) for f in ("championid1", "championid2"))
    ids: list = []
    for v in raw:
        s = _norm_id(v)
        if s is not None and s not in ids:
            ids.append(s)
    return ids


def build_alignment(payload: object, ddragon: dict, override: dict) -> dict:
    """Walk the captured payload's champion IDs and try to map each to a
    DDragon canonical name. Accepts either dict-of-pairs (synthetic) or
    list-of-pair-records (item 198 actual capture shape)."""
    aligned: dict = {}
    unmatched: list = []
    override = _clean_override(override)
    ids = _collect_ids(payload)
    if not ids:
        return {"aligned": aligned, "unmatched": unmatched, "note": "no champion IDs found in payload"}
    for s in ids:
        if s in override:
            aligned[s] = override[s]
            continue
        if s in ddragon["by_id"]:
            aligned[s] = ddragon["by_id"][s]
            continue
        if s.lower() in ddragon["by_name_lower"]:
            aligned[s] = ddragon["by_name_lower"][s.lower()]
            continue
        unmatched.append(s)
    return {"aligned": aligned, "unmatched": unmatched, "note": ""}


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Align captured 101.qq.com hero IDs to DDragon champion names.",
    )
    parser.add_argument("--json", required=True, help="Path to captured JSON payload on disk.")
    parser.add_argument(
        "--out",
        default="",
        help="Optional output path for canonical id_map.json. If omitted, only prints to stdout.",
    )
    args = parser.parse_args(argv)

    json_path = Path(args.json)
    if not json_path.exists():
        print(f"ERROR: JSON file not found: {json_path}", file=sys.stderr)
        return 1
    try:
        raw_payload = json.loads(read_hand_saved(json_path))
    except (OSError, ValueError, RecursionError) as exc:
        print(f"ERROR: could not parse JSON: {exc}", file=sys.stderr)
        return 1

    payload = unwrap_envelope(raw_payload)
    ddragon = load_ddragon_keys()
    override = load_override()
    alignment = build_alignment(payload, ddragon, override)

    summary = {
        "total_keys": len(alignment["aligned"]) + len(alignment["unmatched"]),
        "aligned_count": len(alignment["aligned"]),
        "unmatched_count": len(alignment["unmatched"]),
        "unmatched_sample": alignment["unmatched"][:10],
        "override_loaded": bool(override),
        "ddragon_champ_count": len(ddragon["by_id"]),
    }
    print(json.dumps({"summary": summary, "note": alignment.get("note", "")}, ensure_ascii=True, indent=2, sort_keys=True))

    if args.out:
        out_path = Path(args.out)
        if not alignment["aligned"]:
            # An empty map would replace the map the live consumer loads
            # (a missing or unreadable DDragon cache aligns nothing).
            sys.stderr.write("ERROR: nothing aligned - refusing to replace "
                             f"{out_path}\n")
            return 1
        # RM-258: atomic_write_text creates the parent directory, uses a
        # per-writer scratch name, fsyncs, retries a WinError 5 refusal and
        # never leaves the scratch behind; it writes UTF-8 bytes verbatim, so
        # the map keeps LF on Windows (Path.write_text turned it into CRLF).
        # The import is lazy and puts the repo root on sys.path first, so the
        # bare `python tools/compare_101qq_vs_ddragon.py` CLI resolves it.
        if str(_REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(_REPO_ROOT))
        from core import polled_json
        polled_json.atomic_write_text(
            out_path,
            json.dumps(alignment["aligned"], ensure_ascii=True, indent=2, sort_keys=True),
        )
        print(f"Wrote id_map: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
