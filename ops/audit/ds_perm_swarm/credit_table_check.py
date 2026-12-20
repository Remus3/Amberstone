"""Shared ``--check`` comparison for the four DS WIN-credit table builders.

S144-D-236. Each builder stamps ``_meta.ds_patch`` from
``data/daemon_slayer/current.txt`` when it builds, so a plain text compare
reported DRIFT from the first patch after a table was built, although nothing
in the table had changed (measured 2026-11-09: all three survivability tables,
built at 16.12.1, ``champions`` byte-equal to a fresh 16.22.1 build). The stamp
is provenance (the snapshot the table was built against); no loader reads it.
So ``--check`` keeps the COMMITTED stamp when the committed one is a string and
compares everything else byte for byte: content and format drift still fail.
Write mode is unchanged and stamps the patch it built at.

S144-D-241 adds the same rule for the two seam-override builders
(build_marksman_offclass_exempt.py, build_aram_archetype_override.py), whose
stamp is a top-level ``patch`` and whose render is ``render_ascii``.

S144-T-1492..1500 add the ONE row-selection rule the three survivability
builders (RF1 / RF2 / RF3) share - ``select_survivability_credit`` - plus the
report and catalog readers they share. The three bodies were byte-identical
copies, so each defect below lived in all three:

* a NaN / inf lift or win rate passed the lift filter and was written as a
  bare ``NaN`` / ``Infinity`` token, which is not JSON (S144-T-1492);
* one malformed entry raised out of the build, so no table was built at all
  (S144-T-1493);
* a champion on two rows kept the last row only, and a repeated item was
  tabled twice (S144-T-1494, S144-T-1495);
* a case or whitespace variant of a Cluster A champion bypassed the
  operator-gated exclusion (S144-T-1496);
* the axis gate read the report's label, not the catalog name of the id, so
  an off-axis item under an on-axis label was tabled (S144-T-1497);
* an integral float id was dropped, and a bool or fractional sample size
  was truncated by ``int()`` (S144-T-1498);
* a missing or malformed report / catalog raised a raw traceback, and a
  report without ``worst`` built an empty table (S144-T-1500).

S144-T-2800..2801 add ``read_ds_patch``, the ONE reader of the
``current.txt`` pointer for those builders: the pointer was joined into the
catalog path unvalidated, so an empty pointer read ``<ds>/items.json`` and
``../x`` read a catalog outside the data dir (S144-T-2800), and each build
read it twice, so the stamp could name a patch the table was not built from
(S144-T-2801).
"""
from __future__ import annotations

import copy
import json
import math
import re
from collections.abc import Iterable
from pathlib import Path


