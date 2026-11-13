"""Build the wave-clear registry block for ``waveclear.py`` (item 300).

Reads the 10-channel roster-fan-out result (the workflow JSON), validates every
classified entry against ``_WAVECLEAR_KIND_WEIGHT`` / ``_WAVECLEAR_RANGE_MULT``
(kind known; range_band known; source in P/Q/W/E/R/BASE; magnitude in (0, 1]),
then:

  * rewrites the ``# <ENTRIES>`` marker in ``agents/daemon_slayer/waveclear.py``
    with the generated ``add(...)`` calls (grouped by champion, P/Q/W/E/R/BASE
    order), LF line endings;
  * writes the provenance sidecar
    ``agents/daemon_slayer/waveclear_registry_notes.json`` (champion, source,
    kind, range_band, magnitude, conditional, source_quote).

One-shot (S144-D-244): the splice consumed the marker and the shipped module no
longer carries it, so a re-run stops with "marker ... not found (already
injected?)" before writing anything. A re-run needs the marker re-seeded in
place of the generated block, and then rebuilds that block from the fan-out
alone, dropping every later hand edit to the registry. Any validation problem
fails closed: the builder prints the problems and exits 2 before any write
(S144-D-245).

The fan-out JSON is untrusted (an LLM produced it) and its fields are
formatted into Python source, so every field is checked at the boundary
(S144-T-1361..1367, the S144-T-1352..1358 sibling): champion matches
``[A-Za-z][A-Za-z0-9]*``; source, kind and range_band are strings in their
sets; magnitude is a finite non-bool number whose ROUNDED value is in (0, 1];
conditional is a real bool (absent / null = False); source_quote is a string
(absent / null = ""); a non-dict row, or a second row for one (champion,
source) that disagrees with the first, is a problem row. Zero clean entries,
or the marker present more than once, refuses. Both files are written through
``core.polled_json.atomic_write_bytes`` (module first, then sidecar), so a
crash never leaves a truncated module. Usage:
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/ds_waveclear_build.py <workflow_output.json>
"""

from __future__ import annotations

import json
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODULE = ROOT / "agents" / "daemon_slayer" / "waveclear.py"
NOTES = ROOT / "agents" / "daemon_slayer" / "waveclear_registry_notes.json"
SOURCES = ("P", "Q", "W", "E", "R", "BASE")
# Every shipped registry name is a DDragon champion id of this shape; anything
# else (a quote, a backslash, a newline) would be formatted raw into Python.
_CHAMPION_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*")

sys.path.insert(0, str(ROOT))
from agents.daemon_slayer.waveclear import (  # noqa: E402
    _WAVECLEAR_KIND_WEIGHT,
    _WAVECLEAR_RANGE_MULT,
)
from core.polled_json import atomic_write_bytes  # noqa: E402


def _load_entries(path: str) -> list:
    try:
        raw = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise SystemExit(
            f"cannot read workflow JSON {path}: {type(exc).__name__}: {exc}"
        ) from None
    result = raw.get("result", raw) if isinstance(raw, dict) else raw
    entries = result.get("entries") if isinstance(result, dict) else result
    if not isinstance(entries, list):
        raise SystemExit("no entries array found in result")
    return entries


