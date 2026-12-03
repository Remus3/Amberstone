"""Diff two Daemon Slayer patch snapshots.

The snapshots under `data/daemon_slayer/<patch>/` are full extractions, not
deltas, so "what actually changed this patch" is invisible without a comparison.
This tool answers that at a level a human can act on: item gold and stats,
champion base stats, per-ability cooldown / cost / ratio moves, and build-order
churn.

THE NESTED-REGISTRY TRAP: `champion_abilities.json` has 171 champion entries but
**927 forms** across 58 multiform keys (Aphelios Q alone has 6). Each PQWER value
is a LIST of forms keyed by `form_index`. Any count taken with `len(data)` is
wrong. This module always walks champ -> key -> form_index -> damage_blocks.

READ THE ABILITY RESULT CAREFULLY. Measured 2026-07-20: the `data` payload of
`champion_abilities.json` is BYTE-IDENTICAL across 16.10.1 .. 16.14.1 - only
`version` and `fetched_at` move. That is not a bug in this tool (an injected
change is detected; see `tests/test_ds_patch_diff.py`), it is upstream: the
Meraki `latest` endpoint has been pinned at content patch 25.15 for the whole
span. So "abilities changed: 0" means "the SNAPSHOT did not move", NOT "Riot
shipped no ability changes". `ability_staleness.json` (RM-81) is the file that
answers the second question - it diffs stored Meraki values against the live
wiki and already lists stale champions.

Read-only. Writes nothing back into `data/daemon_slayer/`; the optional JSON
report goes wherever `--json` points.

Snapshot files are read as untrusted input (S144-T-1391..1397):
  * A section file that is unreadable, not UTF-8, not JSON, over-nested or not
    a JSON object is THAT section's (or build mode's) "error" entry, exactly
    like a missing file - it never aborts the other sections. A non-dict
    registry entry, stats block, build table or damage block reads as absent,
    and a non-str name falls back to the id.
  * Two damage blocks in one form may share an `attribute` (25 forms in the
    16.22.1 snapshot, e.g. Akali E "Magic Damage" twice). The first keeps the
    bare label and the n-th is labelled "<attribute>#<n>", so neither shadows
    the other.
  * `--min-pct` must be a finite number >= 0. It applies to numbers and to
    equal-length all-numeric lists (per-rank cooldowns and ratios), judged by
    the largest per-rank move. Anything else - text, tags, a list whose length
    changed, a NaN or infinite value - has no percent and is always kept.
  * A NaN (which `json.loads` accepts) equals NaN, so an unchanged NaN value
    is not reported as a change.

Usage:
    python tools/ds_patch_diff.py 16.12.1 16.14.1
    python tools/ds_patch_diff.py 16.13.1 16.14.1 --sections items,builds
    python tools/ds_patch_diff.py 16.12.1 16.14.1 --min-pct 5 --json out.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import polled_json  # noqa: E402

SNAPSHOT_ROOT = ROOT / "data" / "daemon_slayer"

SECTIONS = ("items", "champions", "abilities", "builds")

# Item fields worth surfacing. Anything under stats.* is picked up dynamically.
_ITEM_SCALARS = ("name", "gold.base", "gold.total", "gold.sell")
_ITEM_LISTS = ("into", "tags")

_CHAMP_SCALARS = ("name", "partype")
_CHAMP_LISTS = ("tags",)

# Per-form ability fields compared verbatim.
_ABILITY_FIELDS = ("name", "cooldown", "cost", "damage_type", "targeting")

_BUILD_MODES = ("sr", "aram", "arena")


def _dig(obj: dict, dotted: str) -> Any:
    cur: Any = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _is_finite_number(value: Any) -> bool:
    """Say whether value is a finite int / float (bool is not a number here)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return not (isinstance(value, float) and not math.isfinite(value))


def _scalar_pct(old: Any, new: Any) -> Optional[float]:
    if not (_is_finite_number(old) and _is_finite_number(new)):
        return None
    if old == 0:
        return None if new == 0 else math.inf
    try:
        return abs((new - old) / old) * 100.0
    except OverflowError:  # int / int too large for a float
        return math.inf