def render(table: dict) -> str:
    """The exact text a builder writes for ``table``."""
    return json.dumps(table, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def committed_matches(out: Path, built: dict) -> bool:
    """True when ``out`` equals a fresh build, the provenance stamp aside."""
    try:
        cur = out.read_text(encoding="utf-8")
    except OSError:
        return False
    try:
        stamp = (json.loads(cur).get("_meta") or {}).get("ds_patch")
    except (ValueError, AttributeError):
        return False
    expected = copy.deepcopy(built)
    if isinstance(stamp, str) and isinstance(expected.get("_meta"), dict):
        expected["_meta"]["ds_patch"] = stamp
    return cur == render(expected)


def render_ascii(table: dict) -> str:
    """The exact text the two seam-override builders write for ``table``.

    S144-D-241. build_marksman_offclass_exempt.py and
    build_aram_archetype_override.py keep insertion order and escape non-ASCII,
    unlike the four WIN-credit builders above.
    """
    return json.dumps(table, indent=2, ensure_ascii=True, sort_keys=False) + "\n"


def committed_matches_patch(out: Path, built: dict) -> bool:
    """``committed_matches`` for the tables stamped with a top-level ``patch``.

    Keeps the committed ``patch`` when it is a string (no loader reads it) and
    compares the rest byte for byte against ``render_ascii``.
    """
    try:
        cur = out.read_text(encoding="utf-8")
    except OSError:
        return False
    try:
        stamp = json.loads(cur).get("patch")
    except (ValueError, AttributeError):
        return False
    expected = dict(built)
    if isinstance(stamp, str) and "patch" in expected:
        expected["patch"] = stamp
    return cur == render_ascii(expected)


# ------------------------------------------------- survivability selection rule


# A patch names exactly ONE directory under the data dir - the rule the DS
# loaders apply to the same pointer (agents/daemon_slayer/_champion_ally_reach.py
# ``_PATCH_RE``, S144-T-1594). Every vendored dir (``16.24.1``) fits; empty, a
# separator, a drive colon, whitespace, a NUL, a BOM or a leading dot (so
# ``.`` / ``..``) does not.
_PATCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


_BAD_POINTER = "current.txt: pointer is not one plain patch name"


def _plain_patch_name(text: str) -> str:
    # S144-T-2800: only one plain path component passes, so the pointer can
    # never resolve a catalog outside the data dir or collapse to the data
    # dir itself; anything else is ValueError (a builder exits 3 on it).
    if _PATCH_RE.fullmatch(text) is None:
        raise ValueError(_BAD_POINTER)
    return text


def read_ds_patch(ds_dir: Path) -> str:
    """Return the patch named by ``<ds_dir>/current.txt``; ValueError unless one plain name."""
    # OSError (absent pointer) propagates to the same exit 3.
    return _plain_patch_name((Path(ds_dir) / "current.txt").read_text(encoding="utf-8").strip())


def read_report_rows(path: Path) -> list:
    """The ``worst`` rows of a DSP10 consolidated report.

    S144-T-1500: raises ValueError (a builder exits 3 on it) when the report
    is not a JSON object or carries no ``worst`` LIST. A missing key used to
    read as zero rows, so write mode would publish an empty table over the
    committed one. ``OSError`` (absent file) propagates to the same exit.
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{Path(path).name}: report is not a JSON object")
    rows = raw.get("worst")
    if not isinstance(rows, list):
        raise ValueError(f"{Path(path).name}: report has no 'worst' list")
    return rows


def read_items_index(path: Path) -> dict:
    """The id -> record map of a DDragon ``items.json`` (``data`` or bare)."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    data = raw.get("data", raw) if isinstance(raw, dict) else None
    if not isinstance(data, dict):
        raise ValueError(f"{Path(path).name}: item catalog is not an id map")
    return data


def _finite(value) -> float | None:
    """A finite float from a real number or a numeric string, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
    elif not isinstance(value, (int, float)):
        return None
    try:
        out = float(value)
    except (ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _count(value) -> int | None:
    """A non-negative integral sample size, else None (no truncation)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value if value >= 0 else None
    out = _finite(value)
    if out is None or out < 0 or not out.is_integer():
        return None
    return int(out)


def _item_id(value) -> str | None:
    """The catalog key for a report id: 3065, 3065.0 and " 3065 " all read "3065"."""
    if isinstance(value, str):
        text = value.strip()
        if text.isascii() and text.isdigit():
            return str(int(text))
        return text or None
    out = _count(value)
    return str(out) if out else None


def _is_terminal(rec: dict) -> bool:
    return not (rec.get("into") or [])


def _is_boots(rec: dict) -> bool:
    tags = rec.get("tags")
    return isinstance(tags, (list, tuple)) and "Boots" in tags


def _credit_entry(b, items: dict, names: set, min_n: int, min_lift: float) -> dict | None:
    """One buried winner as a table entry, or None when it does not qualify."""
    if not isinstance(b, dict):
        return None
    iid = _item_id(b.get("id"))
    rec = items.get(iid) if iid is not None else None
    if not isinstance(rec, dict):
        return None
    # S144-T-1497: the axis is a property of the ITEM, so the catalog name of
    # the id decides it - never the report's own label for the entry.
    name = rec.get("name")
    if not isinstance(name, str) or name not in names:
        return None
    if not _is_terminal(rec) or _is_boots(rec):
        return None
    n = _count(b.get("n"))
    if n is None or n < min_n:
        return None
    # A missing lift / wr keeps its old reading (0.0); a present but
    # non-numeric or non-finite one makes the entry malformed (S144-T-1492).
    raw_lift, raw_wr = b.get("lift_over_baseline"), b.get("wr")
    lift = 0.0 if raw_lift is None else _finite(raw_lift)
    wr = 0.0 if raw_wr is None else _finite(raw_wr)
    if lift is None or wr is None or lift <= min_lift:
        return None
    return {
        "id": iid,
        "name": name,
        "rewind_n": n,
        "rewind_wr": wr,
        "lift": round(lift, 1),
    }


def select_survivability_credit(
    rows: Iterable,
    items: dict,
    *,
    scorer: str,
    exclude: Iterable[str],
    names: set,
    min_n: int,
    min_lift: float,
    axis: str = "survivability",
) -> dict:
    """champion -> {"axis", "items"} for one scorer lane of a DSP10 report.

    The rule the RF1 / RF2 / RF3 builders share. A row or entry of the wrong
    shape is skipped, never raised (S144-T-1493); a champion on several rows
    is merged and an item repeated anywhere keeps its largest sample
    (S144-T-1494, S144-T-1495); the champion key is trimmed and the Cluster A
    exclusion is case-blind (S144-T-1496). Items sort by sample size, highest
    first, ties in report order.
    """
    lane = scorer.strip().lower()
    excluded = {c.strip().casefold() for c in exclude}
    picked: dict[str, dict[str, dict]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("scorer") or "").strip().lower() != lane:
            continue
        champ = row.get("champion")
        champ = champ.strip() if isinstance(champ, str) else ""
        if not champ or champ.casefold() in excluded:
            continue
        winners = row.get("buried_winners")
        if not isinstance(winners, (list, tuple)):
            continue
        for b in winners:
            entry = _credit_entry(b, items, names, min_n, min_lift)
            if entry is None:
                continue
            seen = picked.setdefault(champ, {})
            prior = seen.get(entry["id"])
            if prior is None or entry["rewind_n"] > prior["rewind_n"]:
                seen[entry["id"]] = entry
    champs: dict[str, dict] = {}
    for champ, by_id in picked.items():
        ordered = sorted(by_id.values(), key=lambda x: x["rewind_n"], reverse=True)
        champs[champ] = {"axis": axis, "items": ordered}
    return champs
