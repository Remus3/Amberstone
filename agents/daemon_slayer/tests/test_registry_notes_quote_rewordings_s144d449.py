"""S144-D-449 - 8 more DS sidecar quotes stop claiming what their own slot's
kit text does not (text only, same fixed-table shape as S144-D-448).

WHY. The ``source_quote`` in each ``<axis>_registry_notes.json`` row is the
provenance a reader uses to see what a registry row models. The S144-D-448
verifier found two quotes that credit a slot with another slot's effect
(waveclear Kennen E "applying marks" - the marks are his passive; threatrange
Kha'Zix P "exiting brush" - the kit says "whenever the enemy loses sight of
him"). The sibling sweep over every sidecar row quoting the same abilities
found six more:

- extendedduel Kennen E: "100% bonus attack speed and energizing his next 5
  attacks to each apply a mark of the storm" - the 100% is movement speed and
  the recast grants attack speed past the cap for 4 seconds; no marks.
- waveclear Katarina Q: "Bouncing Blades ... applying marks" - the ability is
  Bouncing Blade and its Dagger applies no mark.
- zonecontrol Shaco W: "sits dormant up to 60s" - the kit says 40 (+ 10% AP).
- objdamage Bel'Veth E: "true damage against large monsters" - the slashes
  deal physical damage, 150% to monsters.
- allyamp and mobility Braum W: "leaps ... for a few seconds" - the kit says
  he dashes, and the resistances last 3 seconds.

Each row's registry KIND does not rest on the removed claim (Kennen E stays
RAMP on the attack-speed steroid, Bel'Veth E stays MONSTER_BONUS on the 150%,
Braum W LEAP keeps its weight, which equals DASH), so no registry changes
(Tier-1, no ENGINE_VERSION bump). Rows whose kind DOES rest on an unbacked
claim (zonecontrol Akali W / Kled R / Viktor E / Milio E / Taliyah Q, allyamp
Yuumi E HEAL) are a Tier-2 filing in the cycle report, not here.

THE GUARD reuses the S144-D-448 ``problems`` check: each key must match
exactly one row, every fragment must appear in the quote AND in the slot's
``effects_descriptions`` or ``name``, and every removed claim must be absent
from the quote. Matching is case-insensitive.

MEASURED 2026-11-10 (patch 16.22.1, ENGINE 1.291.0).

LIMITS: only the 8 rows below, and only the listed fragments and removed
phrases; a new false claim elsewhere in one of these quotes is not caught.
"""

from __future__ import annotations

import unittest

from agents.daemon_slayer.tests.test_registry_notes_quote_rewordings_s144d448 import (
    _DS_DATA,
    _DS_DIR,
    Key,
    _load,
    _patch,
    _slot_text,
    problems,
)

# key -> (fragments named by the quote AND the slot text, removed claims).
_REWORDED: dict[Key, tuple[tuple[str, ...], tuple[str, ...]]] = {
    ("waveclear", "Kennen", "E", "MULTI_HIT"): (
        ("into lightning for 2 seconds", "he passes through", "reduced to 65% against non-champions"),
        ("applying marks", "dash"),
    ),
    ("threatrange", "Khazix", "P", "BURST"): (
        ("whenever the enemy loses sight of him or he activates void assault", "slow them by 25% for 2 seconds"),
        ("exiting brush", "stealth"),
    ),
    ("extendedduel", "Kennen", "E", "RAMP"): (
        ("gain bonus attack speed and be allowed to exceed the attack speed cap by the amount gained for 4 seconds",),
        ("next 5 attacks", "mark of the storm", "100% bonus attack speed"),
    ),
    ("waveclear", "Katarina", "Q", "MULTI_HIT"): (
        ("bouncing blade", "can bounce to up to two additional visible nearby enemies"),
        ("applying marks", "bouncing blades"),
    ),
    ("zonecontrol", "Shaco", "W", "TRAP"): (
        (
            "becomes stealthed after arming over 2 seconds, lasting for up to 40 (+ 10% ap) seconds",
            "upon enemy contact, fearing nearby enemies",
        ),
        ("up to 60s",),
    ),
    ("objdamage", "Belveth", "E", "MONSTER_BONUS"): (
        ("royal maelstrom deals 150% damage to monsters", "deals physical damage"),
        ("true damage",),
    ),
    ("allyamp", "Braum", "W", "STEROID"): (
        (
            "dashes to put himself between the target ally and the closest visible enemy champion",
            "bonus armor and bonus magic resistance for 3 seconds",
        ),
        ("leaps", "a few seconds"),
    ),
    ("mobility", "Braum", "W", "LEAP"): (
        (
            "dashes to put himself between the target ally and the closest visible enemy champion",
            "bonus armor and bonus magic resistance for 3 seconds",
        ),
        ("leaps", "a few seconds"),
    ),
}


class TestRewordedQuotesS144d449(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.abilities = _load(_DS_DATA / _patch() / "champion_abilities.json")["data"]
        axes = sorted({k[0] for k in _REWORDED})
        cls.rows = {a: _load(_DS_DIR / f"{a}_registry_notes.json")["entries"] for a in axes}

    def test_table_size(self) -> None:
        self.assertEqual(len(_REWORDED), 8)

    def test_every_reworded_quote_matches_its_slot(self) -> None:
        self.assertEqual(problems(_REWORDED, self.rows, self.abilities), [])

    def test_every_entry_names_a_fragment_and_a_removed_claim(self) -> None:
        for key, (fragments, removed) in _REWORDED.items():
            with self.subTest(key=key):
                self.assertTrue(fragments)
                self.assertTrue(removed)

    def test_every_removed_claim_is_absent_from_the_slot_text(self) -> None:
        """A removed claim the slot text DOES make would mean the old quote
        was right; pin that each one is really unbacked."""
        for (axis, champ, slot, kind), (_, removed) in _REWORDED.items():
            text = _slot_text(self.abilities.get(champ, {}), slot)
            for gone in removed:
                with self.subTest(key=(axis, champ, slot, kind), gone=gone):
                    self.assertNotIn(gone, text)


if __name__ == "__main__":
    unittest.main()
