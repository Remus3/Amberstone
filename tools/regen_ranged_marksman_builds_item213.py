"""Item 213 - regenerate ranged-marksman build_paths through the fixed
DPS-scorer off-class filter so polluted melee-bruiser / tank items
(Trinity Force, Heartsteel, Bastionbreaker, Umbral Glaive, ...) are
purged from every Caitlyn / Jinx / Ezreal class ADC build across all
modes (SR / ARAM / Arena).

Why a bespoke regen (not the existing align/collapse tools):
  * data/champion_loadouts.json is ALREADY collapsed (items 178/179) -
    each champion carries sr-collapsed / aram-collapsed / arena-collapsed
    variants with a build_paths[] list. The collapse tool only reorganizes
    source variants; it does NOT call the engine, so re-running it would
    preserve the polluted item lists verbatim.
  * champion_loadout_align.py only engine-regenerates SR, and operates on
    the PRE-collapse schema.

This script walks the collapsed build_paths for ranged marksmen
(Marksman tag + attackrange >= 500 per the engine's own gate) and
regenerates each carry-axis path's items through plan_build_order. The
fixed engine's ranged-marksman deny-set fires through the DPS scorer so
the regenerated items are clean by construction. The unique-passive
no-double rule is enforced by the engine. Non-carry alt-paths on a
marksman (e.g. an AP / mage / bruiser flavor path) are left as-is EXCEPT
that any deny-set item is stripped in-place (defense-in-depth).

The engine is reached via plan_build_order -> the HTTP DS client. Since
the LIVE :8860 server runs the OLD engine, this script spins up the
worktree's FIXED engine on a temp port in a background thread and
monkeypatches the client port for the duration of the run.

ORDERING: build_paths items follow purchase order (boots integral for
SR/ARAM at slot ~2, excluded for Arena). plan_build_order injects boots
for SR/ARAM and is called with inject_boots=False for Arena.

The write goes through core.polled_json.atomic_write_bytes (fsync, WinError 5
retry, no scratch left behind; ensure_ascii=True, LF, one trailing newline as
before), after a backup of the bytes read, created exclusively as
``<name>.bak-item213-<timestamp>`` (``-<n>`` on a collision), so a backup
never overwrites an earlier one.

Hardening (s144 true-audit, S144-T-2030..2035):

* The temp engine starts only when a carry path needs a regen, and is shut
  down, closed and the client port / timeout it patched restored when the run
  ends. A start failure (port in use, /health never up) is a FAILED row.
* A carry path whose regen failed, came back empty or still holds a deny-set
  or non-text item is left UNCHANGED and reported FAILED - never written as a
  stripped stub.
* A malformed entry / variants / variant / build_paths / path / items / key
  (wrong JSON type) is left exactly as it is and reported MALFORMED; the
  rest of the file is still processed. Only a variant the run changed has its
  ``items`` re-synced to ``build_paths[0]``, and only from a list of text.
* Exit codes: 0 ok; 1 a FAILED or MALFORMED row (good rows are still
  written); 2 bad input or usage (absent / unreadable / non-JSON /
  wrong-shaped loadouts file, ``--port`` outside 1..65535, a ``--champion``
  not in the file), nothing written; 3 the backup or the write failed, the
  prior file kept. Every printed line is ASCII (backslash escapes).
"""
from __future__ import annotations

import argparse
import http.client
import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from agents.daemon_slayer.data_loader import DataSnapshot  # noqa: E402
from agents.daemon_slayer.rank import (  # noqa: E402
    OFFCLASS_MARKSMAN_ITEM_NAMES,
    _is_ranged_marksman,
)
from core import polled_json  # noqa: E402
from core.measured_enemy_stats import (
    ARAM_FLAT_AT_14,
    ARENA_BY_LEVEL,
    RIFT_ALL_AT_14,
    StatLine,
)

_LOADOUTS = _ROOT / "data" / "champion_loadouts.json"

# Mode -> (engine mode string, inject boots, level, enemy baseline).
_SR = ("SR", True)
_ARAM = ("ARAM", True)
_ARENA = ("ARENA", False)
_MODE_FOR_COLLAPSED = {
    "sr-collapsed": _SR,
    "aram-collapsed": _ARAM,
    "arena-collapsed": _ARENA,
}
# Engine mode -> the average enemy team at _LEVEL (armor, mr, max_hp, bonus_hp).
_LEVEL = 14
_TARGETS: dict[str, StatLine] = {
    "SR": RIFT_ALL_AT_14,
    "ARAM": ARAM_FLAT_AT_14,
    "ARENA": ARENA_BY_LEVEL[_LEVEL],
}
_SLOTS = 6