def _magnitude(v: object) -> float | None:
    """The rounded magnitude, or None when it is not a finite in-range number."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:
        # A JSON integer past the float range (valid JSON, e.g. 1e400 written
        # out as digits) is out of range, not a crash.
        return None
    if not math.isfinite(f):
        return None
    m = round(f, 4)
    return m if 0.0 < m <= 1.0 else None


def _fmt(x: float) -> str:
    return repr(round(float(x), 4))


def _emit(r: dict) -> str:
    """One ``add(...)`` call line from a clean entry dict."""
    parts = [
        f'    add("{r["champion"]}", "{r["source"]}", "{r["kind"]}", '
        f'band="{r["range_band"]}", magnitude={_fmt(r["magnitude"])}'
    ]
    if r["conditional"]:
        parts.append(", cond=True")
    parts.append(")")
    return "".join(parts)


def _check(e: object) -> tuple[dict | None, str]:
    """(clean row, "") or (None, problem line) for one fan-out entry."""
    if not isinstance(e, dict):
        return None, f"bad entry {type(e).__name__} {e!r:.60}"
    champ = e.get("champion", "")
    if not isinstance(champ, str) or not _CHAMPION_RE.fullmatch(champ):
        return None, f"bad champion {champ!r:.60}"
    source = e.get("source", "")
    if not isinstance(source, str) or source not in SOURCES:
        return None, f"bad source {champ} {source!r:.60}"
    kind = e.get("kind", "")
    if not isinstance(kind, str) or kind not in _WAVECLEAR_KIND_WEIGHT:
        return None, f"unknown kind {champ} {source} {kind!r:.60}"
    band = e.get("range_band", "")
    if not isinstance(band, str) or band not in _WAVECLEAR_RANGE_MULT:
        return None, f"bad range_band {champ} {source} {band!r:.60}"
    raw_mag = e.get("magnitude")
    magnitude = _magnitude(raw_mag)
    if magnitude is None:
        return None, f"bad magnitude {champ} {source} {raw_mag!r:.60}"
    cond = e.get("conditional")
    if cond is None:
        cond = False
    if not isinstance(cond, bool):
        return None, f"bad conditional {champ} {source} {cond!r:.60}"
    quote = e.get("source_quote")
    if quote is None:
        quote = ""
    if not isinstance(quote, str):
        return None, f"bad source_quote {champ} {source} {type(quote).__name__}"
    return {
        "champion": champ, "source": source, "kind": kind,
        "range_band": band, "magnitude": magnitude,
        "conditional": cond,
        "source_quote": quote.strip(),
    }, ""


def _validate(entries: list) -> tuple[list[dict], list[str]]:
    """Clean rows (the first of each (champion, source)) and the problem lines."""
    problems: list[str] = []
    clean: list[dict] = []
    first: dict[tuple[str, str], dict] = {}
    for e in entries:
        row, problem = _check(e)
        if row is None:
            problems.append(problem)
            continue
        key = (row["champion"], row["source"])
        prior = first.get(key)
        if prior is not None:
            if _emit(prior) != _emit(row):
                problems.append(
                    f"conflicting duplicate {key[0]} {key[1]}: "
                    f"{_emit(prior).strip()} vs {_emit(row).strip()}"
                )
            continue
        first[key] = row
        clean.append(row)
    return clean, problems


def _write_both(module_text: str, notes_text: str) -> None:
    """Write the module, then the sidecar, each via ``atomic_write_bytes``.

    Each target is either its old bytes or its new bytes, never truncated
    (RM-258 / RM-261: the shared helper owns the scratch name and the retried
    rename). The texts are already LF; UTF-8 bytes keep them LF on Windows.
    """
    atomic_write_bytes(pathlib.Path(MODULE), module_text.encode("utf-8"))
    atomic_write_bytes(pathlib.Path(NOTES), notes_text.encode("utf-8"))


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: ds_waveclear_build.py <workflow_output.json>")
    entries = _load_entries(sys.argv[1])
    clean, problems = _validate(entries)

    # ---- generate the add() block grouped by champion ----
    by_champ: dict[str, list[dict]] = {}
    for c in clean:
        by_champ.setdefault(c["champion"], []).append(c)
    lines: list[str] = []
    for champ in sorted(by_champ):
        rows = sorted(by_champ[champ], key=lambda r: SOURCES.index(r["source"]))
        lines.append(f"    # {champ}")
        for r in rows:
            lines.append(_emit(r))
    block = "\n".join(lines)

    # ---- fail closed: a problem row writes nothing (S144-D-245) ----
    if problems:
        print(f"PROBLEMS={len(problems)}")
        for p in problems[:25]:
            print("  ", p)
        raise SystemExit(2)
    if not clean:
        raise SystemExit("no clean entries in the workflow JSON; nothing to splice")

    # ---- splice into the module at the marker, LF endings ----
    src = pathlib.Path(MODULE).read_text(encoding="utf-8").replace(
        "\r\n", "\n"
    ).replace("\r", "\n")
    marker = "    # <ENTRIES>"
    hits = src.count(marker)
    if hits == 0:
        raise SystemExit("marker '# <ENTRIES>' not found (already injected?)")
    if hits > 1:
        raise SystemExit(
            f"marker '# <ENTRIES>' found {hits} times; expected exactly one"
        )
    src = src.replace(marker, block)

    # ---- provenance sidecar; written after the module, so a failed sidecar
    # write leaves the new module beside the old sidecar and raises ----
    notes_text = json.dumps(
        {"item": 300, "engine": "1.112.0", "count": len(clean),
         "entries": clean},
        indent=1, ensure_ascii=True,
    ) + "\n"
    _write_both(src, notes_text)

    by_kind: dict[str, int] = {}
    by_band: dict[str, int] = {}
    for c in clean:
        by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
        by_band[c["range_band"]] = by_band.get(c["range_band"], 0) + 1
    print(f"entries_clean={len(clean)} champs={len(by_champ)} "
          f"conditional={sum(1 for c in clean if c['conditional'])}")
    print("kinds=" + " ".join(f"{k}:{v}" for k, v in sorted(by_kind.items())))
    print("bands=" + " ".join(f"{k}:{v}" for k, v in sorted(by_band.items())))
    print("PROBLEMS=0")


if __name__ == "__main__":
    main()
