"""RF2 enchanter-template survivability item-credit table builder (offline).

The HPS / enchanter scorer (``hps.rank_items_by_hps``) defaults
``enchanter_only=True`` - it restricts the candidate pool to the curated
enchanter-throughput formula registry (Echoes of Helia / Ardent Censer / Staff of
Flowing Water / Locket / Knight's Vow / Redemption). So for an enchanter played
front-to-back as a TANK-support, the HP / tank survivability items the player base
actually wins ARAM on (Guardian's Horn / Warmog's Armor / Heartsteel / Fimbulwinter)
are not merely buried - they are EXCLUDED from the pool entirely (they add zero HPS
throughput, so they are not in the registry). The generic enchanter template tops
the list and the WIN-correlated tank items never appear - the DSP10 consolidated
report's "buried winners" for the enchanter (hps) scorer lane.

This builder distills, from the swarm's ground truth (``dsp10_consolidated.json``
buried-winners on the ``hps`` scorer lane + ``rewind_history.db`` WIN-rate), the
per-champion set of TERMINAL, non-boot SURVIVABILITY items the enchanter scorer
omits but the player base wins on - the enchanter survivability-credit set. The
output ``agents/daemon_slayer/survivability_item_credit_enchanter.json`` powers the
DEFAULT-OFF ``prefer_survivability_by_win`` seam in ``hps.rank_items_by_hps``: when
ON, those items are INJECTED into the candidate pool (the enchanter_only registry
would otherwise drop them) and floated above the generic enchanter template BY
WIN-TABLE MEMBERSHIP (NOT by the HPS delta - they contribute zero HPS, the whole
defect is that the throughput scorer cannot see them). The seam ships DEFAULT-OFF;
the live default-ON flip is EXCLUDED (docs/LIVE_GAME_GATED_SYNC.md) - do not flip
blind.

ROOT-CAUSE distinction from the sibling seams (verify-before-redo):
  * RF1 ``prefer_survivability_by_win`` (hybrid lane) - the bruiser scorer DOES
    consider survivability items but its alpha-weighted damage sort buries them;
    RF1 floats by membership. The enchanter (hps) scorer is WORSE: enchanter_only
    EXCLUDES them from the pool, so RF2 must ALSO inject them before floating.
  * DSP11 ``prefer_kit_axis_by_win`` - floats kit-axis items in the DPS/BURST
    rankers GATED ON ``delta_dps > 0``; survivability items add EHP/HP not DPS so a
    delta gate would never surface them.
  * Cluster A (Zilean/Shaco/Kayle/Seraphine AP-in-ARAM archetype divergence) is a
    SEPARATE, operator-gated policy decision and is deliberately NOT in this table.
    On the hps lane both Zilean and Seraphine surface AP/mage buried winners
    (Shadowflame / Rabadon's / Malignance) - those are the Cluster-A archetype
    matter, NOT the tank-support survivability defect, so they are excluded here.

Run:
    python ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py        # write
    python ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py --check # verify
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.polled_json import atomic_write_text  # noqa: E402
from ops.audit.ds_perm_swarm.credit_table_check import (  # noqa: E402
    committed_matches,
    read_ds_patch,
    read_items_index,
    read_report_rows,
    render,
    select_survivability_credit,
)

_REPORT = _ROOT / "ops" / "audit" / "ds_perm_swarm" / "report" / "dsp10_consolidated.json"
_DS_DIR = _ROOT / "data" / "daemon_slayer"
_OUT = _ROOT / "agents" / "daemon_slayer" / "survivability_item_credit_enchanter.json"

# The enchanter / hps scorer lane only (report scorer == "hps"). The bruiser/hybrid
# lane is RF1's; the DPS/burst lanes are DSP2/DSP11's.
_SCORER = "hps"

# Cluster A AP-in-ARAM set is operator-gated - never table these even if a future
# report run surfaces one on the hps lane (Zilean/Seraphine do, with AP buried
# winners - that is the Cluster-A archetype matter, NOT a survivability defect).
_EXCLUDE_CHAMPS = {"Zilean", "Shaco", "Kayle", "Seraphine"}

# HP / tank / resist / sustain TERMINAL survivability items the enchanter throughput
# scorer omits (enchanter_only registry has zero of these - they add no HPS). An item
# enters the table only if it is BOTH a buried winner in the WIN data AND on this
# survivability axis - this rejects the off-axis AP / mage items the raw report
# carries on the Cluster-A hps rows (Shadowflame / Rabadon's / Malignance) + boots +
# components. Deliberately EXCLUDES the enchanter-template items already ranked by the
# hps scorer (Locket / Knight's Vow / Redemption / Ardent / Helia / Staff) - the seam
# is for items the scorer cannot see, not a re-sort of ones it already has.
_SURVIVABILITY_NAMES: set[str] = {
    # HP / health-stacking
    "Guardian's Horn",
    "Warmog's Armor",
    "Heartsteel",
    "Overlord's Bloodmail",
    "Titanic Hydra",
    "Sunfire Aegis",
    "Hollow Radiance",
    # mana-HP / frostfire
    "Fimbulwinter",
    "Iceborn Gauntlet",
    "Winter's Approach",
    # armor / MR resist tanks + sustain
    "Thornmail",
    "Randuin's Omen",
    "Frozen Heart",
    "Dead Man's Plate",
    "Spirit Visage",
    "Force of Nature",
    "Kaenic Rookern",
    "Abyssal Mask",
    "Jak'Sho, The Protean",
    "Sterak's Gage",
    "Death's Dance",
}

_MIN_N = 5           # rewind games the item was built in (matches report min_item_n)
_MIN_LIFT = 0.0      # win-rate lift over the champ baseline (>0)


def _ds_patch() -> str:
    # S144-T-2800: one plain patch name or ValueError (exit 3), never a path
    # that leaves _DS_DIR; see credit_table_check.read_ds_patch.
    return read_ds_patch(_DS_DIR)


def _items_index(patch: str | None = None) -> dict:
    return read_items_index(_DS_DIR / (_ds_patch() if patch is None else patch) / "items.json")


def _report_rows() -> list:
    return read_report_rows(_REPORT)


def build() -> dict:
    # S144-T-1492..1498: the selection rule is shared with RF1 / RF3 so a fix
    # cannot reach one lane only; see credit_table_check.select_survivability_credit.
    # S144-T-2801: read the pointer ONCE, so the stamp names the catalog
    # the table was built from even if current.txt moves mid-build.
    patch = _ds_patch()
    champs = select_survivability_credit(
        _report_rows(),
        _items_index(patch),
        scorer=_SCORER,
        exclude=_EXCLUDE_CHAMPS,
        names=_SURVIVABILITY_NAMES,
        min_n=_MIN_N,
        min_lift=_MIN_LIFT,
    )
    return {
        "_meta": {
            "source": "RF2 build_survivability_item_credit_enchanter.py",
            "anchored_to": "ops/audit/ds_perm_swarm/report/dsp10_consolidated.json (enchanter/hps scorer lane)",
            "ds_patch": patch,
            "min_rewind_n": _MIN_N,
            "scorer_lane": _SCORER,
            "note": "DEFAULT-OFF prefer_survivability_by_win seam input (hps/enchanter ranker). Tabled ids are INJECTED into the enchanter_only pool then floated. Cluster A excluded (operator-gated). Boots excluded.",
        },
        "champions": champs,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true",
                    help="verify the committed JSON matches a fresh build")
    args = ap.parse_args()
    try:
        built = build()
    except (OSError, ValueError) as exc:
        # S144-T-1500: an absent or malformed report / catalog - one line,
        # exit 3, nothing written (the S144-D-237 shape).
        print(f"cannot build survivability_item_credit_enchanter.json: {exc}", file=sys.stderr)
        return 3
    if args.check:
        # S144-D-236: the committed _meta.ds_patch stamp is provenance, kept.
        if not committed_matches(_OUT, built):
            print("DRIFT: survivability_item_credit_enchanter.json != fresh build", file=sys.stderr)
            return 2
        print("survivability_item_credit_enchanter.json in sync")
        return 0
    # S144-T-1499: the DS process reads this table; publish it whole or not
    # at all (scratch file + rename, LF bytes).
    atomic_write_text(_OUT, render(built))
    n_items = sum(len(v["items"]) for v in built["champions"].values())
    print(f"wrote {_OUT} - {len(built['champions'])} champs / {n_items} items")
    for champ, v in sorted(built["champions"].items()):
        names = ", ".join(i["name"] for i in v["items"])
        print(f"  {champ} [{v['axis']}]: {names}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
