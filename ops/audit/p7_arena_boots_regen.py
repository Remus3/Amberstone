"""P7 Arena boots 22-mirror refresh - Arena-only table regeneration.

The P6-G4 deferred tail (the SR tier-3 sibling shipped item 423): the
Arena (map 30) build-order tables carried the BARE 3xxx tier-2 boots ids
(e.g. 3111 Mercury's Treads), which are map30=False - illegal on the Arena
map. core.build_order._select_boots now remaps the resolved tier-2 boot to
its 22-prefixed map30-legal Arena mirror (_BOOTS_ARENA_MIRROR) when the mode
is Arena/CHERRY. This regenerates ONLY the three Arena tables so SR + ARAM
stay byte-identical on disk (ARAM 3xxx boots are map12-legal; SR uses tier-3):

  1. flat (display-keyed, full DDragon roster):
       data/daemon_slayer/<patch>/build_orders_arena.json
  2. HZ-B1 (canonical-keyed):
       data/daemon_slayer/build_orders/<patch>/build_orders_arena.json
  3. HZ-B2 variants (canonical-keyed):
       data/daemon_slayer/build_orders/<patch>/build_order_variants_arena.json

The HZ tables use the canonical roster committed in the HZ-B1 SR table at the
live patch (ops/audit/p6g4_regen.py load_roster).

Requires the live DS engine at 127.0.0.1:8860 (core.daemon_slayer_client).

Safety contract (S144-T-1377..1382), the same one ops/audit/p6g4_regen.py
carries. The planners swallow a dead engine per cell and return an EMPTY order,
so without these checks a run against a down or dying engine would overwrite
the good Arena tables with full-size tables of empty orders and exit 0. The
script therefore:

* validates both rosters before anything else (EXIT_NO_ROSTER: the HZ-B1 SR
  table missing, not UTF-8, not JSON, not an object, a blank name or fewer than
  MIN_ROSTER champions; the DDragon flat roster unreadable or seed-sized);
* refuses before generating anything when the engine does not answer
  (EXIT_ENGINE_DOWN);
* generates all three tables first and writes NONE of them unless every one has
  at least one non-empty order (EXIT_EMPTY_TABLE) and none has fewer non-empty
  orders than the table it would replace (EXIT_SHRINK; ``--allow-shrink`` for a
  deliberate shrink). A table with no readable predecessor has no baseline;
* reports a write that fails part-way (EXIT_WRITE_FAILED), naming the tables
  already written and the one that failed, instead of a traceback.

``--dry-run`` generates and runs every check, then writes nothing; its exit code
is the one a real run would return.

Usage:
  python ops/audit/p7_arena_boots_regen.py [--dry-run] [--allow-shrink]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import core.build_order_precompute as bop  # noqa: E402
import core.build_order_variants as bov  # noqa: E402
from ops.audit.p6g4_regen import (  # noqa: E402
    EXIT_EMPTY_TABLE,
    EXIT_ENGINE_DOWN,
    EXIT_NO_ROSTER,
    EXIT_OK,
    EXIT_SHRINK,
    EXIT_WRITE_FAILED,
    MIN_ROSTER,
    RegenRefused,
    count_nonempty_orders,
    load_roster,
    roster_table_path,
)

_MODE_KEY = "arena"
_DS_MODE = "ARENA"
_FLAT_LABEL = "flat"


def _load_flatgen():
    """Import tools/daemon_slayer_build_orders_generate.py by path (the
    module name is not an importable package path)."""
    path = _ROOT / "tools" / "daemon_slayer_build_orders_generate.py"
    spec = importlib.util.spec_from_file_location("_ds_flatgen", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def count_flat_cells(payload: object) -> int:
    """Non-empty id lists in a flat table payload (``{champ: {class: [ids]}}``);
    junk shapes count zero."""
    rows = payload.get("build_orders") if isinstance(payload, dict) else None
    if not isinstance(rows, dict):
        return 0
    cells = 0
    for classes in rows.values():
        if not isinstance(classes, dict):
            continue
        for ids in classes.values():
            if isinstance(ids, list) and ids:
                cells += 1
    return cells


def _counter_for(label: str):
    return count_flat_cells if label == _FLAT_LABEL else count_nonempty_orders


def _champ_count(payload: dict) -> int:
    rows = payload.get("build_orders")
    return len(rows) if isinstance(rows, dict) else 0


def _existing_cells(path: Path, counter) -> int | None:
    """Non-empty orders in the table on disk, or None when there is no readable
    table to compare against (absent, unreadable or not JSON)."""
    try:
        payload = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return counter(payload)


def load_flat_roster(flatgen) -> list[str]:
    """The flat generator's full DDragon display-name roster.

    Raises RegenRefused(EXIT_NO_ROSTER) when the registry cannot be read or is
    seed-sized (load_champions already refuses a zero-champion registry).
    """
    try:
        champs = list(flatgen.load_champions())
    except bop.RosterUnavailableError as exc:
        raise RegenRefused(EXIT_NO_ROSTER, f"flat roster: {exc}") from exc
    except (OSError, ValueError, RecursionError) as exc:
        # ValueError covers JSONDecodeError and UnicodeDecodeError.
        raise RegenRefused(
            EXIT_NO_ROSTER,
            "flat roster (DDragon champion registry) is missing or unreadable "
            f"({type(exc).__name__})",
        ) from exc
    if len(champs) < MIN_ROSTER:
        raise RegenRefused(
            EXIT_NO_ROSTER,
            f"flat roster has only {len(champs)} champions - refusing to regen "
            "against a seed-sized roster",
        )
    return champs


def generate_all(flatgen, flat_champs: list[str], champs: list[str],
                 patch: str) -> list[tuple[str, Path, dict]]:
    """Every (label, out_path, payload) for the run, in write order."""
    return [
        (_FLAT_LABEL,
         flatgen.out_dir_for(patch, None) / f"build_orders_{_MODE_KEY}.json",
         flatgen.generate_mode(_MODE_KEY, flat_champs, patch)),
        ("HZ-B1", bop.out_dir_for(patch) / f"build_orders_{_MODE_KEY}.json",
         bop.generate_table(champs, mode=_DS_MODE)),
        ("HZ-B2",
         bov.out_dir_for(patch) / f"build_order_variants_{_MODE_KEY}.json",
         bov.generate_table(champs, mode=_DS_MODE)),
    ]


def check_tables(planned: list[tuple[str, Path, dict]], *,
                 allow_shrink: bool) -> None:
    """Raise RegenRefused if any planned table must not be written."""
    for label, path, payload in planned:
        counter = _counter_for(label)
        cells = counter(payload)
        if cells == 0:
            raise RegenRefused(
                EXIT_EMPTY_TABLE,
                f"{label} {path.name}: sweep produced 0 non-empty orders across "
                f"{_champ_count(payload)} champions - refusing to write any "
                "table (engine failure mid-sweep?)",
            )
        old = _existing_cells(path, counter)
        if old is not None and cells < old and not allow_shrink:
            raise RegenRefused(
                EXIT_SHRINK,
                f"{label} {path.name}: sweep produced {cells} non-empty orders, "
                f"the table on disk has {old} - refusing to write any table "
                "(partial sweep?); pass --allow-shrink if the drop is intended",
            )


def _summary(label: str, path: Path, payload: dict) -> str:
    return (f"  {label} {_champ_count(payload)}ch/"
            f"{_counter_for(label)(payload)}cells -> {path.name}")


def _build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="Generate and check every table, write nothing.")
    ap.add_argument("--allow-shrink", action="store_true",
                    help="Write a table even when it has fewer non-empty "
                         "orders than the table it replaces.")
    return ap


def _err(message: str) -> None:
    print(message, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    patch = bop.resolve_patch()
    flatgen = _load_flatgen()
    try:
        champs = load_roster(roster_table_path(patch))
        flat_champs = load_flat_roster(flatgen)
    except RegenRefused as exc:
        _err(str(exc))
        return exc.code

    if not bop._engine_up():
        _err("DS engine at 127.0.0.1:8860 is not responding - refusing to "
             "regenerate (a dead engine yields empty orders). Start it via "
             "tools/start_daemon_slayer.py and re-run.")
        return EXIT_ENGINE_DOWN

    print(f"P7 Arena boots regen patch={patch} engine={bop.engine_version()} "
          f"champions={len(champs)} flat_champions={len(flat_champs)}")
    planned = generate_all(flatgen, flat_champs, champs, patch)
    try:
        check_tables(planned, allow_shrink=args.allow_shrink)
    except RegenRefused as exc:
        _err(str(exc))
        return exc.code

    if args.dry_run:
        for label, path, payload in planned:
            print(_summary(label, path, payload) + " (dry run, not written)")
        print("dry run complete - nothing written")
        return EXIT_OK

    writers = {_FLAT_LABEL: flatgen.atomic_write, "HZ-B1": bop.atomic_write,
               "HZ-B2": bov.atomic_write}
    written: list[str] = []
    for label, path, payload in planned:
        try:
            writers[label](payload, path)
        except OSError as exc:
            _err(f"write of {label} {path.name} failed "
                 f"({type(exc).__name__}); already written: "
                 f"{', '.join(written) or 'none'}; the rest were not "
                 "attempted - re-run to complete the set")
            return EXIT_WRITE_FAILED
        written.append(f"{label} {path.name}")
        print(_summary(label, path, payload))
    print("Arena regen complete")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