def _pct_change(old: Any, new: Any) -> Optional[float]:
    """Percent move between two numerics, or None if not comparable.

    Two equal-length, non-empty, all-numeric lists (per-rank values) compare
    by their largest per-rank move. A rank that went from 0 to non-zero is an
    infinite move; a rank equal on both sides is no move.
    """
    if isinstance(old, list) and isinstance(new, list):
        if not old or len(old) != len(new):
            return None
        moves = []
        for o, n in zip(old, new, strict=True):
            if not (_is_finite_number(o) and _is_finite_number(n)):
                return None
            pct = _scalar_pct(o, n)
            moves.append(0.0 if pct is None else pct)
        return max(moves)
    return _scalar_pct(old, new)


def _same(old: Any, new: Any) -> bool:
    """Say whether two JSON values are equal, counting NaN as equal to NaN.

    ``json.loads`` accepts ``NaN`` and ``nan != nan``, so a plain ``!=``
    reported an unchanged NaN as a change on every run. Anything ``==``
    calls equal is equal, exactly as before; only an unequal pair is walked
    for NaN, with an explicit stack, so a deeply nested value (json.loads
    accepts thousands of levels) cannot exhaust the Python call stack.
    """
    try:
        if old == new:
            return True
    except RecursionError:  # nesting past the C compare's own limit
        pass
    stack = [(old, new)]
    while stack:
        o, n = stack.pop()
        if isinstance(o, float) and isinstance(n, float):
            if not (o == n or (math.isnan(o) and math.isnan(n))):
                return False
        elif isinstance(o, list) and isinstance(n, list):
            if len(o) != len(n):
                return False
            stack.extend(zip(o, n, strict=True))
        elif isinstance(o, dict) and isinstance(n, dict):
            if o.keys() != n.keys():
                return False
            stack.extend((o[k], n[k]) for k in o)
        elif o != n:
            return False
    return True


def _keep(old: Any, new: Any, min_pct: float) -> bool:
    """Say whether this change survives the --min-pct filter.

    Non-numeric changes are ALWAYS kept - a rename or a tag flip has no percent.
    """
    if min_pct <= 0:
        return True
    pct = _pct_change(old, new)
    if pct is None:
        return True
    return pct >= min_pct


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _name(entry: Any, fallback: str) -> str:
    name = _as_dict(entry).get("name")
    return name if isinstance(name, str) else fallback


def _compare_fields(
    old: dict,
    new: dict,
    scalars: tuple,
    lists: tuple,
    stats_key: Optional[str],
    min_pct: float,
) -> dict:
    fields: dict[str, list] = {}
    for path in scalars + lists:
        o, n = _dig(old, path), _dig(new, path)
        if not _same(o, n) and _keep(o, n, min_pct):
            fields[path] = [o, n]
    if stats_key:
        o_stats = _as_dict(old.get(stats_key))
        n_stats = _as_dict(new.get(stats_key))
        for stat in sorted(set(o_stats) | set(n_stats)):
            o, n = o_stats.get(stat), n_stats.get(stat)
            if not _same(o, n) and _keep(o, n, min_pct):
                fields[f"{stats_key}.{stat}"] = [o, n]
    return fields


def _registry(blob: Any) -> dict:
    return _as_dict(_as_dict(blob).get("data"))


def _diff_registry(
    old_blob: dict,
    new_blob: dict,
    scalars: tuple,
    lists: tuple,
    min_pct: float,
) -> dict:
    old, new = _registry(old_blob), _registry(new_blob)
    added = [
        {"id": k, "name": _name(new[k], k)}
        for k in sorted(set(new) - set(old))
    ]
    removed = [
        {"id": k, "name": _name(old[k], k)}
        for k in sorted(set(old) - set(new))
    ]
    changed = []
    for k in sorted(set(old) & set(new)):
        o, n = _as_dict(old[k]), _as_dict(new[k])
        fields = _compare_fields(o, n, scalars, lists, "stats", min_pct)
        if fields:
            changed.append({"id": k, "name": _name(n, k), "fields": fields})
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "counts": [len(old), len(new)],
    }


def diff_items(old_blob: dict, new_blob: dict, min_pct: float = 0.0) -> dict:
    return _diff_registry(old_blob, new_blob, _ITEM_SCALARS, _ITEM_LISTS, min_pct)


