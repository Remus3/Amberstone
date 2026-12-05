"""gated_g715_crit_share.py - G7-15 corpus probe: crit share of incoming physical damage.

G7-15 (docs/LIVE_GAME_GATED_SYNC.md GATE 7) carries two incoming-share
midpoints in ``agents/daemon_slayer/ehp.py``: ``_ASSUMED_INCOMING_AA_SHARE``
(measured headless 2026-07-18, LEDGER 799 + 809) and
``_ASSUMED_INCOMING_CRIT_SHARE`` (0.5, filed as "NOT measured at all ... wants a
real crit-heavy comp"). This tool is the one-command, read-only probe of the
crit half, from the same store the AA half was measured on.

WHERE THE CRITS ARE. ``data/rewind_history.db`` ``timeline_events`` keeps each
``CHAMPION_KILL``'s ``victimDamageReceived`` list in ``victim_damage_json``
(``scripts/rewind_scraper.py``). Every entry names its source spell, and a
critical basic attack is its own spell name (``<champion>critattack``,
``<champion>critattack2``, ``jinxqcritattack``), separate from
``<champion>basicattack``. So the crit-damage share is a sum, not a model.

THE ESTIMATOR. Per kill, over entries with ``type == "OTHER"`` (champion
sourced; MINION / TOWER / MONSTER excluded, as for the AA half):
  phys      = sum of ``physicalDamage``            (the engine's denominator)
  crit      = phys of entries whose spell name contains ``critattack``
  aa        = phys of entries with ``basic`` true  (the AA-half reproduction)
Pooled shares are sum(crit) / sum(phys); the per-kill distribution is over
kills with phys > 0. ``crit_heavy`` is the pooled share over kills where any
crit landed (the "crit-heavy comp" the row asks for, at its most generous).
Biases (stated, not corrected): death-conditioned (only kills carry the list);
ability crits that do not use a crit-attack spell name (Yasuo Q and the like)
are missed, so ``crit`` is a floor; the crit hit's WHOLE physical damage is
counted (Randuin's reduces the whole critical strike); every queue cached.
Spell names holding ``crit`` but not ``critattack`` are reported apart as
``crit_named_other`` and never added.

PREDICATE (stated in the G7-15 row before any retune):
  ready  READY iff the store exists, at least MIN_EVENTS kills carry phys > 0
         and at least one crit-attack entry is seen; THIN iff fewer kills;
         NO_CRIT_TOKEN iff the kills are there but no crit-attack name is.
  The tool never proposes a value: what the constant is meant to be (a
  population mean, a crit-heavy figure, a percentile) is a policy act, and
  moving it stays operator-gated (it re-ranks every build holding Randuin's).

READ-ONLY: opens the store with ``mode=ro``; prints aggregates only, never a
match id, game id or player id; never ticks a row. A kill list is bytes RC did
not author: a ``physicalDamage`` that is not a real int / float (a bool, a
string, a container), not finite, or above MAX_ENTRY_DAMAGE is no reading; a
non-str ``spellName`` is no spell name (never a crit); a row json cannot parse
(too deep, or not UTF-8, included) is counted ``bad_json``; and a mode or
patch is printed only when it is a plain token (a mode of ASCII letters,
digits and ``_``, a patch of ASCII digit groups), else by JSON type / as
``unknown`` (never its content).

USAGE (from a worktree it reads the MAIN checkout's data/)
    python tools/gated_g715_crit_share.py
    python tools/gated_g715_crit_share.py --json
Exit 0 = READY, 1 = THIN or NO_CRIT_TOKEN, 2 = store absent or unreadable,
3 = REFUSED (a usage error), before the store is opened.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.gated_frame_readback import main_checkout  # noqa: E402

STORE_REL = Path("data") / "rewind_history.db"
CRIT_TOKEN = "critattack"
CHAMPION_SOURCE_TYPE = "OTHER"
MIN_EVENTS = 1000
DESIGN_VALUE = 0.5  # ehp.py _ASSUMED_INCOMING_CRIT_SHARE (pinned by test)
PERCENTILES = (0.5, 0.75, 0.82, 0.9)
EXIT_REFUSED = 3
# one victimDamageReceived entry above this is junk, not a hit: it also keeps
# every pooled sum finite (two 1e308 entries summed to inf, and round(inf)
# raised OverflowError out of the whole run)
MAX_ENTRY_DAMAGE = 10 ** 7
_MODE_TOKEN = re.compile(r"[A-Za-z0-9_]{1,64}")
_PATCH_PART = re.compile(r"[0-9]{1,4}")
_TYPE_TAGS = ((bool, "<bool>"), ((int, float), "<number>"), (str, "<str>"),
              ((bytes, bytearray), "<bytes>"), (list, "<list>"), (dict, "<object>"))

_QUERY = (
    "SELECT e.victim_damage_json, m.game_mode, m.patch "
    "FROM timeline_events e LEFT JOIN matches m ON m.match_id = e.match_id "
    "WHERE e.event_type = 'CHAMPION_KILL' AND e.victim_damage_json IS NOT NULL"
)


def _damage(v: object) -> float | None:
    # a real int / float (never a bool or a string), finite, in
    # (0, MAX_ENTRY_DAMAGE], else None: a NaN token poisoned every pooled
    # share, an inf read as a whole kill's damage, an int past float range
    # raised OverflowError, and a str "nan" / "inf" went through float()
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, int) and v > MAX_ENTRY_DAMAGE:
        return None
    f = float(v)
    # the range test is also the finiteness test: NaN fails both comparisons
    # and inf fails the cap
    return f if 0 < f <= MAX_ENTRY_DAMAGE else None


def _type_tag(v: object) -> str:
    return next((tag for kind, tag in _TYPE_TAGS if isinstance(v, kind)),
                f"<{type(v).__name__}>")


def _mode_label(mode: object) -> str:
    # printed by value only when a plain token: a str() of bytes / a dict, a
    # Riot-ID-shaped string or a non-ASCII byte (a cp1252 console cannot print
    # it) reached the text and --json output verbatim (RM-906 leak path)
    if mode is None or (isinstance(mode, str) and not mode):
        return "unknown"
    if isinstance(mode, str) and _MODE_TOKEN.fullmatch(mode):
        return mode
    return _type_tag(mode)


def split_kill(entries: Iterable[dict]) -> dict[str, float]:
    """Physical damage of one kill's list, split into phys / crit / aa / other-crit."""
    out = {"phys": 0.0, "crit": 0.0, "aa": 0.0, "crit_named_other": 0.0}
    for e in entries:
        if not isinstance(e, dict) or e.get("type") != CHAMPION_SOURCE_TYPE:
            continue
        p = _damage(e.get("physicalDamage"))
        if p is None:
            continue
        spell = e.get("spellName")
        # a non-str spell name is none: str() of {"n": "xcritattack"} read as a crit
        name = spell.lower() if isinstance(spell, str) else ""
        out["phys"] += p
        if CRIT_TOKEN in name:
            out["crit"] += p
        elif "crit" in name:
            out["crit_named_other"] += p
        if e.get("basic") is True:
            out["aa"] += p
    return out


