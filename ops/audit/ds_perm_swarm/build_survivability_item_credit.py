"""RF1 generic-bruiser-template survivability item-credit table builder (offline).

The hybrid/bruiser scorer (``hybrid.rank_items_by_hybrid``) emits a near-fixed
generic AD-DPS template for every bruiser - Void Immolation / Blade of The Ruined
King / Trinity Force / Heartsteel / Essence Reaver / Runaan's Hurricane - because
its sort key ``hybrid_delta_pct = alpha*dps_pct + beta*ehp_pct`` is alpha-weighted
toward damage and its default mixed-damage target preset under-credits the pure
resist / sustain axis. So the WIN-correlated survivability items the player base
actually wins ARAM on (Spirit Visage / Jak'Sho / Sterak's Gage / Death's Dance /
Black Cleaver / Force of Nature / Randuin's Omen / Thornmail / Titanic Hydra /
Fimbulwinter) sink below the generic template - the DSP10 consolidated report's
"buried winners".

This builder distills, from the swarm's ground truth (``dsp10_consolidated.json``
buried-winners + ``rewind_history.db`` WIN-rate), the per-champion set of TERMINAL,
non-boot SURVIVABILITY items DS buries on hybrid/bruiser champs but the player base
wins on - the survivability-credit set. The output
``agents/daemon_slayer/survivability_item_credit.json`` powers the DEFAULT-OFF
``prefer_survivability_by_win`` seam in ``hybrid.rank_items_by_hybrid``: when ON,
those items are floated above the generic template BY WIN-TABLE MEMBERSHIP (NOT by
the hybrid delta - the whole defect is that the scorer rates them low). The seam
ships DEFAULT-OFF; the live default-ON flip is EXCLUDED
(docs/LIVE_GAME_GATED_SYNC.md) - do not flip blind.

ROOT-CAUSE distinction from the sibling seams (verify-before-redo):
  * DSP2 ``exempt_offclass_by_win`` - un-strips off-class items from the
    ranged-MARKSMAN deny set; bruisers are not marksmen, so it never fires here.
  * DSP11 ``prefer_kit_axis_by_win`` - floats kit-axis items in the DPS/BURST
    rankers GATED ON ``delta_dps > 0``; survivability items add EHP not DPS so
    their delta is ~0/negative and would never float there. RF1 lives in the
    HYBRID ranker and floats by table membership.
  * Cluster A (Zilean/Shaco/Kayle/Seraphine AP-in-ARAM archetype divergence) is a
    SEPARATE, operator-gated policy decision and is deliberately NOT in this table.

Run:
    python ops/audit/ds_perm_swarm/build_survivability_item_credit.py        # write
    python ops/audit/ds_perm_swarm/build_survivability_item_credit.py --check # verify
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
_OUT = _ROOT / "agents" / "daemon_slayer" / "survivability_item_credit.json"

# The hybrid/bruiser scorer lane only (report scorer == "hybrid"). The DPS/burst
# lanes are DSP2/DSP11's; the AP-mage / enchanter / tank lanes are RF2/RF3.
_SCORER = "hybrid"

# Cluster A AP-in-ARAM set is operator-gated - never table these even if a future
# report run mislabels one as hybrid.
_EXCLUDE_CHAMPS = {"Zilean", "Shaco", "Kayle", "Seraphine"}

# Survivability / sustain / bruiser-defensive TERMINAL items the pure-damage-biased
# hybrid sort under-credits. An item enters the table only if it is BOTH a buried
# winner in the WIN data AND on this survivability axis - this rejects the off-axis
# DPS items (IE / Guinsoo's on MasterYi) + boots + components the raw report carries
# (those are a DSP11 / within-axis / noise matter, not the survivability defect).
_SURVIVABILITY_NAMES: set[str] = {
    "Force of Nature",
    "Spirit Visage",
    "Jak'Sho, The Protean",
    "Sterak's Gage",
    "Death's Dance",
    "Black Cleaver",
    "Randuin's Omen",
    "Thornmail",
    "Titanic Hydra",
    "Fimbulwinter",
    "Sundered Sky",
    "Stridebreaker",
    "Iceborn Gauntlet",
    "Overlord's Bloodmail",
    "Wit's End",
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
    # S144-T-1492..1498: the selection rule is shared with RF2 / RF3 so a fix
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
            "source": "RF1 build_survivability_item_credit.py",
            "anchored_to": "ops/audit/ds_perm_swarm/report/dsp10_consolidated.json (hybrid/bruiser scorer lane)",
            "ds_patch": patch,
            "min_rewind_n": _MIN_N,
            "scorer_lane": _SCORER,
            "note": "DEFAULT-OFF prefer_survivability_by_win seam input (hybrid ranker). Cluster A excluded (operator-gated).",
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
        print(f"cannot build survivability_item_credit.json: {exc}", file=sys.stderr)
        return 3
    if args.check:
        # S144-D-236: the committed _meta.ds_patch stamp is provenance, kept.
        if not committed_matches(_OUT, built):
            print("DRIFT: survivability_item_credit.json != fresh build", file=sys.stderr)
            return 2
        print("survivability_item_credit.json in sync")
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