# Variant-key tokens that mark a carry-axis (ADC) build path. These are
# regenerated through the carry / dps scorer (clean ADC pool). Non-carry
# tokens (mage / bruiser / assassin flavor on a marksman) are NOT
# regenerated - only their deny-set items are stripped in place.
_CARRY_TOKENS = (
    "carry", "adc", "crit", "on-hit", "onhit", "ad-", "lethality",
    "manamune", "primary",
)


EXIT_OK = 0
EXIT_FAILED = 1
EXIT_INPUT = 2
EXIT_WRITE = 3
_MIN_CARRY_ITEMS = 5
_BACKUP_TRIES = 100


class InputError(ValueError):
    """The loadouts file or the command line cannot be used; nothing written."""


def _ascii(text: object) -> str:
    """Return ``text`` as printable ASCII, non-ASCII as backslash escapes."""
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


def _say(text: object, *, err: bool = False) -> None:
    print(_ascii(text), file=sys.stderr if err else sys.stdout)


def _is_item_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(i, str) for i in value)


def _is_carry_path(path_key: str) -> bool:
    k = (path_key or "").lower()
    return any(tok in k for tok in _CARRY_TOKENS)


class _Engine:
    """A started temp DS server and the client settings it replaced."""

    def __init__(self, server, client, prior_port, prior_timeout) -> None:
        self.server = server
        self.thread: threading.Thread | None = None
        self.client = client
        self.prior_port = prior_port
        self.prior_timeout = prior_timeout


def _stop_worktree_engine(engine: _Engine | None) -> None:
    """Shut the temp server down, close its socket, restore the client."""
    if engine is None:
        return
    try:
        if engine.thread is not None:
            engine.server.shutdown()
            engine.thread.join(timeout=5.0)
    finally:
        try:
            engine.server.server_close()
        finally:
            engine.client.DEFAULT_PORT = engine.prior_port
            engine.client.DEFAULT_TIMEOUT = engine.prior_timeout


def _start_worktree_engine(port: int) -> _Engine:
    """Start the worktree's fixed DS engine on ``port`` in a daemon thread
    and point the client at it.

    Returns the handle :func:`_stop_worktree_engine` takes. If ``/health``
    never answers, or the wait raises anything but a transport error, the
    server is stopped and the client restored before the error propagates.
    """
    import urllib.request

    import core.daemon_slayer_client as client
    from agents.daemon_slayer import server as ds_server

    snap = DataSnapshot.load()
    srv = ds_server.start_server("127.0.0.1", port, snapshot=snap)
    engine = _Engine(srv, client, client.DEFAULT_PORT, client.DEFAULT_TIMEOUT)
    try:
        t = threading.Thread(target=srv.serve_forever, daemon=True,
                             name="item213-ds-engine")
        t.start()
        engine.thread = t
        client.DEFAULT_PORT = port  # type: ignore[attr-defined]
        # Give the client a generous timeout - the regen is offline, not live.
        client.DEFAULT_TIMEOUT = 15.0  # type: ignore[attr-defined]
        for _ in range(50):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/health", timeout=2.0
                ) as r:
                    if r.status == 200:
                        return engine
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.1)
        raise RuntimeError("worktree DS engine did not come up on temp port")
    except BaseException:
        _stop_worktree_engine(engine)
        raise


def _regen_carry_path(champion: str, engine_mode: str, inject_boots: bool):
    """Return the regenerated item-name list for a carry-axis path, or
    None if the engine could not plan."""
    from core.build_order import plan_build_order

    armor, mr, max_hp, bonus_hp = _TARGETS[engine_mode]
    res = plan_build_order(
        champion,
        "carry",
        level=_LEVEL,
        owned_item_ids=[],
        mode=engine_mode,
        target_armor=armor,
        target_mr=mr,
        target_max_hp=max_hp,
        target_bonus_hp=bonus_hp,
        slots=_SLOTS,
        inject_boots=inject_boots,
        timeout=15.0,
    )
    if res is None or not res.order:
        return None
    return [s.item_name for s in res.order]