def _share(num: float, den: float) -> float | None:
    return round(num / den, 4) if den > 0 else None


def _patch_key(patch: Any) -> str:
    # major.minor when both are ASCII digit groups, else "unknown": any
    # dotted string ("Some Name.Other") was printed as a patch key
    if not isinstance(patch, str):
        return "unknown"
    parts = patch.split(".")
    if len(parts) >= 2 and all(_PATCH_PART.fullmatch(p) for p in parts[:2]):
        return ".".join(parts[:2])
    return "unknown"


def _dist(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    s = sorted(values)
    out: dict[str, Any] = {"n": len(s), "mean": round(statistics.fmean(s), 4)}
    for p in PERCENTILES:
        out[f"p{round(p * 100)}"] = round(s[int(p * (len(s) - 1))], 4)
    return out


def measure(rows: Iterable[tuple[Any, Any, Any]]) -> dict[str, Any]:
    """Aggregate (victim_damage_json, game_mode, patch) rows; pure, no I/O."""
    tot = defaultdict(float)
    by_mode: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    by_patch: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    heavy = defaultdict(float)
    per_kill: list[float] = []
    stats = {"rows": 0, "bad_json": 0, "empty": 0, "kills_with_phys": 0,
             "kills_with_crit": 0}
    for raw, mode, patch in rows:
        stats["rows"] += 1
        try:
            entries = json.loads(raw)
        except (TypeError, ValueError, RecursionError):
            # too deep for json is one bad row, not a dead probe
            stats["bad_json"] += 1
            continue
        if not isinstance(entries, list) or not entries:
            stats["empty"] += 1
            continue
        k = split_kill(entries)
        if k["phys"] <= 0:
            continue
        stats["kills_with_phys"] += 1
        per_kill.append(k["crit"] / k["phys"])
        k["kills"] = 1.0
        for key, val in k.items():
            tot[key] += val
            by_mode[_mode_label(mode)][key] += val
            by_patch[_patch_key(patch)][key] += val
        if k["crit"] > 0:
            stats["kills_with_crit"] += 1
            for key, val in k.items():
                heavy[key] += val

    def view(acc: dict[str, float]) -> dict[str, Any]:
        return {"crit_share": _share(acc["crit"], acc["phys"]),
                "aa_share": _share(acc["aa"], acc["phys"]),
                "crit_of_aa": _share(acc["crit"], acc["aa"]),
                "crit_named_other_share": _share(acc["crit_named_other"], acc["phys"]),
                "phys": round(acc["phys"]), "kills": int(acc["kills"])}

    if stats["kills_with_phys"] < MIN_EVENTS:
        ready = "THIN"
    elif tot["crit"] <= 0:
        ready = "NO_CRIT_TOKEN"
    else:
        ready = "READY"
    pooled = view(tot)
    crit_share = pooled["crit_share"]
    return {
        "ready": ready,
        "design_value": DESIGN_VALUE,
        "min_events": MIN_EVENTS,
        "pooled": pooled,
        "crit_heavy": view(heavy),
        "per_kill_crit_share": _dist(per_kill),
        "design_value_percentile": (
            round(sum(1 for v in per_kill if v < DESIGN_VALUE) / len(per_kill), 4)
            if per_kill else None),
        "design_over_pooled": (round(DESIGN_VALUE / crit_share, 2)
                               if crit_share else None),
        "by_mode": {m: view(a) for m, a in sorted(by_mode.items())},
        "by_patch": {p: view(a) for p, a in sorted(by_patch.items())},
        "stats": stats,
    }


def default_store(root: Path = _ROOT) -> Path:
    base = main_checkout(root) or root
    return base / STORE_REL


def read_store(db_path: Path) -> dict[str, Any]:
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    # one TEXT cell that is not UTF-8 raised OperationalError mid-iteration
    # and voided the whole store ("unreadable"); decoded with U+FFFD it is one
    # bad_json row (or a "<str>" mode) instead
    conn.text_factory = lambda b: b.decode("utf-8", "replace")
    try:
        return measure(conn.execute(_QUERY))
    finally:
        conn.close()


def _text(r: dict[str, Any]) -> str:
    p = r["pooled"]
    lines = [
        f"ready {r['ready']} (kills with phys {r['stats']['kills_with_phys']}, "
        f"with a crit {r['stats']['kills_with_crit']}, min {r['min_events']})",
        f"pooled crit_share {p['crit_share']} aa_share {p['aa_share']} "
        f"crit_of_aa {p['crit_of_aa']} crit_named_other {p['crit_named_other_share']}",
        f"crit_heavy crit_share {r['crit_heavy']['crit_share']}",
        f"per_kill {json.dumps(r['per_kill_crit_share'])}",
        f"design {r['design_value']} sits at per-kill percentile "
        f"{r['design_value_percentile']}, {r['design_over_pooled']}x the pooled share",
    ]
    for m, v in r["by_mode"].items():
        lines.append(f"mode {m}: crit {v['crit_share']} aa {v['aa_share']} kills {v['kills']}")
    for pt, v in r["by_patch"].items():
        lines.append(f"patch {pt}: crit {v['crit_share']} aa {v['aa_share']} kills {v['kills']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    doc = (__doc__ or "").strip()
    desc = doc.splitlines()[0] if doc else "G7-15 corpus probe"
    ap = argparse.ArgumentParser(description=desc)
    ap.add_argument("--data-root", help="root holding data/rewind_history.db")
    ap.add_argument("--json", action="store_true")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        # --help exits 0; a usage error exits 2, which is the "store absent"
        # code here, so it reads EXIT_REFUSED instead
        if not exc.code:
            return 0
        sys.stderr.write("REFUSED: usage error (see above)\n")
        return EXIT_REFUSED
    db = (Path(args.data_root) / STORE_REL) if args.data_root else default_store()
    if not db.is_file():
        print(f"store absent: {STORE_REL.as_posix()}", file=sys.stderr)
        return 2
    try:
        r = read_store(db)
    except sqlite3.Error as exc:
        print(f"store unreadable: {type(exc).__name__}", file=sys.stderr)
        return 2
    print(json.dumps(r, indent=2, sort_keys=True) if args.json else _text(r))
    return 0 if r["ready"] == "READY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
