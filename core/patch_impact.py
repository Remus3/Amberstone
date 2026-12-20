"""Per-patch "what changed for YOUR champions" aggregation (read-only).

Joins the cross-patch Daemon Slayer snapshot diff (RM-110,
``tools/ds_patch_diff.diff_snapshots``) against the tracked player's OWN
``rewind_history.db`` play counts, so the answer is not "here is the patch
note" but "here is the slice of the patch note that touches the champions you
actually play". Deterministic - ZERO Riot / Claude / network dependency, the
Haiku-to-ZERO lane sibling of core.duration_winrate / core.session_hygiene /
core.playstyle_labels.

Never raises. A missing or never-filled db, a missing snapshot, or an
unreadable diff returns an ok payload with an empty champion list and a stated
reason - the panel renders the "-" sentinel rather than an error. A db that
exists but cannot be opened or queried is not a missing one: it returns ok
False, source "unavailable" and error "open" or "query" (S144-T-3067). A
wrong-shaped diff section contributes no changes instead of raising
(S144-T-1094); a bad argument falls back to its default (S144-T-1096); an old
/ new patch that is not a snapshot name ("16.14.1") never reaches the diff
tool or a path (S144-T-1097).

Results follow the RM-610 resolved-WR rule (core.resolved_wr.classify): a
remake (shorter than MIN_DURATION_S, or an early surrender) is not a game; a
game whose result is unknown (NULL / junk tracked_win) was played, so it
counts toward games, min_games and play share, but never enters wins or the
winrate denominator (S144-T-1093; it used to be a loss). The read-only db URI
comes from Path.as_uri(), so a '#', '?' or '%' in the checkout path no longer
ends or rewrites the path (S144-T-1092).

Two joins, both trap-avoiding:

* ``matches.tracked_champion_id`` is a Riot NUMERIC id while every DS snapshot
  registry is keyed on the DDragon id string ("MonkeyKing"), so the bridge is
  ``champions.json``'s ``key`` field. Joining on a display name would silently
  drop champions (memory ``reference_rewind_champion_join_on_key``).
* An ITEM change is attributed to a champion only when that item id appears in
  the champion's build order for the requested mode, read off the builds diff
  itself - no second registry load, no guessing.

The diff is injectable (``diff_fn``) exactly like core.duration_winrate's
``conn`` seam, so the tests never touch ``data/`` and stay clean-checkout safe.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Callable, Optional

from core.resolved_wr import classify, resolution_select
from core.smoothed_rates import laplace_rate

log = logging.getLogger("rc.patch_impact")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_REWIND_DB = _PROJECT_ROOT / "data" / "rewind_history.db"
_DS_DIR = _PROJECT_ROOT / "data" / "daemon_slayer"

# map_id per mode - same convention as core.duration_winrate.MODE_MAPS.
MODE_MAPS: dict[str, int] = {"sr": 11, "aram": 12, "arena": 30}
VALID_MODES = ("sr", "aram", "arena")
DEFAULT_MODE = "aram"

MIN_DURATION_S = 300      # drop remakes (mirror duration_winrate)
DEFAULT_MIN_GAMES = 5     # below this the champion is not "yours" yet
DEFAULT_TOP_N = 12        # cap the card; the tail is noise

# A snapshot dir name: "16.14.1". Same shape as the route's _PATCH_RE
# (dashboard/routes_patch_impact.py); ASCII digits only, so it is a single
# plain path segment and never "..", a separator or a drive.
_PATCH_RE = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){0,3}")
# A Riot numeric champion id as champions.json spells it ("222").
_KEY_RE = re.compile(r"[0-9]{1,9}")


def _is_patch_name(name) -> bool:
    return isinstance(name, str) and _PATCH_RE.fullmatch(name) is not None


def _open_ro() -> Optional[sqlite3.Connection]:
    """A read-only connection to the rewind db, or None when there is none.

    A db that exists but cannot be opened raises sqlite3.Error / OSError /
    ValueError, so the caller can tell the two apart. The URI comes from
    Path.as_uri(), which percent-encodes '#', '?' and '%' (S144-T-1092). The
    caller closes it (compute_patch_impact)."""
    if not _REWIND_DB.exists():
        return None
    uri = _REWIND_DB.resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def _unavailable(error: str) -> dict:
    # A fixed reason, never exception text (same shape as op_score_curve).
    return {"ok": False, "source": "unavailable", "error": error}


def _patch_sort_key(name: str) -> tuple:
    parts = []
    for chunk in str(name).split("."):
        try:
            parts.append(int(chunk))
        except ValueError:
            parts.append(-1)
    return tuple(parts)


def available_patches(root: Optional[Path] = None) -> list[str]:
    """Snapshot patch dirs under data/daemon_slayer, oldest first.

    Only directories named like a patch ("16.14.1") count, so a stray
    "16.99_tmp" can never become the newest snapshot (S144-T-1097)."""
    base = Path(root) if root is not None else _DS_DIR
    try:
        names = [p.name for p in base.iterdir()
                 if _is_patch_name(p.name) and p.is_dir()]
    except OSError as exc:
        log.warning("patch_impact patches: %s", exc)
        return []
    return sorted(names, key=_patch_sort_key)


def champion_key_map(patch: str, root: Optional[Path] = None) -> dict[int, dict]:
    """Riot numeric champion id -> {"id": ddragon_id, "name": display name}.

    Empty dict when the snapshot is absent or malformed, or when ``patch`` is
    not a snapshot name (never raises; S144-T-1095). A key counts only as a
    positive int (never a bool or a float) or a str of ASCII digits, and the
    name falls back to the DDragon id unless it is a non-empty str.
    """
    if not _is_patch_name(patch):
        log.warning("patch_impact champions.json: not a snapshot name")
        return {}
    base = Path(root) if root is not None else _DS_DIR
    path = base / patch / "champions.json"
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("patch_impact champions.json: %s", type(exc).__name__)
        return {}
    data = blob.get("data") if isinstance(blob, dict) else None
    if not isinstance(data, dict):
        return {}
    out: dict[int, dict] = {}
    for ddragon_id, entry in data.items():
        if not isinstance(entry, dict):
            continue
        numeric = _champion_key(entry.get("key"))
        if numeric is None:
            continue
        name = entry.get("name")
        out[numeric] = {"id": ddragon_id,
                        "name": name if isinstance(name, str) and name
                        else ddragon_id}
    return out


def _champion_key(raw) -> Optional[int]:
    """A positive Riot champion id from an int or an ASCII-digit str."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str) and _KEY_RE.fullmatch(raw):
        value = int(raw)
    else:
        return None
    return value if value > 0 else None