def _load(path: Path) -> tuple[dict, bytes]:
    """Return (parsed loadouts, the bytes read) or raise InputError."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise InputError(f"cannot read {path.name} ({type(exc).__name__})") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise InputError(f"{path.name} is not UTF-8 JSON ({type(exc).__name__})") from exc
    if not isinstance(data, dict) or not isinstance(data.get("champions"), dict):
        raise InputError(f"{path.name} has no 'champions' object")
    return data, raw


def _write_backup(raw: bytes) -> Path:
    """Write ``raw`` to a new backup file, never replacing an existing one.

    A failed write removes only the file this call created.
    """
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = f"{_LOADOUTS.name}.bak-item213-{ts}"
    for n in range(_BACKUP_TRIES):
        cand = _LOADOUTS.with_name(base if n == 0 else f"{base}-{n}")
        created = False
        try:
            with cand.open("xb") as fh:
                created = True
                fh.write(raw)
        except FileExistsError:
            continue
        except OSError:
            if created:
                cand.unlink(missing_ok=True)
            raise
        return cand
    raise FileExistsError(f"no free backup name for {base}")


def _port(text: str) -> int:
    try:
        port = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a port number: {text!r}") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"port outside 1..65535: {port}")
    return port


class _Parser(argparse.ArgumentParser):
    """argparse with an ASCII stderr line and the tool's usage exit code."""

    def error(self, message: str):  # type: ignore[override]
        self.print_usage(sys.stderr)
        _say(f"error: {message}", err=True)
        raise SystemExit(EXIT_INPUT)


def _checked_regen(regen, deny) -> tuple[list[str] | None, str]:
    """Return (items, "") for a usable engine build, else (None, reason)."""
    if not regen:
        return None, "engine produced no build"
    if not _is_item_list(regen):
        return None, "engine build holds a non-text item"
    off = [it for it in regen if it in deny]
    if off:
        return None, f"engine build still holds off-class items {off}"
    return list(regen), ""


