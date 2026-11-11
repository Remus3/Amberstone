"""S144-D-448 - 23 DS sidecar quotes stop making claims their own slot's
kit text does not make (S144-D-446 slice (b), text only).

WHY. The ``source_quote`` in each ``<axis>_registry_notes.json`` row is the
provenance a reader uses to see what a registry row models. S144-D-441 checks
the CC verbs a quote uses; nothing checked its other claims. These 23 quotes
claimed a heal, shield, dash, invulnerability, CC immunity, reset or stealth
that the row's own slot in
``data/daemon_slayer/<current.txt>/champion_abilities.json`` does not name
(Riven R "every subsequent hit and dash", Vi R "dashing unstoppably",
Tryndamere R "invulnerable", Master Yi R "CC immunity", Xin Zhao E attack
speed "for 3 seconds" where the kit says 5, Briar E "Chompski headbutt dash"
where her E is Chilling Scream). Each is reworded to the snapshot text; the
row's registry KIND does not rest on the removed claim, so no registry
changes (Tier-1, no ENGINE_VERSION bump).

NOT HERE. Rows whose KIND rests on the unbacked claim (extendedduel Evelynn R
RESET, threatrange Naafiri W band, and the S144-D-447 list) need a re-key,
which is Tier-2 registry data. The general non-CC claim detector is
S144-D-446 slice (a), still open.

THE GUARD is a fixed table, not a detector: for each reworded row (keyed by
axis, champion, slot and kind, which must match exactly one row) every
fragment must appear in the quote AND in the slot's ``effects_descriptions``
or ``name`` (``notes`` is not read), and every removed claim must be absent
from the quote. Matching is case-insensitive.

MEASURED 2026-11-10 (patch 16.22.1, ENGINE 1.291.0).

LIMITS: only the 23 rows below are checked, and only for the listed
fragments and removed phrases; a new false claim added elsewhere in one of
these quotes is not caught.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any, Mapping, Sequence

_REPO = Path(__file__).resolve().parents[3]
_DS_DIR = _REPO / "agents" / "daemon_slayer"
_DS_DATA = _REPO / "data" / "daemon_slayer"

Key = tuple[str, str, str, str]  # (axis, champion, slot, kind)

# key -> (fragments named by the quote AND the slot text, removed claims).
_REWORDED: dict[Key, tuple[tuple[str, ...], tuple[str, ...]]] = {
    ("extendedduel", "Anivia", "P", "ENDURE"): (
        ("enters resurrection for 6 seconds and restores all of her health", "unable to act"),
        ("cc immunity",),
    ),
    ("extendedduel", "Olaf", "E", "RAMP"): (
        ("dealing true damage", "cooldown by 1 second"),
        ("bypasses all armor and shields",),
    ),
    ("extendedduel", "Pantheon", "P", "RESET"): (
        ("next basic ability consumes the stacks to become empowered with an additional effect",),
        ("shield",),
    ),
    ("extendedduel", "Riven", "R", "RAMP"): (
        ("empowers her blade for 15 seconds", "75 bonus attack range", "range on broken wings and ki burst"),
        ("dash",),
    ),
    ("extendedduel", "Trundle", "W", "DUELHEAL"): (
        ("25% increased healing from all sources",),
        ("shielding",),
    ),
    ("extendedduel", "Tryndamere", "R", "ENDURE"): (
        ("fury and a minimum health threshold for 5 seconds",),
        ("invulnerab", "cannot be reduced below 1 hp"),
    ),
    ("extendedduel", "Urgot", "W", "RAMP"): (
        ("equips his machine gun for 4 seconds", "fixed 3.0 attack speed", "prioritizing marked enemy champions"),
        ("shield", "current hp"),
    ),
    ("extendedduel", "Warwick", "E", "ENDURE"): (
        ("damage reduction for up to 2.5 seconds",),
        ("healing",),
    ),
    ("extendedduel", "Xayah", "W", "RAMP"): (
        ("bonus attack speed", "fire an additional smaller feather"),
        ("healing", "sustain"),
    ),
    ("extendedduel", "XinZhao", "E", "RAMP"): (
        ("bonus attack speed for 5 seconds",),
        ("for 3 seconds",),
    ),
    ("mobility", "Ornn", "W", "DASH"): (
        ("over 0.75 seconds", "displacement immunity", "magic damage every 0.15 seconds", "brittle for 3 seconds"),
        ("unstoppab",),
    ),
    ("mobility", "Vi", "R", "DASH"): (
        ("singles out the target enemy champion, dashing with displacement immunity towards them and revealing them",),
        ("unstoppab",),
    ),
    ("mobility", "Volibear", "R", "LEAP"): (
        ("displacement immunity",),
        ("crowd control immunity",),
    ),
    ("scaling", "Evelynn", "R", "FORM_SPIKE"): (
        ("empowered to deal 240% damage against enemies below 30% of their maximum health", "blinks 700 units"),
        ("reset", "doubled damage"),
    ),
    ("scaling", "MasterYi", "R", "FORM_SPIKE"): (
        ("ghosting, bonus attack speed, bonus movement speed, slow immunity, and cripple immunity",),
        ("cc immunity", "kill-reset", "unstoppable"),
    ),
    ("threatrange", "Tryndamere", "R", "SUSTAINED"): (
        ("undying rage", "fury and a minimum health threshold for 5 seconds"),
        ("invulnerab", "endless rage"),
    ),
    ("threatrange", "Vi", "R", "CC"): (
        ("dashing with displacement immunity towards them",),
        ("unstoppab",),
    ),
    ("threatrange", "Viego", "Q", "SUSTAINED"): (
        ("viego stabs in a line",),
        ("dash",),
    ),
    ("threatrange", "Kennen", "E", "BURST"): (
        ("100% bonus movement speed", "he passes through"),
        ("dash",),
    ),
    ("threatrange", "Khazix", "P", "BURST"): (
        ("whenever the enemy loses sight of him",),
        ("stealth",),
    ),
    ("threatrange", "Skarner", "R", "CC"): (
        ("suppress", "40% bonus movement speed"),
        ("dash",),
    ),
    ("threatrange", "Briar", "E", "CC"): (
        ("chilling scream", "knocked back 575 units"),
        ("chompski", "headbutt", "dash"),
    ),
    ("waveclear", "Kennen", "E", "MULTI_HIT"): (
        ("into lightning for 2 seconds", "he passes through"),
        ("dash",),
    ),
}


def _patch() -> str:
    return (_DS_DATA / "current.txt").read_text(encoding="utf-8").strip()


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _slot_text(kit: Mapping[str, Any], slot: str) -> str:
    """effects_descriptions + name of every form of the slot, lower-cased.
    ``notes`` is deliberately not read."""
    parts: list[str] = []
    for form in kit.get(slot) or []:
        for key in ("effects_descriptions", "name"):
            parts.append(str(form.get(key) or ""))
    return " ".join(parts).lower()


def _row_slot(entry: Mapping[str, Any]) -> Any:
    return entry.get("source") or entry.get("spell")


def problems(
    table: Mapping[Key, tuple[Sequence[str], Sequence[str]]],
    rows: Mapping[str, Sequence[Mapping[str, Any]]],
    abilities: Mapping[str, Any],
) -> list[str]:
    """Every way a table row fails: not exactly one matching registry row, a
    fragment missing from the quote or the slot text, a removed claim still
    in the quote."""
    out: list[str] = []
    for key, (fragments, removed) in table.items():
        axis, champ, slot, kind = key
        hits = [
            e
            for e in rows.get(axis, [])
            if e.get("champion") == champ and _row_slot(e) == slot and e.get("kind") == kind
        ]
        if len(hits) != 1:
            out.append(f"{key}: {len(hits)} matching rows")
            continue
        quote = str(hits[0].get("source_quote") or "").lower()
        text = _slot_text(abilities.get(champ, {}), slot)
        for frag in fragments:
            if frag.lower() not in quote:
                out.append(f"{key}: quote lacks {frag!r}")
            if frag.lower() not in text:
                out.append(f"{key}: slot text lacks {frag!r}")
        for gone in removed:
            if gone.lower() in quote:
                out.append(f"{key}: quote still claims {gone!r}")
    return out


class TestRewordedQuotes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.abilities = _load(_DS_DATA / _patch() / "champion_abilities.json")["data"]
        axes = sorted({k[0] for k in _REWORDED})
        cls.rows = {a: _load(_DS_DIR / f"{a}_registry_notes.json")["entries"] for a in axes}

    def test_table_size(self) -> None:
        self.assertEqual(len(_REWORDED), 23)

    def test_every_reworded_quote_matches_its_slot(self) -> None:
        self.assertEqual(problems(_REWORDED, self.rows, self.abilities), [])

    def test_every_entry_names_a_fragment_and_a_removed_claim(self) -> None:
        for key, (fragments, removed) in _REWORDED.items():
            with self.subTest(key=key):
                self.assertTrue(fragments)
                self.assertTrue(removed)


class TestGuardOnPlantedRows(unittest.TestCase):
    """The guard must fail each defect shape, so a clean run is real."""

    _KIT = {
        "Vi": {
            "R": [
                {
                    "name": "Cease and Desist",
                    "effects_descriptions": "['dashing with displacement immunity']",
                    "notes": "unstoppable in older patches",
                }
            ],
            "E": [{"name": "Relentless Force", "effects_descriptions": "['displacement immunity']"}],
        }
    }
    _KEY: Key = ("mobility", "Vi", "R", "DASH")
    _TABLE = {_KEY: (("displacement immunity",), ("unstoppab",))}

    def _rows(self, *entries: Mapping[str, Any]) -> dict[str, list[Mapping[str, Any]]]:
        return {"mobility": list(entries)}

    def _row(self, quote: str, **over: Any) -> dict[str, Any]:
        row: dict[str, Any] = {"champion": "Vi", "spell": "R", "kind": "DASH", "source_quote": quote}
        row.update(over)
        return row

    def test_good_row_passes(self) -> None:
        rows = self._rows(self._row("Vi dashes with Displacement Immunity"))
        self.assertEqual(problems(self._TABLE, rows, self._KIT), [])

    def test_missing_fragment_fails(self) -> None:
        rows = self._rows(self._row("Vi dashes towards them"))
        self.assertEqual(len(problems(self._TABLE, rows, self._KIT)), 1)

    def test_removed_claim_back_fails(self) -> None:
        rows = self._rows(self._row("Vi dashes with displacement immunity, Unstoppable"))
        self.assertEqual(len(problems(self._TABLE, rows, self._KIT)), 1)

    def test_fragment_only_in_notes_fails(self) -> None:
        table = {self._KEY: (("unstoppable",), ("cc immunity",))}
        rows = self._rows(self._row("Vi is unstoppable"))
        self.assertEqual(problems(table, rows, self._KIT), [f"{self._KEY}: slot text lacks 'unstoppable'"])

    def test_fragment_of_another_slot_fails(self) -> None:
        table = {self._KEY: (("relentless force",), ("cc immunity",))}
        rows = self._rows(self._row("Relentless Force"))
        self.assertEqual(len(problems(table, rows, self._KIT)), 1)

    def test_wrong_kind_or_duplicate_row_fails(self) -> None:
        self.assertEqual(
            problems(self._TABLE, self._rows(self._row("displacement immunity", kind="LEAP")), self._KIT),
            [f"{self._KEY}: 0 matching rows"],
        )
        dup = self._row("displacement immunity")
        self.assertEqual(
            problems(self._TABLE, self._rows(dup, dict(dup)), self._KIT),
            [f"{self._KEY}: 2 matching rows"],
        )

    def test_source_key_rows_are_read(self) -> None:
        row = {"champion": "Vi", "source": "R", "kind": "DASH", "source_quote": "displacement immunity"}
        self.assertEqual(problems(self._TABLE, self._rows(row), self._KIT), [])


if __name__ == "__main__":
    unittest.main()