def diff_champions(old_blob: dict, new_blob: dict, min_pct: float = 0.0) -> dict:
    return _diff_registry(old_blob, new_blob, _CHAMP_SCALARS, _CHAMP_LISTS, min_pct)


def _forms(entry: Any) -> list:
    """Normalise a PQWER value to a list of form dicts."""
    if isinstance(entry, list):
        return [f for f in entry if isinstance(f, dict)]
    if isinstance(entry, dict):
        return [entry]
    return []


def _blocks_by_attribute(form: dict) -> dict:
    """Map a label to each damage block of one form.

    The n-th block sharing an attribute is labelled "<attribute>#<n>", so a
    duplicate never shadows an earlier one. A label already taken (a real
    attribute literally named "<attribute>#<n>") bumps n until it is free.
    """
    out: dict[str, dict] = {}
    seen: dict[str, int] = {}
    blocks = form.get("damage_blocks")
    for block in blocks if isinstance(blocks, list) else []:
        attr = block.get("attribute") if isinstance(block, dict) else None
        if not isinstance(attr, str) or not attr:
            continue
        n = seen.get(attr, 0) + 1
        label = attr if n == 1 else f"{attr}#{n}"
        while label in out:
            n += 1
            label = f"{attr}#{n}"
        seen[attr] = n
        out[label] = block
    return out


def _count_forms(blob: dict) -> int:
    total = 0
    for entry in _registry(blob).values():
        if not isinstance(entry, dict):
            continue
        for value in entry.values():
            total += len(_forms(value))
    return total


def diff_abilities(old_blob: dict, new_blob: dict, min_pct: float = 0.0) -> dict:
    """Walk champ -> key -> form_index -> damage_blocks. Never len(data)."""
    old, new = _registry(old_blob), _registry(new_blob)
    changed: list[dict] = []

    for champ in sorted(set(old) & set(new)):
        o_entry = old[champ] if isinstance(old[champ], dict) else {}
        n_entry = new[champ] if isinstance(new[champ], dict) else {}
        for key in sorted(set(o_entry) | set(n_entry)):
            o_forms = _forms(o_entry.get(key))
            n_forms = _forms(n_entry.get(key))
            for idx in range(max(len(o_forms), len(n_forms))):
                o_form = o_forms[idx] if idx < len(o_forms) else None
                n_form = n_forms[idx] if idx < len(n_forms) else None
                base = {"champion": champ, "key": key, "form_index": idx}
                if o_form is None:
                    changed.append({**base, "change": "form_added"})
                    continue
                if n_form is None:
                    changed.append({**base, "change": "form_removed"})
                    continue
                fields: dict[str, list] = {}
                for field in _ABILITY_FIELDS:
                    o, n = o_form.get(field), n_form.get(field)
                    if not _same(o, n) and _keep(o, n, min_pct):
                        fields[field] = [o, n]
                o_blocks = _blocks_by_attribute(o_form)
                n_blocks = _blocks_by_attribute(n_form)
                for attr in sorted(set(o_blocks) | set(n_blocks)):
                    ob, nb = o_blocks.get(attr), n_blocks.get(attr)
                    if ob is None:
                        fields[f"{attr}"] = [None, "added"]
                        continue
                    if nb is None:
                        fields[f"{attr}"] = ["removed", None]
                        continue
                    for ratio in sorted(set(ob) | set(nb)):
                        if ratio in ("attribute", "attribute_kind"):
                            continue
                        o, n = ob.get(ratio), nb.get(ratio)
                        if not _same(o, n) and _keep(o, n, min_pct):
                            fields[f"{attr}.{ratio}"] = [o, n]
                if fields:
                    changed.append({**base, "fields": fields})

    return {
        "added": sorted(set(new) - set(old)),
        "removed": sorted(set(old) - set(new)),
        "changed": changed,
        "champion_count": [len(old), len(new)],
        "form_count": [_count_forms(old_blob), _count_forms(new_blob)],
    }