def _played_champions(map_id: int, conn: sqlite3.Connection
                      ) -> Optional[tuple[dict[int, list[int]], int]]:
    """({champion_id: [games, wins, resolved]}, unresolved) over the tracked
    player's own matches.

    Each row is judged by core.resolved_wr.classify (RM-610, S144-T-1093): a
    remake is not a game; an unknown result is a game but not resolved. A row
    whose champion id is not a positive int is not a champion and is skipped.

    None (not an empty map) when the query fails - e.g. a present db file with
    no `matches` table, or a closed connection - so the caller can report
    the failure instead of passing it off as an empty corpus (P2-5).
    """
    try:
        sql = ("SELECT m.tracked_champion_id, m.tracked_win"
               + resolution_select(conn, "m")
               + " FROM matches m WHERE m.map_id = ?"
               " AND m.game_duration_s >= ?"
               " AND m.tracked_champion_id IS NOT NULL")
        cur = conn.execute(sql, (map_id, MIN_DURATION_S))
        names = [d[0] for d in cur.description]
        per: dict[int, list[int]] = {}
        unresolved = 0
        for raw in cur:
            champ_id = raw[0]
            if (isinstance(champ_id, bool) or not isinstance(champ_id, int)
                    or champ_id <= 0):
                continue
            kind = classify(dict(zip(names, raw)))
            if kind == "remake":
                continue
            slot = per.setdefault(champ_id, [0, 0, 0])
            slot[0] += 1
            if kind == "unknown":
                unresolved += 1
                continue
            slot[2] += 1
            if kind == "win":
                slot[1] += 1
        return per, unresolved
    except sqlite3.Error as exc:
        log.warning("patch_impact query: %s", exc)
        return None


# True only for a readable db that holds no `matches` table (a zero-byte or
# never-filled file): no history yet, not a fault.
def _has_no_matches_table(conn: sqlite3.Connection) -> bool:
    try:
        row = conn.execute("SELECT 1 FROM sqlite_master "
                           "WHERE name = 'matches'").fetchone()
    except sqlite3.Error:
        return False
    return row is None


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _as_rows(value) -> list:
    """The dict rows of a diff list; anything else is no rows."""
    if not isinstance(value, (list, tuple)):
        return []
    return [row for row in value if isinstance(row, dict)]


