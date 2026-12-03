"""S144-D-455..459 - the anti-tank axis prose and seeds agree with the shipped kit.

WHY. ``agents/daemon_slayer/antitank.py`` names concrete abilities in three
places a reader takes as fact: the module docstring's two-kind sentence and
P3.2 slope sentence, and the ``_ANTITANK_KIND_WEIGHT`` comment's per-kind
example lists. Measured against the shipped 16.22.1
``champion_abilities.json`` and the live registry, five claims were wrong:

* S144-D-455: "Vi W / Yorick E / Sion E deal %max-HP AND reduce armor" - Sion
  E (Roar of the Slayer) deals flat magic damage and holds ONE row (SHRED);
  his %max-HP rows are P and W. The same slip sat in the dedupe comment of
  ``tools/ds_antitank_build.py`` (the builder that wrote the registry).
* S144-D-456: "the per-row slope is a deliberately conservative 0.0004" - the
  Gwen P row carries ``ap_ratio=0.0005`` (the item-315 seed).
* S144-D-457: "true %max-HP ignores resists entirely - Vayne W ..., Kog'Maw
  W, Gwen passive, Fiora passive, Varus W, Camille W" - only Vayne W and
  Fiora P are TRUE damage; Kog'Maw W, Gwen P and Varus W are MAGIC and Camille
  W is PHYSICAL.
* S144-D-458: the CURRENT_HP / PERCENT_PEN examples "Viego passive",
  "Mordekaiser passive" and "Nilah passive" name slots that hold no such row
  (Viego P / Mordekaiser P / Nilah P state no current-health damage and no
  penetration); the rows are Viego Q, Mordekaiser E and Nilah Q.
* S144-D-459: the R17 / R39 ramp seeds and the P3.2 per-100 seeds were pinned
  only against a hand-copied 16.12.1 table (``test_antitank_ramp_r17.py``);
  nothing re-read the SHIPPED kit, so a patch that moved an endpoint or dropped
  a ratio term would leave the registry silently stale.

Every check below re-reads the current patch (``data/daemon_slayer/current.txt``)
and the live registry; no ability name, number or damage type is copied here
except the docstring / comment text under test.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from agents.daemon_slayer import antitank
from agents.daemon_slayer.antitank import _ANTITANK_REGISTRY
import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PATCH_ROOT = _REPO_ROOT / "data" / "daemon_slayer"
_SRC = Path(antitank.__file__).read_text(encoding="utf-8")

_SLOT = r"(P|Q|W|E|R|passive)\b"


def _patch_dir() -> Path:
    return _PATCH_ROOT / (_PATCH_ROOT / "current.txt").read_text(encoding="utf-8").strip()


def _abilities() -> dict:
    raw = (_patch_dir() / "champion_abilities.json").read_text(encoding="utf-8")
    return json.loads(raw)["data"]


def _roster() -> dict[str, str]:
    """Display name AND DDragon id -> DDragon id, from the shipped patch roster.

    Stripping letters cannot reach every id ("Wukong" is MonkeyKing, "Kai'Sa" is
    Kaisa, "Nunu & Willump" is Nunu), so names map through the roster table.
    """
    raw = json.loads((_patch_dir() / "champions.json").read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for entry in raw["data"].values():
        out[entry["name"]] = entry["id"]
        out[entry["id"]] = entry["id"]
    return out


_ROSTER = _roster()
# "<Champion> <slot>" or "<Champion> passive"; the champion is any roster display
# name or id, longest first so "Nunu & Willump" wins over "Nunu".
_TOKEN = re.compile(
    r"(?<![A-Za-z'.])("
    + "|".join(re.escape(n) for n in sorted(_ROSTER, key=len, reverse=True))
    + r") "
    + _SLOT
)
# Any capitalised word before a slot letter: a name the roster cannot resolve
# must fail loudly, never drop out of the parsed set.
_LOOSE = re.compile(r"(?<![A-Za-z'.])([A-Z][A-Za-z']+) " + _SLOT)


def _raw_tokens(text: str) -> list[tuple[str, str]]:
    flat = " ".join(text.split())
    hits = list(_TOKEN.finditer(flat))
    spans = [(m.start(), m.end()) for m in hits]
    for loose in _LOOSE.finditer(flat):
        if not any(a <= loose.start() and loose.end() <= b for a, b in spans):
            raise AssertionError(f"unresolved champion name {loose.group(1)!r} in {flat!r}")
    return [(_ROSTER[m.group(1)], m.group(2)) for m in hits]


def _tokens(text: str) -> list[tuple[str, str]]:
    return [(cid, "P" if slot == "passive" else slot) for cid, slot in _raw_tokens(text)]


def _slot_text(kit: dict, champ: str, slot: str) -> str:
    parts = []
    for form in kit.get(champ, {}).get(slot, []):
        parts.extend(form.get("effects_descriptions") or [])
        parts.append(json.dumps(form.get("damage_blocks") or []))
    return " ".join(parts)


def _kinds(champ: str, slot: str) -> set[str]:
    return {e.kind for e in _ANTITANK_REGISTRY.get(champ, ()) if e.source == slot}


def _fmt(value: float) -> str:
    return f"{value:g}"


def _num(value: float) -> str:
    """Regex for ``value`` as the kit may print it: "4", "4.0", "2.5", "2.50"."""
    text = _fmt(value)
    tail = "0*" if "." in text else r"(?:\.0+)?"
    return rf"(?<![\d.]){re.escape(text)}{tail}(?![\d.]*\d)"


def _ramp_pattern(lo: float, hi: float, pool: str) -> str:
    # The gap after "(based on ... level)" runs to the end of the sentence; a
    # decimal point between two digits ("0.5 per 100 AP") is not a sentence end.
    return (
        rf"{_num(lo)}% (?::|/)[^()]*?{_num(hi)}% "
        rf"\(based on [^)]*level\)(?:[^.]|(?<=\d)\.(?=\d))*?{pool}"
    )


def _kind_weight_sections(src: str = _SRC) -> dict[str, str]:
    markers = ("# Anti-tank-kind -> weight.", "_ANTITANK_KIND_WEIGHT: dict")
    for marker in markers:
        if marker not in src:
            raise AssertionError(f"kind-weight comment marker {marker!r} not found in antitank.py")
    block = src[src.index(markers[0]):src.index(markers[1])]
    heads = list(re.finditer(r"#\s+[\d.]+ (MAX_HP|SHRED|CURRENT_HP|PERCENT_PEN)\s+-", block))
    if not heads:
        raise AssertionError("kind-weight comment has no MAX_HP / SHRED / CURRENT_HP / PERCENT_PEN kind sections")
    sections = {}
    for i, head in enumerate(heads):
        stop = heads[i + 1].start() if i + 1 < len(heads) else len(block)
        sections[head.group(1)] = re.sub(r"\s*#\s*", " ", block[head.end():stop])
    return sections


class TestDocstringTwoKindSlots(unittest.TestCase):
    """S144-D-455."""

    def test_two_kind_examples_are_exactly_the_registry_two_row_slots(self) -> None:
        doc = " ".join(antitank.__doc__.split())
        match = re.search(r"A single ability can carry two kinds \((.*?)\), so", doc)
        self.assertIsNotNone(match, "two-kind sentence not found")
        named = set(_tokens(match.group(1)))
        two_row = {
            (champ, e.source)
            for champ, rows in _ANTITANK_REGISTRY.items()
            for e in rows
            if sum(1 for r in rows if r.source == e.source) > 1
        }
        self.assertTrue(two_row, "registry has no two-row slot: the guard would be vacuous")
        self.assertEqual(named, two_row)

    def test_builder_dedupe_comment_names_the_same_slots(self) -> None:
        src = (_REPO_ROOT / "tools" / "ds_antitank_build.py").read_text(encoding="utf-8")
        flat = re.sub(r"\n\s*#\s*", " ", src)
        match = re.search(r"can carry two genuine anti-tank mechanisms \((.*?)\), so", flat)
        self.assertIsNotNone(match, "builder dedupe comment not found")
        named = set(_tokens(match.group(1)))
        two_row = {
            (champ, e.source)
            for champ, rows in _ANTITANK_REGISTRY.items()
            for e in rows
            if sum(1 for r in rows if r.source == e.source) > 1
        }
        self.assertEqual(named, two_row)


class TestDocstringSlopes(unittest.TestCase):
    """S144-D-456."""

    def test_every_registry_slope_is_stated(self) -> None:
        doc = " ".join(antitank.__doc__.split())
        slopes = {
            r for rows in _ANTITANK_REGISTRY.values() for e in rows for r in (e.ap_ratio, e.ad_ratio) if r
        }
        self.assertTrue(slopes)
        for slope in sorted(slopes):
            with self.subTest(slope=slope):
                self.assertTrue(_fmt(slope) in doc, f"slope {_fmt(slope)} is not stated in the module docstring")

    def test_p32_seed_lists_are_the_registry_ratio_rows(self) -> None:
        doc = " ".join(antitank.__doc__.split())
        ap = re.search(r"AP rows (.*?), bonus-AD rows", doc)
        ad = re.search(r"bonus-AD rows (.*?) \(the first real", doc)
        self.assertIsNotNone(ap)
        self.assertIsNotNone(ad)
        reg_ap = {(c, e.source) for c, rows in _ANTITANK_REGISTRY.items() for e in rows if e.ap_ratio}
        reg_ad = {(c, e.source) for c, rows in _ANTITANK_REGISTRY.items() for e in rows if e.ad_ratio}
        self.assertEqual(set(_tokens(ap.group(1))), reg_ap)
        self.assertEqual(set(_tokens(ad.group(1))), reg_ad)


class TestKindWeightExamples(unittest.TestCase):
    """S144-D-457 / S144-D-458."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.kit = _abilities()

    @property
    def sections(self) -> dict[str, str]:
        return _kind_weight_sections()

    def test_all_four_kinds_have_a_comment_section(self) -> None:
        self.assertEqual(set(self.sections), {"MAX_HP", "SHRED", "CURRENT_HP", "PERCENT_PEN"})

    def test_every_example_is_a_registered_row_of_that_kind(self) -> None:
        for kind, text in self.sections.items():
            names = _tokens(text)
            with self.subTest(kind=kind):
                self.assertTrue(names, f"{kind}: no example parsed - the guard would be vacuous")
            for champ, slot in names:
                with self.subTest(kind=kind, example=f"{champ} {slot}"):
                    self.assertIn(champ, _ANTITANK_REGISTRY, "not a registered champion")
                    self.assertIn(kind, _kinds(champ, slot))

    def test_examples_called_true_damage_are_true_in_the_kit(self) -> None:
        text = self.sections["MAX_HP"]
        match = re.search(r"only the TRUE ones \((.*?)\)", text)
        self.assertIsNotNone(match, "MAX_HP comment no longer scopes the ignores-resists claim")
        named = _tokens(match.group(1))
        self.assertTrue(named)
        for champ, slot in named:
            with self.subTest(example=f"{champ} {slot}"):
                types = {f.get("damage_type") for f in self.kit[champ][slot]}
                self.assertEqual(types, {"TRUE"})
        others = [t for t in _tokens(text) if t not in named]
        for champ, slot in others:
            with self.subTest(not_true=f"{champ} {slot}"):
                types = {f.get("damage_type") for f in self.kit[champ][slot]}
                self.assertNotIn("TRUE", types, "a TRUE example missing from the TRUE list")

    def test_no_example_says_passive_for_a_non_p_row(self) -> None:
        for kind, text in self.sections.items():
            for champ, slot in _raw_tokens(text):
                if slot != "passive":
                    continue
                with self.subTest(kind=kind, example=champ):
                    self.assertIn(kind, _kinds(champ, "P"))