def main(argv: list[str]) -> int:
    ap = _Parser(description=__doc__)
    ap.add_argument("--port", type=_port, default=18893,
                    help="temp port for the worktree DS engine (1..65535)")
    ap.add_argument("--dry-run", action="store_true",
                    help="report changes without writing")
    ap.add_argument("--champion", default=None,
                    help="limit to a single champion (debug)")
    args = ap.parse_args(argv)

    try:
        data, raw = _load(_LOADOUTS)
    except InputError as exc:
        _say(f"error: {exc}", err=True)
        return EXIT_INPUT
    champs = data["champions"]
    if args.champion is not None and args.champion not in champs:
        _say(f"error: champion {args.champion!r} is not in {_LOADOUTS.name}",
             err=True)
        return EXIT_INPUT

    snap = DataSnapshot.load()
    deny = OFFCLASS_MARKSMAN_ITEM_NAMES
    # The loadout file uses display names ("Kai'Sa", "Miss Fortune") while
    # the engine champions dict is keyed by id ("Kaisa", "MissFortune").
    # Resolve via the server's display revmap so display-vs-id drift
    # (Kai'Sa / Kog'Maw / Miss Fortune are ranged marksmen) is not missed.
    from agents.daemon_slayer.server import _resolve_champion_id

    ranged: list[str] = []
    for n in champs:
        eid = _resolve_champion_id(snap, n)
        rec = snap.champions.get(eid)
        if rec and _is_ranged_marksman(rec):
            ranged.append(n)
    if args.champion is not None:
        ranged = [n for n in ranged if n == args.champion]
        if not ranged:
            _say(f"{args.champion}: not a ranged marksman; nothing to do")
            return EXIT_OK

    regen_cache: dict[tuple[str, str], list[str] | None] = {}
    engine_state: dict = {"started": False, "handle": None, "error": ""}
    malformed: list[str] = []
    failed: list[str] = []
    n_regen = 0
    n_stripped = 0
    touched_champs: set[str] = set()

    def _regen_for(champion: str, engine_mode: str, inject_boots: bool):
        cache_key = (champion, engine_mode)
        if cache_key not in regen_cache:
            if not engine_state["started"]:
                engine_state["started"] = True
                try:
                    engine_state["handle"] = _start_worktree_engine(args.port)
                except (OSError, RuntimeError) as exc:
                    engine_state["error"] = (
                        f"temp engine did not start ({type(exc).__name__})")
            if engine_state["error"]:
                regen_cache[cache_key] = None
            else:
                regen_cache[cache_key] = _regen_carry_path(
                    champion, engine_mode, inject_boots)
        return regen_cache[cache_key]

    try:
        for champion in ranged:
            entry = champs[champion]
            if not isinstance(entry, dict):
                malformed.append(f"{champion}: entry is not an object")
                continue
            variants = entry.get("variants")
            if variants is None:
                continue
            if not isinstance(variants, dict):
                malformed.append(f"{champion}: variants is not an object")
                continue
            for ck, (engine_mode, inject_boots) in _MODE_FOR_COLLAPSED.items():
                variant = variants.get(ck)
                if not variant:
                    continue
                where = f"{champion} {ck}"
                if not isinstance(variant, dict):
                    malformed.append(f"{where}: variant is not an object")
                    continue
                paths = variant.get("build_paths")
                if paths is None:
                    continue
                if not isinstance(paths, list):
                    malformed.append(f"{where}: build_paths is not a list")
                    continue
                changed = False
                for idx, path in enumerate(paths):
                    if not isinstance(path, dict):
                        malformed.append(f"{where} path {idx}: not an object")
                        continue
                    items = path.get("items")
                    if items is None:
                        continue
                    path_key = path.get("key")
                    if path_key is None:
                        path_key = ""
                    if not _is_item_list(items) or not isinstance(path_key, str):
                        malformed.append(
                            f"{where} path {idx}: items must be a list of text"
                            " and key text")
                        continue
                    if not any(it in deny for it in items):
                        # Already clean (e.g. item-208 hand-fixed SR builds).
                        # Leave the curated distinct build untouched -
                        # preserves Crit vs Lethality vs On-Hit distinctness.
                        continue
                    # Strip deny-set items in place first (preserves the
                    # curated build's identity / distinctness).
                    cleaned = [it for it in items if it not in deny]
                    if (_is_carry_path(path_key)
                            and len(cleaned) < _MIN_CARRY_ITEMS):
                        # Carry-axis path went too short after stripping -
                        # the whole build was off-class junk. Regenerate the
                        # full sequence through the fixed clean dps pool so
                        # the path is a real 6-item ADC build. If that fails
                        # the path is left as it is: never a 2-item stub.
                        regen, why = _checked_regen(
                            _regen_for(champion, engine_mode, inject_boots),
                            deny)
                        if regen is None:
                            why = engine_state["error"] or why
                            failed.append(
                                f"{where} path {idx} ({path_key}): {why};"
                                " left unchanged")
                            continue
                        path["items"] = regen
                        n_regen += 1
                        changed = True
                        continue
                    # Otherwise keep the stripped-in-place build (preserves a
                    # genuinely off-class flavor path's identity, and keeps a
                    # carry path that still has >=5 clean items distinct).
                    path["items"] = cleaned
                    n_stripped += 1
                    changed = True
                if not changed:
                    continue
                touched_champs.add(champion)
                # Keep the collapsed variant-level items in sync with
                # build_paths[0] (the primary) per the collapse contract.
                primary = paths[0]
                if isinstance(primary, dict) and _is_item_list(
                        primary.get("items") or []):
                    variant["items"] = list(primary.get("items") or [])
                else:
                    malformed.append(
                        f"{where}: build_paths[0] is malformed; variant items"
                        " not re-synced")
    finally:
        _stop_worktree_engine(engine_state["handle"])

    for line in malformed:
        _say(f"MALFORMED: {line}")
    for line in failed:
        _say(f"FAILED: {line}")
    _say(
        f"ranged marksmen: {len(ranged)} | paths regenerated: {n_regen} | "
        f"non-carry paths stripped: {n_stripped} | champs touched: "
        f"{len(touched_champs)} | failed: {len(failed)} | "
        f"malformed: {len(malformed)}"
    )
    rc = EXIT_FAILED if (failed or malformed) else EXIT_OK

    if args.dry_run:
        _say("(dry-run; no write)")
        return rc

    payload = (json.dumps(data, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    if not touched_champs or payload == raw:
        _say("nothing to write")
        return rc

    try:
        backup = _write_backup(raw)
        polled_json.atomic_write_bytes(_LOADOUTS, payload)
    except OSError as exc:
        _say(f"error: write failed ({type(exc).__name__}); "
             f"{_LOADOUTS.name} kept as it was", err=True)
        return EXIT_WRITE
    _say(f"wrote {_LOADOUTS} (backup {backup.name})")
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