def diff_builds(old_blob: dict, new_blob: dict, min_pct: float = 0.0) -> dict:
    """Report build-order churn per champion / archetype.

    ``min_pct`` is accepted for a uniform signature and ignored: an item order
    has no percent.
    """
    old = _as_dict(_as_dict(old_blob).get("build_orders"))
    new = _as_dict(_as_dict(new_blob).get("build_orders"))
    changed = []
    for champ in sorted(set(old) & set(new)):
        o_arch = _as_dict(old[champ])
        n_arch = _as_dict(new[champ])
        for arch in sorted(set(o_arch) | set(n_arch)):
            o, n = o_arch.get(arch), n_arch.get(arch)
            if not _same(o, n):
                changed.append(
                    {"champion": champ, "archetype": arch, "items": [o, n]}
                )
    return {
        "added": sorted(set(new) - set(old)),
        "removed": sorted(set(old) - set(new)),
        "changed": changed,
    }


_SECTION_SPEC = {
    "items": ("items.json", diff_items),
    "champions": ("champions.json", diff_champions),
    "abilities": ("champion_abilities.json", diff_abilities),
}


class _UnreadableError(Exception):
    """A snapshot file exists but cannot be used as a JSON object."""


def _load(path: Path) -> dict:
    """Parse one snapshot file to a JSON object.

    Raises ``_UnreadableError`` (short reason, no file content) for an unreadable,
    non-UTF-8, non-JSON, over-nested or non-object file, so the caller records
    it as that section's error instead of aborting the report.
    """
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        # ValueError covers JSONDecodeError and UnicodeDecodeError.
        raise _UnreadableError(f"unreadable {path.name}: {type(exc).__name__}") from exc
    if not isinstance(blob, dict):
        raise _UnreadableError(
            f"unreadable {path.name}: top level is {type(blob).__name__}, "
            "not an object")
    return blob


def _shown(value: Any) -> str:
    """Render a rejected argument for an error message, bounded in size."""
    if isinstance(value, int) and not isinstance(value, bool) \
            and value.bit_length() > 64:
        return f"an int of {value.bit_length()} bits"  # str() may refuse it
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


def _check_min_pct(min_pct: Any) -> Any:
    """Validate ``min_pct`` and return it unchanged.

    It must be a finite number >= 0 that fits a float; anything else raises
    ValueError naming min_pct. An int stays an int in the report.
    """
    if not _is_finite_number(min_pct) or min_pct < 0:
        raise ValueError(
            f"min_pct must be a finite number >= 0, got {_shown(min_pct)}")
    try:
        float(min_pct)
    except OverflowError:  # an int past the float range
        raise ValueError(
            f"min_pct must be a finite number >= 0, got {_shown(min_pct)}"
        ) from None
    return min_pct


def _diff_files(o_path: Path, n_path: Path, fn, min_pct: float) -> dict:
    if not (o_path.exists() and n_path.exists()):
        return {"error": f"missing {o_path.name} in one or both snapshots"}
    try:
        old_blob, new_blob = _load(o_path), _load(n_path)
    except _UnreadableError as exc:
        return {"error": str(exc)}
    return fn(old_blob, new_blob, min_pct)


def _resolve(patch: str | Path) -> Path:
    p = Path(patch)
    return p if p.exists() and p.is_dir() else SNAPSHOT_ROOT / str(patch)


def diff_snapshots(
    old_patch: str | Path,
    new_patch: str | Path,
    sections: Optional[list] = None,
    min_pct: float = 0.0,
) -> dict:
    min_pct = _check_min_pct(min_pct)
    sections = list(sections) if sections else list(SECTIONS)
    unknown = [s for s in sections if s not in SECTIONS]
    if unknown:
        raise ValueError(f"unknown section(s): {unknown}; valid: {list(SECTIONS)}")

    old_dir, new_dir = _resolve(old_patch), _resolve(new_patch)
    for d in (old_dir, new_dir):
        if not d.is_dir():
            raise FileNotFoundError(f"snapshot dir not found: {d}")

    report: dict[str, Any] = {
        "old_patch": old_dir.name,
        "new_patch": new_dir.name,
        "min_pct": min_pct,
        "sections": {},
    }
    for section in sections:
        if section == "builds":
            modes: dict[str, Any] = {}
            for mode in _BUILD_MODES:
                name = f"build_orders_{mode}.json"
                modes[mode] = _diff_files(
                    old_dir / name, new_dir / name, diff_builds, min_pct)
            report["sections"]["builds"] = modes
            continue

        filename, fn = _SECTION_SPEC[section]
        report["sections"][section] = _diff_files(
            old_dir / filename, new_dir / filename, fn, min_pct)
    return report