class TestSeedsAgainstShippedKit(unittest.TestCase):
    """S144-D-459."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.kit = _abilities()

    def _ramp_rows(self):
        for champ, rows in _ANTITANK_REGISTRY.items():
            for e in rows:
                if e.ramp_hi:
                    yield champ, e, e.ramp_lo, e.ramp_hi, "maximum health"
                if e.current_hp_ramp_hi:
                    yield champ, e, e.current_hp_ramp_lo, e.current_hp_ramp_hi, "current health"

    def test_ramp_rows_exist(self) -> None:
        self.assertGreaterEqual(len(list(self._ramp_rows())), 2)

    def test_every_ramp_endpoint_is_in_the_slot_text(self) -> None:
        for champ, e, lo, hi, pool in self._ramp_rows():
            with self.subTest(row=f"{champ} {e.source}"):
                text = _slot_text(self.kit, champ, e.source)
                self.assertRegex(text, _ramp_pattern(lo, hi, pool))

    def test_every_ratio_row_states_its_per_100_term(self) -> None:
        rows = [
            (c, e) for c, rs in _ANTITANK_REGISTRY.items() for e in rs if e.ap_ratio or e.ad_ratio
        ]
        self.assertTrue(rows)
        for champ, e in rows:
            text = _slot_text(self.kit, champ, e.source)
            if e.ap_ratio:
                with self.subTest(row=f"{champ} {e.source} AP"):
                    self.assertIn("per 100 AP", text)
            if e.ad_ratio:
                with self.subTest(row=f"{champ} {e.source} bonus AD"):
                    self.assertIn("per 100 bonus AD", text)


class TestParserSelfChecks(unittest.TestCase):
    def test_tokens_normalise_display_names(self) -> None:
        self.assertEqual(
            _tokens("Dr. Mundo Q, Kog'Maw W, K'Sante R and Rell passive"),
            [("DrMundo", "Q"), ("KogMaw", "W"), ("KSante", "R"), ("Rell", "P")],
        )

    def test_tokens_join_a_wrapped_slot(self) -> None:
        self.assertEqual(_tokens("Yorick E / Sion\n    E deal"), [("Yorick", "E"), ("Sion", "E")])

    def test_wrong_slot_example_is_caught(self) -> None:
        self.assertNotIn("PERCENT_PEN", _kinds("Mordekaiser", "P"))
        self.assertIn("PERCENT_PEN", _kinds("Mordekaiser", "E"))


class TestHardeningSelfChecksS144D460(unittest.TestCase):
    """S144-D-460 - planted text for each parser gap the s144d945 verifier named."""

    def test_ramp_gap_crosses_a_decimal_point(self) -> None:
        text = (
            "Deals 2% / 4% (based on level) plus 0.5 per 100 AP of the target's "
            "maximum health as magic damage."
        )
        self.assertRegex(text, _ramp_pattern(2, 4, "maximum health"))

    def test_ramp_gap_still_stops_at_a_sentence_end(self) -> None:
        text = "Deals 2% / 4% (based on level). Other text about maximum health."
        self.assertNotRegex(text, _ramp_pattern(2, 4, "maximum health"))

    def test_display_names_map_through_the_roster(self) -> None:
        self.assertEqual(
            _tokens("Wukong E, Nunu & Willump Q, Tahm Kench W, Kai'Sa passive and Jarvan IV R"),
            [("MonkeyKing", "E"), ("Nunu", "Q"), ("TahmKench", "W"), ("Kaisa", "P"), ("JarvanIV", "R")],
        )

    def test_unresolved_name_fails_instead_of_vanishing(self) -> None:
        with pytest.raises(AssertionError, match="Notachamp"):
            _tokens("Vayne W and Notachamp Q")

    def test_endpoint_accepts_trailing_zero_decimals(self) -> None:
        self.assertRegex("4.0% / 6% (based on level) of maximum health", _ramp_pattern(4, 6, "maximum health"))
        self.assertRegex("2.50% / 6% (based on level) of maximum health", _ramp_pattern(2.5, 6, "maximum health"))

    def test_endpoint_does_not_accept_a_different_number(self) -> None:
        for text in (
            "14% / 6% (based on level) of maximum health",
            "4.5% / 6% (based on level) of maximum health",
            "4% / 16% (based on level) of maximum health",
        ):
            with self.subTest(text=text):
                self.assertNotRegex(text, _ramp_pattern(4, 6, "maximum health"))

    def test_missing_comment_header_is_an_assertion(self) -> None:
        with pytest.raises(AssertionError, match="not found"):
            _kind_weight_sections(_SRC.replace("# Anti-tank-kind -> weight.", "# renamed"))

    def test_missing_kind_sections_is_an_assertion(self) -> None:
        start = _SRC.index("# Anti-tank-kind -> weight.")
        end = _SRC.index("_ANTITANK_KIND_WEIGHT: dict")
        planted = _SRC[:start] + "# Anti-tank-kind -> weight.\n" + _SRC[end:]
        with pytest.raises(AssertionError, match="kind sections"):
            _kind_weight_sections(planted)


if __name__ == "__main__":
    unittest.main()
