"""Ad-hoc conditional-candidate inspector.

Dumps the per-form damage blocks for a (champion, key) so the discrete-pair
requirement for a conditional block_index conversion can be verified against
the live Meraki snapshot - NOT against ROADMAP/_meta recollection.

Usage:  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/ds_cond_inspect.py <Champion> [KEY ...]
"""
import json
import re
import sys
from pathlib import Path

# A patch directory name: core.ds_patch_resolver's _PATCH_RE, restated here so
# this path-run script needs no sys.path insert (a test pins the two equal).
_PART = r"(?:0|[1-9][0-9]{0,2})"
_PATCH_RE = re.compile(rf"{_PART}\.{_PART}(?:\.{_PART})?")
# utf-8-sig: a BOM'd pointer kept U+FEFF through strip() and the snapshot path
# missed on a good patch. PATCH is joined into the snapshot path below, so
# anything but one patch name ("", "../x", "16.22.1/..") is refused before
# any read (S144-Q-491).
PATCH = Path(r"data/daemon_slayer/current.txt").read_text(encoding="utf-8-sig").strip()
if _PATCH_RE.fullmatch(PATCH) is None:
    _MSG = f"ds_cond_inspect: current.txt does not name one patch: {PATCH!r}"
    raise SystemExit(_MSG)
D = json.loads(
    Path(rf"data/daemon_slayer/{PATCH}/champion_abilities.json").read_text(encoding="utf-8")
)["data"]

SCALE_FIELDS = (
    "base", "total_ad_pct", "bonus_ad_pct", "ap_pct",
    "caster_max_hp_pct", "caster_bonus_hp_pct", "caster_missing_hp_pct",
    "target_max_hp_pct", "target_missing_hp_pct", "target_current_hp_pct",
    "target_bonus_hp_pct", "target_armor_pct", "bonus_armor_pct",
    "bonus_mr_pct", "caster_max_mp_pct",
)


def show(champ: str, keys: list[str]) -> None:
    c = D.get(champ)
    if c is None:
        print(f"!! champion {champ!r} not in snapshot")
        return
    for key in keys:
        forms = c.get(key)
        print(f"\n===== {champ} {key} =====")
        if not forms:
            print("  (no forms)")
            continue
        for fi, form in enumerate(forms):
            print(f"  -- form {fi}: name={form.get('name')!r} "
                  f"dmg_type={form.get('damage_type')} "
                  f"parse_status={form.get('parse_status')}")
            blocks = form.get("damage_blocks", [])
            for bi, b in enumerate(blocks):
                sc = {f: b.get(f) for f in SCALE_FIELDS if b.get(f)}
                print(f"     block[{bi}] name={b.get('name')!r} "
                      f"kind={b.get('attribute_kind')} "
                      f"type={b.get('damage_type')}  {sc}")
            if not blocks:
                print("     (no damage_blocks)")


if __name__ == "__main__":
    champ = sys.argv[1]
    keys = sys.argv[2:] or ["P", "Q", "W", "E", "R"]
    show(champ, keys)