def _pairs(fields):
    """(field, old, new) for every [old, new] pair in a fields mapping."""
    for field, pair in _as_dict(fields).items():
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            yield field, pair[0], pair[1]


def _item_id(value) -> Optional[str]:
    """An item id as its str key, or None (bool / dict / None are not ids)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value:
        return value
    return None


def _build_side(value) -> Optional[list]:
    """A build side as a list, or None; a str is NOT a list of item ids."""
    return list(value) if isinstance(value, (list, tuple)) else None


def _index_changes(report: dict, mode: str) -> dict[str, dict]:
    """DDragon champion id -> {"champion": [...], "abilities": [...],
    "builds": [...], "build_items": set}. Fail-soft on any missing section."""
    index: dict[str, dict] = {}

    def slot(champ) -> Optional[dict]:
        if not isinstance(champ, str) or not champ:
            return None  # a DDragon id is a non-empty str
        return index.setdefault(champ, {
            "champion": [], "abilities": [], "builds": [], "build_items": set(),
        })

    sections = _as_dict(_as_dict(report).get("sections"))

    for row in _as_rows(_as_dict(sections.get("champions")).get("changed")):
        entry = slot(row.get("id"))
        if entry is None:
            continue
        for field, old, new in _pairs(row.get("fields")):
            entry["champion"].append({"field": field, "old": old, "new": new})

    for row in _as_rows(_as_dict(sections.get("abilities")).get("changed")):
        entry = slot(row.get("champion"))
        if entry is None:
            continue
        key = row.get("key")
        if row.get("change"):
            entry["abilities"].append({"key": key, "field": row["change"],
                                       "old": None, "new": None})
            continue
        for field, old, new in _pairs(row.get("fields")):
            entry["abilities"].append({"key": key, "field": field,
                                       "old": old, "new": new})

    builds = _as_dict(_as_dict(sections.get("builds")).get(mode))
    for row in _as_rows(builds.get("changed")):
        entry = slot(row.get("champion"))
        if entry is None:
            continue
        pair = row.get("items")
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            old, new = _build_side(pair[0]), _build_side(pair[1])
        else:
            old, new = None, None
        entry["builds"].append({"archetype": row.get("archetype"),
                                "old": old, "new": new})
        for side in (old, new):
            for raw in side or []:
                item_id = _item_id(raw)
                if item_id is not None:
                    entry["build_items"].add(item_id)

    return index


def _item_changes(report: dict) -> dict[str, dict]:
    """Item id -> {"name": str, "fields": [{"field","old","new"}]}."""
    sections = _as_dict(_as_dict(report).get("sections"))
    out: dict[str, dict] = {}
    for row in _as_rows(_as_dict(sections.get("items")).get("changed")):
        item_id = _item_id(row.get("id"))
        if item_id is None:
            continue
        fields = [{"field": field, "old": old, "new": new}
                  for field, old, new in _pairs(row.get("fields"))]
        if fields:
            name = row.get("name")
            out[item_id] = {
                "name": name if isinstance(name, str) and name else item_id,
                "fields": fields,
            }
    return out


def _count_arg(value, default: int) -> int:
    """An int (never a bool) clamped to >= 1; anything else is ``default``."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(1, value)


