"""G5 live-engine confirmation: where do the lolmath-favored 'never
recommended' items actually RANK in the live DS scorer? If they appear in
the ranked list at a low position, the gap is scorer valuation (in-pool,
out-ranked), not pool membership. Probes the live Daemon Slayer engine
through ``core.daemon_slayer_client`` (loopback :8860, the client's
DEFAULT_PORT).

Run from the repo root: ``python ops/audit/lolmath_ds_sweep/g5_live_rank_probe.py``.
Exit 0 when every case ranked, 1 when any case got no ranking (engine down,
unreachable or an unusable reply), so a dead engine never reads as a run.

Reading the output: an item missing from a ranking that was cut at ``TOP``
rows is reported as ``beyond top <TOP>``, never as absent - only a ranking
shorter than ``TOP`` lists the whole candidate pool, so only there does a
missing item read ``ABSENT``. A ranking the client served from its kit-less
fallback is marked ``FELL BACK`` (it is not the requested archetype's).
``item_ids=[]`` ranks onto an empty build, which under-ranks amp items
(CLAUDE.md probe trap); the positions are relative, not a build verdict.
"""
from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[3])

TOP = 120

# (champion, archetype, [lolmath-wanted item NAMES to locate in the ranking])
CASES = [
    ("Talon", "assassin", ["Profane Hydra", "Hubris", "Youmuu's Ghostblade",
                            "Serylda's Grudge", "Umbral Glaive"]),
    ("Akali", "assassin", ["Lich Bane", "Hextech Gunblade", "Stormsurge",
                           "Shadowflame", "Rabadon's Deathcap"]),
    ("Lux", "mage", ["Liandry's Torment", "Blackfire Torch", "Shadowflame",
                     "Stormsurge", "Cryptbloom"]),
    ("Jhin", "carry", ["Hubris", "The Collector", "Lord Dominik's Regards",
                       "Infinity Edge"]),
]


def _default_rank():
    if _REPO_ROOT not in sys.path:
        sys.path.insert(0, _REPO_ROOT)
    from core.daemon_slayer_client import rank_for_primary_archetype
    return rank_for_primary_archetype


def _position_label(pos, ranked_len):
    if pos:
        return f"rank #{pos}"
    if ranked_len >= TOP:
        return f"beyond top {TOP} (ranking truncated)"
    return "ABSENT from the full ranking"


def main(rank=None) -> int:
    """Run every case; return 0 when all ranked, 1 when any did not."""
    if rank is None:
        rank = _default_rank()
    failures = 0
    for champ, arch, wanted in CASES:
        out = rank(
            champ, arch, level=11, item_ids=[], mode="SR",
            target_armor=80.0, target_mr=60.0, target_max_hp=2400.0,
            target_bonus_hp=1000.0, top=TOP, filter_shared_uniques=True,
        )
        if not isinstance(out, dict) or not out.get("ok"):
            print(f"\n{champ} [{arch}]: ENGINE UNREACHABLE ({out!r})")
            failures += 1
            continue
        rows = out.get("ranked")
        rows = rows if isinstance(rows, list) else []
        ranked = [r for r in rows if isinstance(r, dict)]
        pos_by_name = {}
        for i, r in enumerate(rows, 1):
            if isinstance(r, dict):
                pos_by_name.setdefault(r.get("item_name"), i)
        fell_back = " FELL BACK (kit-less fallback)" if out.get("fell_back") else ""
        print(f"\n{champ} [{arch}] scorer={out.get('scorer')} "
              f"ranked_len={len(ranked)}{fell_back}")
        top6 = [r.get("item_name") for r in ranked[:6]]
        print(f"  DS top6: {top6}")
        for nm in wanted:
            label = _position_label(pos_by_name.get(nm), len(rows))
            print(f"    {nm:26} -> {label}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
