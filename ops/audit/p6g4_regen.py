"""P6 G4 boots-pool refresh - HZ-B1 + HZ-B2 table regeneration.

Regenerates the precompute build-order tables (HZ-B1 = build_orders_<mode>.json,
HZ-B2 = build_order_variants_<mode>.json) for all 3 modes at the live patch and
the current ENGINE_VERSION, using the EXACT canonical champion roster already
committed in the HZ-B1 SR table at the live patch (so the regen reproduces the
committed roster; the generator CLIs otherwise default to the 10-champ seed -
item 388). The flat tables (data/daemon_slayer/<patch>/build_orders_<mode>.json)
are regenerated separately via tools/daemon_slayer_build_orders_generate.py
--mode all, whose CLI auto-loads the full roster.

Requires the live DS engine at 127.0.0.1:8860 (core.daemon_slayer_client).

Safety contract (S144-T-1369..1375). The planner swallows a dead engine per cell
and returns an EMPTY order, so without these checks a run against a down or
dying engine would overwrite good tables with full-size tables of empty orders
and exit 0. The script therefore:

* refuses before generating anything when the engine does not answer
  (EXIT_ENGINE_DOWN);
* generates all six tables first and writes NONE of them unless every one has
  at least one non-empty order (EXIT_EMPTY_TABLE) and none has fewer non-empty
  orders than the table it would replace (EXIT_SHRINK; ``--allow-shrink`` for a
  deliberate shrink). Only a missing table has no baseline: one that is there
  but cannot be counted is refused the same way (EXIT_SHRINK, S144-P-1328);
* validates the roster table (EXIT_NO_ROSTER: missing, not UTF-8, not JSON, not
  an object, a blank name, or fewer than MIN_ROSTER champions);
* reports a write that fails part-way (EXIT_WRITE_FAILED), naming the tables
  already written and the one that failed, instead of a traceback.

``--dry-run`` generates and runs every check, then writes nothing; its exit code
is the one a real run would return.

Usage:
  python ops/audit/p6g4_regen.py [--dry-run] [--allow-shrink]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import core.build_order_precompute as bop  # noqa: E402
import core.build_order_variants as bov  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable

EXIT_OK = 0
# 2 is argparse's usage-error code, so the refusals start at 3.
EXIT_NO_ROSTER = 3
EXIT_EMPTY_TABLE = 4
EXIT_ENGINE_DOWN = 5
EXIT_SHRINK = 6
EXIT_WRITE_FAILED = 7

# A roster below this is a seed-sized table, never the committed full roster.
MIN_ROSTER = 100


class RegenRefused(Exception):
    """A refusal with the exit code main() returns for it."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def roster_table_path(patch: str) -> Path:
    """The committed HZ-B1 SR table at ``patch``: the roster source."""
    return bop.out_dir_for(patch) / "build_orders_sr.json"


def load_roster(path: Path) -> list[str]:
    """Champion names, in table order, from the HZ-B1 table at ``path``.

    Raises RegenRefused(EXIT_NO_ROSTER) for anything that is not a full roster.
    """
    try:
        # utf-8-sig: a table re-saved by a Windows editor keeps its roster.
        text = path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise RegenRefused(
            EXIT_NO_ROSTER,
            f"roster table {path} is missing or unreadable "
            f"({type(exc).__name__})",
        ) from exc
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise RegenRefused(
            EXIT_NO_ROSTER,
            f"roster table {path} is not valid JSON ({type(exc).__name__})",
        ) from exc
    if not isinstance(payload, dict):
        raise RegenRefused(
            EXIT_NO_ROSTER, f"roster table {path} is not a JSON object"
        )
    rows = payload.get("build_orders")
    if not isinstance(rows, dict):
        raise RegenRefused(
            EXIT_NO_ROSTER,
            f"roster table {path}: build_orders is not an object",
        )
    champs = list(rows)
    if any(not name.strip() for name in champs):
        raise RegenRefused(
            EXIT_NO_ROSTER, f"roster table {path} has a blank champion name"
        )
    if len(champs) < MIN_ROSTER:
        raise RegenRefused(
            EXIT_NO_ROSTER,
            f"roster table {path} has only {len(champs)} champions - "
            "refusing to regen against a seed-sized roster",
        )
    return champs


def count_nonempty_orders(payload: object) -> int:
    """Non-empty ``order`` lists in a table payload; junk shapes count zero."""
    rows = payload.get("build_orders") if isinstance(payload, dict) else None
    if not isinstance(rows, dict):
        return 0
    cells = 0
    for classes in rows.values():
        if not isinstance(classes, dict):
            continue
        for cell in classes.values():
            order = cell.get("order") if isinstance(cell, dict) else None
            if isinstance(order, list) and order:
                cells += 1
    return cells


