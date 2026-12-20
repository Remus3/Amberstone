# arch: static champion data thin loader | section=coaching | frozen=no
"""
champion_profiles.py - loads per-champion data from data/champion_profiles/*.json.

Fields per champion: dmg, role, mana, sustain, mechanic, aram.
Source of truth is the JSON files; edit those, not this loader.

The import never fails on a data file (S144-T-3253..3255). A file that cannot be
read, or whose values no reader understands, is left out and named in one WARNING;
its champion is then UNKNOWN to the readers, which is their documented case, and
never coached as a default. On a hot reload (ops/rc_dev_runtime.py) such a file
keeps the row it last loaded.
"""
import json
import logging
from pathlib import Path

_log = logging.getLogger("rc.champion_profiles")

_DATA_DIR = Path(__file__).parent / "data" / "champion_profiles"

_ROLES = ("tank", "fighter", "mage", "assassin", "marksman", "support")
_DMG = ("ad", "ap", "hybrid")
_NAMED_IN_LOG = 5


def _bad_field(row: object) -> str:
    """Return what makes a parsed row unusable, or "" when it is sound."""
    if not isinstance(row, dict):
        return "not an object"
    if row.get("role") not in _ROLES:
        return "role"
    if row.get("dmg") not in _DMG:
        return "dmg"
    for key in ("mana", "sustain"):
        if not isinstance(row.get(key), bool):
            return key
    return "" if isinstance(row.get("mechanic", ""), str) else "mechanic"


def _load_profiles(data_dir: Path, last_good: dict[str, dict]) -> dict[str, dict]:
    """Return every profile; a bad file falls back to its last good row, if any."""
    out: dict[str, dict] = {}
    bad: list[str] = []
    paths = sorted(data_dir.glob("*.json"))
    for path in paths:
        try:
            # utf-8-sig: an editor that saves a BOM does not cost the champion.
            row = json.loads(path.read_text(encoding="utf-8-sig"))
            why = _bad_field(row)
        except (OSError, ValueError, RecursionError) as exc:
            row, why = None, type(exc).__name__
        if why:
            bad.append(f"{path.name} ({why})")
            row = last_good.get(path.stem)
        if row is not None:
            out[path.stem] = row
    if not paths:
        _log.warning("no champion profiles found: every champion is unknown")
    elif bad:
        more = " ..." if len(bad) > _NAMED_IN_LOG else ""
        _log.warning("%d of %d champion profiles not usable: %s%s", len(bad),
                     len(paths), ", ".join(bad[:_NAMED_IN_LOG]), more)
    return out


# A reload runs in the same namespace, so the previous table is still bound here.
CHAMPIONS: dict[str, dict] = _load_profiles(
    _DATA_DIR, globals().get("CHAMPIONS") or {})

TANKS          = {n for n, d in CHAMPIONS.items() if d["role"] == "tank"}
FIGHTERS       = {n for n, d in CHAMPIONS.items() if d["role"] == "fighter"}
MAGES          = {n for n, d in CHAMPIONS.items() if d["role"] == "mage"}
ASSASSINS      = {n for n, d in CHAMPIONS.items() if d["role"] == "assassin"}
MARKSMEN       = {n for n, d in CHAMPIONS.items() if d["role"] == "marksman"}
SUPPORTS       = {n for n, d in CHAMPIONS.items() if d["role"] == "support"}

AD_CHAMPS      = {n for n, d in CHAMPIONS.items() if d["dmg"] == "ad"}
AP_CHAMPS      = {n for n, d in CHAMPIONS.items() if d["dmg"] == "ap"}
HYBRID_CHAMPS  = {n for n, d in CHAMPIONS.items() if d["dmg"] == "hybrid"}
SUSTAIN_CHAMPS = {n for n, d in CHAMPIONS.items() if d.get("sustain")}
MANA_CHAMPS    = {n for n, d in CHAMPIONS.items() if d.get("mana")}