def _fmt(value: Any) -> str:
    if isinstance(value, list) and len(value) > 6:
        return f"[{len(value)} entries]"
    return json.dumps(value) if isinstance(value, (list, dict)) else str(value)


def render_text(report: dict) -> str:
    out: list[str] = [
        f"Daemon Slayer patch diff: {report['old_patch']} -> {report['new_patch']}"
    ]
    if report.get("min_pct"):
        out.append(f"(numeric changes below {report['min_pct']}% suppressed)")
    out.append("")

    for section, body in report["sections"].items():
        if section == "builds":
            out.append("== builds")
            for mode, res in body.items():
                if res.get("error"):
                    out.append(f"  {mode}: {res['error']}")
                    continue
                changed = res["changed"]
                out.append(f"  {mode}: {len(changed)} build order change(s)")
                for c in changed[:20]:
                    out.append(
                        f"    {c['champion']} / {c['archetype']}: "
                        f"{_fmt(c['items'][0])} -> {_fmt(c['items'][1])}"
                    )
                if len(changed) > 20:
                    out.append(f"    ... and {len(changed) - 20} more")
            out.append("")
            continue

        out.append(f"== {section}")
        if body.get("error"):
            out.append(f"  {body['error']}")
            out.append("")
            continue
        if "form_count" in body:
            out.append(
                f"  champions {body['champion_count'][0]} -> "
                f"{body['champion_count'][1]}, "
                f"forms {body['form_count'][0]} -> {body['form_count'][1]}"
            )
        elif "counts" in body:
            out.append(f"  entries {body['counts'][0]} -> {body['counts'][1]}")

        for label in ("added", "removed"):
            entries = body.get(label) or []
            if entries:
                names = [
                    e["name"] if isinstance(e, dict) else str(e) for e in entries
                ]
                out.append(f"  {label}: {len(names)} - {', '.join(names[:12])}")

        changed = body.get("changed") or []
        out.append(f"  changed: {len(changed)}")
        for c in changed[:40]:
            if "fields" not in c:
                out.append(
                    f"    {c.get('champion')} {c.get('key')}"
                    f"[{c.get('form_index')}]: {c.get('change')}"
                )
                continue
            if "champion" in c:
                head = f"{c['champion']} {c['key']}[{c['form_index']}]"
            else:
                head = f"{c['name']} ({c['id']})"
            for field, (o, n) in c["fields"].items():
                out.append(f"    {head}: {field}  {_fmt(o)} -> {_fmt(n)}")
        if len(changed) > 40:
            out.append(f"    ... and {len(changed) - 40} more")
        out.append("")
    return "\n".join(out)


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Diff two Daemon Slayer patch snapshots."
    )
    ap.add_argument("old", help="old patch (e.g. 16.12.1) or a snapshot dir path")
    ap.add_argument("new", help="new patch (e.g. 16.14.1) or a snapshot dir path")
    ap.add_argument(
        "--sections",
        default=",".join(SECTIONS),
        help=f"comma-separated subset of {list(SECTIONS)}",
    )
    ap.add_argument(
        "--min-pct",
        type=float,
        default=0.0,
        help="suppress numeric changes smaller than this percent",
    )
    ap.add_argument("--json", dest="json_out", help="also write the report as JSON")
    ap.add_argument("--quiet", action="store_true", help="suppress the text summary")
    args = ap.parse_args(argv)

    sections = [s.strip() for s in args.sections.split(",") if s.strip()]
    try:
        report = diff_snapshots(args.old, args.new, sections, args.min_pct)
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if not args.quiet:
        print(render_text(report))
    if args.json_out:
        out = Path(args.json_out)
        # RM-258: per-writer scratch, fsync, bounded rename retry, scratch
        # removed on failure, parent created on demand. Same bytes as before.
        polled_json.atomic_write_bytes(
            out, json.dumps(report, indent=1).encode("utf-8"))
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