def compute_patch_impact(mode: str = DEFAULT_MODE,
                         old_patch: Optional[str] = None,
                         new_patch: Optional[str] = None,
                         top_n: int = DEFAULT_TOP_N,
                         min_games: int = DEFAULT_MIN_GAMES,
                         conn: Optional[sqlite3.Connection] = None,
                         diff_fn: Optional[Callable] = None,
                         patches: Optional[list] = None,
                         key_map: Optional[dict] = None) -> dict:
    """The player's most-played champions, each annotated with what this patch
    changed for it.

    ``mode`` in VALID_MODES (else DEFAULT_MODE). ``top_n`` / ``min_games`` are
    ints clamped to >= 1 (a bool, float, str or None is the default).
    ``old_patch`` / ``new_patch`` default to the two newest snapshots on disk;
    one that is not a snapshot name is refused before the diff runs.
    ``conn`` / ``diff_fn`` / ``patches`` / ``key_map`` are test-injection
    seams. Never raises: no history yet or a failed diff returns ok with
    ``champions: []`` and a populated ``reason``; a db that exists but cannot
    be read returns ok False (S144-T-3067, see the module docstring).

    Per champion, ``games`` counts every played game (remakes excluded),
    ``wins`` / ``resolved`` only games with a known result, and ``winrate`` is
    the Laplace rate over resolved games (None when there are none).
    ``unresolved`` counts the played games with an unknown result.
    """
    if not isinstance(mode, str) or mode not in MODE_MAPS:
        mode = DEFAULT_MODE
    top_n = _count_arg(top_n, DEFAULT_TOP_N)
    min_games = _count_arg(min_games, DEFAULT_MIN_GAMES)

    known = list(patches) if patches is not None else available_patches()
    if new_patch is None or old_patch is None:
        if len(known) < 2:
            return _empty(mode, old_patch, new_patch, top_n, min_games,
                          "fewer than two patch snapshots on disk")
        old_patch = old_patch or known[-2]
        new_patch = new_patch or known[-1]
    if not (_is_patch_name(old_patch) and _is_patch_name(new_patch)):
        log.warning("patch_impact: old / new patch is not a snapshot name")
        return _empty(mode, None, None, top_n, min_games,
                      "patch is not a snapshot name")

    if diff_fn is None:
        try:
            from tools.ds_patch_diff import diff_snapshots as diff_fn  # noqa: PLC0415
        except ImportError as exc:  # pragma: no cover - import is repo-local
            log.warning("patch_impact diff import: %s", exc)
            return _empty(mode, old_patch, new_patch, top_n, min_games,
                          "patch diff tool unavailable")
    try:
        report = diff_fn(old_patch, new_patch)
    except Exception as exc:  # noqa: BLE001 - never raises
        log.warning("patch_impact diff: %s", exc)
        return _empty(mode, old_patch, new_patch, top_n, min_games,
                      "patch diff failed - see logs")

    index = _index_changes(report, mode)
    items = _item_changes(report)
    names = key_map if key_map is not None else champion_key_map(new_patch)

    own = conn is None
    result, error = None, ""
    if own:
        try:
            conn = _open_ro()
        except (sqlite3.Error, OSError, ValueError) as exc:
            log.warning("patch_impact open: %s", exc)
            error = "open"
    try:
        if conn is not None:
            result = _played_champions(MODE_MAPS[mode], conn)
            if result is None and not _has_no_matches_table(conn):
                error = "query"
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    if result is None:
        # P2-5: no history yet is a STATED reason, so the panel never tells a
        # fresh install "no champion has enough games yet".
        return _unavailable(error) if error else _empty(
            mode, old_patch, new_patch, top_n, min_games,
            "no readable match history yet")
    per, unresolved = result

    total = sum(slot[0] for slot in per.values())
    played = [(champ_id, games, wins, resolved)
              for champ_id, (games, wins, resolved) in per.items()
              if games >= min_games]
    played.sort(key=lambda r: (-r[1], r[0]))

    if not isinstance(names, dict):
        names = {}
    out = []
    for champ_id, games, wins, resolved in played[:top_n]:
        meta = names.get(champ_id)
        meta = meta if isinstance(meta, dict) else {}
        ddragon_id = meta.get("id")
        changes = index.get(ddragon_id) if isinstance(ddragon_id, str) else None
        changes = changes or {"champion": [], "abilities": [], "builds": [],
                              "build_items": set()}
        touched = [
            {"item_id": iid, **items[iid]}
            for iid in sorted(changes["build_items"]) if iid in items
        ]
        count = (len(changes["champion"]) + len(changes["abilities"])
                 + len(changes["builds"]) + len(touched))
        out.append({
            "champion_id": champ_id,
            "champion": ddragon_id,
            "name": meta.get("name"),
            "games": games,
            "wins": wins,
            "winrate": (round(100.0 * laplace_rate(wins, resolved), 1)
                        if resolved else None),
            "play_share": round(100.0 * games / total, 1) if total else None,
            "change_count": count,
            "champion_changes": changes["champion"],
            "ability_changes": changes["abilities"],
            "build_changes": changes["builds"],
            "item_changes": touched,
            "resolved": resolved,
        })

    payload = _empty(mode, old_patch, new_patch, top_n, min_games, None)
    payload["champions"] = out
    payload["n_matches"] = total
    payload["changed_items"] = len(items)
    payload["unresolved"] = unresolved
    return payload


def _empty(mode: str, old_patch, new_patch, top_n: int, min_games: int,
           reason: Optional[str]) -> dict:
    return {
        "ok": True,
        "mode": mode,
        "old_patch": old_patch,
        "new_patch": new_patch,
        "top_n": top_n,
        "min_games": min_games,
        "n_matches": 0,
        "changed_items": 0,
        "reason": reason,
        "champions": [],
        "unresolved": 0,
    }