def existing_cells(path: Path, counter: Callable[[object], int],
                   name: str) -> int | None:
    """Return the non-empty orders in the table at ``path``, None if missing.

    Raises:
        RegenRefused: EXIT_SHRINK, calling the table ``name``, when a table is
            there but cannot be counted. Skipping the comparison would let a
            partial sweep replace it.

    """
    try:
        payload = json.loads(path.read_bytes().decode("utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as exc:
        why = type(exc).__name__
    else:
        if isinstance(payload, dict) and isinstance(
                payload.get("build_orders"), dict):
            return counter(payload)
        why = "no build_orders object"
    raise RegenRefused(
        EXIT_SHRINK,
        f"{name}: the table on disk cannot be counted ({why}), so a partial "
        "sweep would go unseen - refusing to write any table; restore it from "
        "git or delete it, then re-run (--allow-shrink skips this check for "
        "every table)",
    )


def _champ_count(payload: dict) -> int:
    rows = payload.get("build_orders")
    return len(rows) if isinstance(rows, dict) else 0


def generate_all(champs: list[str], patch: str) -> list[tuple[str, Path, dict]]:
    """Every (label, out_path, payload) for the run, in write order."""
    b1_dir = bop.out_dir_for(patch)
    b2_dir = bov.out_dir_for(patch)
    planned: list[tuple[str, Path, dict]] = []
    for mk in bop._MODE_KEYS:
        ds_mode = bop.DS_MODE_BY_KEY.get(mk, "SR")
        planned.append((
            "HZ-B1", b1_dir / f"build_orders_{mk}.json",
            bop.generate_table(champs, mode=ds_mode),
        ))
        planned.append((
            "HZ-B2", b2_dir / f"build_order_variants_{mk}.json",
            bov.generate_table(champs, mode=ds_mode),
        ))
    return planned


def check_tables(planned: list[tuple[str, Path, dict]], *,
                 allow_shrink: bool) -> None:
    """Raise RegenRefused if any planned table must not be written."""
    for _label, path, payload in planned:
        cells = count_nonempty_orders(payload)
        if cells == 0:
            raise RegenRefused(
                EXIT_EMPTY_TABLE,
                f"{path.name}: sweep produced 0 non-empty orders across "
                f"{_champ_count(payload)} champions - refusing to write any "
                "table (engine failure mid-sweep?)",
            )
        if allow_shrink:
            continue
        old = existing_cells(path, count_nonempty_orders, path.name)
        if old is not None and cells < old:
            raise RegenRefused(
                EXIT_SHRINK,
                f"{path.name}: sweep produced {cells} non-empty orders, the "
                f"table on disk has {old} - refusing to write any table "
                "(partial sweep?); pass --allow-shrink if the drop is intended",
            )


def _writer_for(label: str):
    return bop.atomic_write if label == "HZ-B1" else bov.atomic_write


def _build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="Generate and check every table, write nothing.")
    ap.add_argument("--allow-shrink", action="store_true",
                    help="Write a table even when it has fewer non-empty "
                         "orders than the table it replaces, or that table "
                         "cannot be read.")
    return ap


def _err(message: str) -> None:
    print(message, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    patch = bop.resolve_patch()
    try:
        champs = load_roster(roster_table_path(patch))
    except RegenRefused as exc:
        _err(str(exc))
        return exc.code

    if not bop._engine_up():
        _err("DS engine at 127.0.0.1:8860 is not responding - refusing to "
             "regenerate (a dead engine yields empty orders). Start it via "
             "tools/start_daemon_slayer.py and re-run.")
        return EXIT_ENGINE_DOWN

    print(f"P6 G4 regen patch={patch} engine={bop.engine_version()} "
          f"champions={len(champs)}")
    planned = generate_all(champs, patch)
    try:
        check_tables(planned, allow_shrink=args.allow_shrink)
    except RegenRefused as exc:
        _err(str(exc))
        return exc.code

    if args.dry_run:
        for label, path, payload in planned:
            print(f"  {label} {_champ_count(payload)}ch/"
                  f"{count_nonempty_orders(payload)}cells -> {path.name} "
                  "(dry run, not written)")
        print("dry run complete - nothing written")
        return EXIT_OK

    written: list[str] = []
    for label, path, payload in planned:
        try:
            _writer_for(label)(payload, path)
        except OSError as exc:
            _err(f"write of {path.name} failed ({type(exc).__name__}); "
                 f"already written: {', '.join(written) or 'none'}; the rest "
                 "were not attempted - re-run to complete the set")
            return EXIT_WRITE_FAILED
        written.append(path.name)
        print(f"  {label} {_champ_count(payload)}ch/"
              f"{count_nonempty_orders(payload)}cells -> {path.name}")
    print("HZ-B1 + HZ-B2 regen complete")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
