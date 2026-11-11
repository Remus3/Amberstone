"""S144-D-453 - a DS sidecar quote that labels a combo form ("QW Severing
Bolt", "Grim Visage (EQ form)") must use the label the kit gives that form.

WHY. Hwei's kit names each of his nine combo spells by a two-key label in
its own text ("Active - QW: Hwei calls upon a lightning bolt ..."). The
S144-D-428 guard checks only the ability name a quote OPENS on, so a wrong
label or a wrong name later in a quote went unchecked. Measured on the
16.22.1 sidecars, the threatrange Q / W / E rows paired seven of their nine
labels with the wrong form (QW "Gaze of the Abyss", an E form; QE "Severing
Bolt", which is QW; WQ / WW swapped; EQ "Crushing Maw", which is EE; EW
"Grim Visage", which is EQ; EE "Molten Fissure", a Q form), and the
waveclear E row named "EQ Currents Edge spinning blades", which is no Hwei
ability. Each quote is reworded to the kit pairing. No row's kind or band
rests on the mislabel: threatrange Q ARTILLERY rests on Severing Bolt, which
stays a Q form; waveclear E MULTI_HIT now rests on EE Crushing Maw, which
damages every enemy in its area. Text only, no registry change (Tier-1, no
ENGINE_VERSION bump).

Same batch, fixed table (the S144-D-448 ``problems`` check): mobility Vi Q
said "Enemies she hits are knocked back"; the kit says she stops on the
first enemy champion and knocks THAT champion back, and pulls every
non-champion hit towards her. And threatrange Hwei W called Stirring Lights
"melee empowered autos"; the kit says it empowers his next 3 basic attacks
or ability hits (Hwei is ranged).

THE DETECTOR. A champion is in scope when its kit text carries
"Active - XY:" labels; the label -> form-name map is read from that text,
never typed here. In every sidecar quote for such a champion, each upper-case
two-key label must either (a) follow "<form name> (" and match that form,
(b) be followed by a capitalised form name (optionally in parentheses) and
match it, or (c) be followed by a lower-case word or nothing ("EQ form",
"secondary to EQ per the rule"), which names no form.

MEASURED 2026-11-10 (patch 16.22.1, ENGINE 1.291.0).

LIMITS: only two-key labels in upper case are read, and only for champions
whose kit text carries such labels (Hwei alone in 16.22.1); a wrong form
NAME used without a label is not caught (S144-D-428 catches it only when it
opens the quote).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Any, Mapping, Sequence

from agents.daemon_slayer.tests.test_registry_notes_quote_rewordings_s144d448 import (
    _DS_DATA,
    _DS_DIR,
    Key,
    _load,
    _patch,
    _row_slot,
    _slot_text,
    problems,
)

_KIT_LABEL = re.compile(r"^\s*active - ([qwer]{2}(?:\s*,\s*[qwer]{2})*)\s*:", re.IGNORECASE)
_QUOTE_LABEL = re.compile(r"\b([QWER]{2})\b")


def combo_labels(kit: Mapping[str, Any]) -> dict[str, str]:
    """label (upper case) -> form name (lower case), from the kit text."""
    out: dict[str, str] = {}
    for forms in kit.values():
        for form in forms if isinstance(forms, list) else []:
            for line in form.get("effects_descriptions") or []:
                m = _KIT_LABEL.match(str(line))
                if m:
                    for label in re.split(r"\s*,\s*", m.group(1)):
                        out[label.upper()] = str(form.get("name") or "").lower()
    return out


def _form_names(kit: Mapping[str, Any]) -> list[str]:
    names = {
        str(form.get("name") or "").lower()
        for forms in kit.values()
        for form in (forms if isinstance(forms, list) else [])
    }
    return sorted((n for n in names if n), key=len, reverse=True)


def label_problems(
    rows: Mapping[str, Sequence[Mapping[str, Any]]],
    abilities: Mapping[str, Any],
) -> list[str]:
    """Every combo label in a quote that is not paired with its kit form."""
    out: list[str] = []
    for axis, entries in sorted(rows.items()):
        for e in entries:
            champ = str(e.get("champion") or "")
            kit = abilities.get(champ) or {}
            labels = combo_labels(kit)
            if not labels:
                continue
            names = _form_names(kit)
            quote = str(e.get("source_quote") or "")
            low = quote.lower()
            where = f"{axis} {champ} {_row_slot(e)}"
            for m in _QUOTE_LABEL.finditer(quote):
                label = m.group(1)
                want = labels.get(label)
                if want is None:
                    out.append(f"{where}: {label} is not a kit label")
                    continue
                before = low[: m.start()]
                if before.endswith("("):
                    head = before[:-1].rstrip()
                    got = next((n for n in names if head.endswith(n)), None)
                else:
                    rest = quote[m.end() :].lstrip(" :-(")
                    if not rest[:1].isupper():
                        continue
                    got = next((n for n in names if rest.lower().startswith(n)), None)
                if got is None:
                    out.append(f"{where}: {label} names no {champ} form")
                elif got != want:
                    out.append(f"{where}: {label} paired with {got!r}, kit says {want!r}")
    return out


# key -> (fragments named by the quote AND the slot text, removed claims).
_REWORDED: dict[Key, tuple[tuple[str, ...], tuple[str, ...]]] = {
    ("mobility", "Vi", "Q", "DASH"): (
        (
            "dashes in the target direction to deal physical damage to enemies within her path",
            "pull all non-champions hit towards her",
            "she stops upon hitting an enemy champion, knocking them back",
        ),
        ("enemies she hits are knocked back", "vault shattering punch"),
    ),
    ("threatrange", "Hwei", "W", "POKE"): (
        ("pool of reflection", "empower his next 3 basic attacks or ability hits"),
        ("melee",),
    ),
    ("waveclear", "Hwei", "E", "MULTI_HIT"): (
        ("crushing maw", "dealing magic damage to enemies in the area"),
        ("currents edge", "spinning blades"),
    ),
}


def _all_rows() -> dict[str, list[Mapping[str, Any]]]:
    return {
        p.name.split("_registry_notes")[0]: _load(p)["entries"]
        for p in sorted(Path(_DS_DIR).glob("*_registry_notes.json"))
    }


class TestComboLabelsS144d453(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.abilities = _load(_DS_DATA / _patch() / "champion_abilities.json")["data"]
        cls.rows = _all_rows()

    def test_all_eleven_sidecars_are_read(self) -> None:
        self.assertEqual(len(self.rows), 11)

    def test_hwei_kit_carries_the_nine_combo_labels(self) -> None:
        """Anchor: an empty map would make the detector pass vacuously."""
        labels = combo_labels(self.abilities["Hwei"])
        for label in ("QQ", "QW", "QE", "WQ", "WW", "WE", "EQ", "EW", "EE"):
            with self.subTest(label=label):
                self.assertIn(label, labels)
        self.assertEqual(labels["QW"], "severing bolt")
        self.assertEqual(labels["EE"], "crushing maw")

    def test_some_quotes_are_in_scope(self) -> None:
        n = sum(
            1
            for entries in self.rows.values()
            for e in entries
            if combo_labels(self.abilities.get(e.get("champion"), {}))
            and _QUOTE_LABEL.search(str(e.get("source_quote") or ""))
        )
        self.assertGreaterEqual(n, 8)

    def test_every_combo_label_matches_its_kit_form(self) -> None:
        self.assertEqual(label_problems(self.rows, self.abilities), [])

    def test_reworded_quotes_match_their_slot(self) -> None:
        self.assertEqual(problems(_REWORDED, self.rows, self.abilities), [])

    def test_every_removed_claim_is_absent_from_the_slot_text(self) -> None:
        for (axis, champ, slot, kind), (_, removed) in _REWORDED.items():
            text = _slot_text(self.abilities.get(champ, {}), slot)
            for gone in removed:
                with self.subTest(key=(axis, champ, slot, kind), gone=gone):
                    self.assertNotIn(gone, text)


class TestDetectorOnPlantedRows(unittest.TestCase):
    """Each defect shape must be caught, so a clean run is real."""

    _KIT = {
        "Hwei": {
            "Q": [
                {"name": "Subject: Disaster", "effects_descriptions": ["Active: mood."]},
                {"name": "Severing Bolt", "effects_descriptions": ["Active - QW: a bolt."]},
                {"name": "Molten Fissure", "effects_descriptions": ["Active - QE: a path."]},
            ],
            "E": [{"name": "Grim Visage", "effects_descriptions": ["Active - EQ: a grin."]}],
            "R": [{"name": "Wash Brush", "effects_descriptions": ["Active - QR, WR, ER: exit."]}],
        },
        "Vi": {"Q": [{"name": "Vault Breaker", "effects_descriptions": ["Active: charge."]}]},
    }

    def _check(self, quote: str, champ: str = "Hwei") -> list[str]:
        row = {"champion": champ, "source": "Q", "source_quote": quote}
        return label_problems({"threatrange": [row]}, self._KIT)

    def test_labels_read_from_kit_text(self) -> None:
        self.assertEqual(
            combo_labels(self._KIT["Hwei"]),
            {
                "QW": "severing bolt",
                "QE": "molten fissure",
                "EQ": "grim visage",
                "QR": "wash brush",
                "WR": "wash brush",
                "ER": "wash brush",
            },
        )

    def test_good_pairings_pass(self) -> None:
        self.assertEqual(self._check("QW Severing Bolt ~1350; QE Molten Fissure path"), [])
        self.assertEqual(self._check("Grim Visage (EQ form): fear"), [])
        self.assertEqual(self._check("Active - QW (Severing Bolt): a bolt"), [])
        self.assertEqual(self._check("EQ form (FEAR) is secondary"), [])
        self.assertEqual(self._check("secondary to EQ per the rule"), [])

    def test_wrong_label_after_is_caught(self) -> None:
        self.assertEqual(len(self._check("QE Severing Bolt ~1350")), 1)

    def test_wrong_label_before_is_caught(self) -> None:
        self.assertEqual(len(self._check("Molten Fissure (QW) path")), 1)

    def test_other_slot_form_is_caught(self) -> None:
        self.assertEqual(len(self._check("QW Grim Visage")), 1)

    def test_unknown_name_is_caught(self) -> None:
        self.assertEqual(len(self._check("EQ Currents Edge spinning blades")), 1)

    def test_label_not_in_kit_is_caught(self) -> None:
        self.assertEqual(len(self._check("WW Pool")), 1)

    def test_champion_without_labels_is_out_of_scope(self) -> None:
        self.assertEqual(self._check("QW anything", champ="Vi"), [])


if __name__ == "__main__":
    unittest.main()
