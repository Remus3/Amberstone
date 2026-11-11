"""S144-D-461..465 - axis-module comment examples name rows the registry holds.

WHY. The zone-control, ally-amp and mobility modules each carry a comment
above their kind-weight table (or a tunable) that lists example abilities per
kind, and the zone-control / ally-amp docstrings list example high and zero
scorers. A reader takes each "<Champion> <slot>" example as the row that
kind credits. Measured against the live registries at ENGINE 1.291.0:

* S144-D-461 (zonecontrol ``_ZONECONTROL_KIND_WEIGHT`` comment): FIELD named
  Brand W (no Brand row) and Ziggs E (a TRAP row); SUMMON named Elise spiders
  (no Elise row) and Yorick ghouls (no Yorick P row); DISPLACE named Poppy R
  (Poppy holds only a W FIELD row) and Singed E (no Singed E row).
* S144-D-462 (zonecontrol docstring): Yasuo was listed among champions who
  "control no ground at all", but Yasuo W holds a TERRAIN row.
* S144-D-463 (allyamp ``_ALLYAMP_KIND_WEIGHT`` comment): PROTECT named Tahm
  Kench W (only R is a row); SHIELD named Rakan W and a Sona shield (Rakan's
  shield row is E, Sona holds none); HEAL named Sona Q, Nami Q and Seraphine W
  (a STEROID row, no row, a SHIELD row); STEROID named Sona E (a HASTE row);
  HASTE named Janna Q, Yuumi, Karma E and Milio P (no row, a STEROID row, a
  SHIELD row, a STEROID row).
* S144-D-464 (mobility): "MissFortune Strut" named no slot, so nothing could
  check it; it is the W row.
* S144-D-465: this guard. Every example must name a slot, and every
  (champion, slot) must hold a row of the kind it is listed under.

Names map through the shipped patch ``champions.json`` (display name and id),
so "Tahm Kench" and "Jarvan IV" resolve; nothing is copied from the registry.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from agents.daemon_slayer import allyamp, mobility, zonecontrol

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PATCH_ROOT = _REPO_ROOT / "data" / "daemon_slayer"

_SLOTS = r"(?:P|Q|W|E|R|BASE)(?:\+(?:P|Q|W|E|R))*"


def _roster() -> dict[str, str]:
    patch = (_PATCH_ROOT / "current.txt").read_text(encoding="utf-8").strip()
    raw = json.loads((_PATCH_ROOT / patch / "champions.json").read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for entry in raw["data"].values():
        out[entry["name"]] = entry["id"]
        out[entry["id"]] = entry["id"]
    return out


_ROSTER = _roster()
_NAME = (
    r"(?<![A-Za-z'.])("
    + "|".join(re.escape(n) for n in sorted(_ROSTER, key=len, reverse=True))
    + r")(?![A-Za-z'])"
)
_NAME_RE = re.compile(_NAME)
_SLOT_AFTER = re.compile(r" (" + _SLOTS + r")(?![A-Za-z])")


def _flat(text: str) -> str:
    return " ".join(text.replace("#", " ").split())


def _examples(text: str) -> list[tuple[str, str]]:
    """Every roster name in ``text`` with its slot(s); a slot-less name fails."""
    flat = _flat(text)
    out: list[tuple[str, str]] = []
    for m in _NAME_RE.finditer(flat):
        slot = _SLOT_AFTER.match(flat, m.end())
        if not slot:
            raise AssertionError(f"example {m.group(1)!r} names no slot in {flat!r}")
        for s in slot.group(1).split("+"):
            out.append((_ROSTER[m.group(1)], s))
    return out


def _block(src: str, start: str, stop: str) -> str:
    for marker in (start, stop):
        if marker not in src:
            raise AssertionError(f"marker {marker!r} not found")
    return src[src.index(start):src.index(stop)]


def _kind_sections(block: str, kinds: tuple[str, ...]) -> dict[str, str]:
    heads = list(re.finditer(r"#\s+[\d.]+ (" + "|".join(kinds) + r")\s+-", block))
    if {h.group(1) for h in heads} != set(kinds):
        raise AssertionError(f"kind sections {[h.group(1) for h in heads]} != {kinds}")
    out = {}
    for i, head in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(block)
        out[head.group(1)] = block[head.end():end]
    return out


def _kinds_at(registry: dict, champ: str, slot: str, attr: str = "source") -> set[str]:
    return {e.kind for e in registry.get(champ, ()) if getattr(e, attr) == slot}


def _paren_names(text: str) -> list[str]:
    """Roster ids of every " / "-separated name in the parenthetical groups.

    A group item starting with "most" is prose; any other item must be a whole
    roster name, so a misspelt name fails instead of dropping out.
    """
    out = []
    for group in re.findall(r"\(([^()]*)\)", _flat(text)):
        if group == "or zero":
            continue
        for item in (part.strip() for part in group.split(" / ")):
            if item.startswith("most"):
                continue
            if item not in _ROSTER:
                raise AssertionError(f"{item!r} is not a roster name")
            out.append(_ROSTER[item])
    return out


def _high_low(src: str) -> tuple[list[str], list[str]]:
    doc = src.split('"""')[1]
    high = _block(doc, "A high score means", "a low score")
    found = re.search(r"a low score\s+\(or zero\)\s+means", doc)
    if not found:
        raise AssertionError("docstring has no 'a low score (or zero) means' clause")
    low = doc[found.start():doc.index("\n\n", found.start())]
    return _paren_names(high), _paren_names(low)


_ZC_SRC = Path(zonecontrol.__file__).read_text(encoding="utf-8")
_AA_SRC = Path(allyamp.__file__).read_text(encoding="utf-8")
_MOB_SRC = Path(mobility.__file__).read_text(encoding="utf-8")

_ZC_KINDS = ("TERRAIN", "FIELD", "TRAP", "SUMMON", "DISPLACE")
_AA_KINDS = ("PROTECT", "SHIELD", "HEAL", "STEROID", "HASTE")


def _mismatches(sections: dict[str, str], registry: dict) -> list[str]:
    bad = []
    for kind, text in sections.items():
        for champ, slot in _examples(text):
            if kind not in _kinds_at(registry, champ, slot):
                held = sorted(_kinds_at(registry, champ, slot)) or "no row"
                bad.append(f"{kind}: {champ} {slot} holds {held}")
    return bad


class ParserSelfChecks(unittest.TestCase):
    def test_slotless_example_fails(self):
        with self.assertRaises(AssertionError):
            _examples("# (Heimerdinger Q turrets / Elise spiders)")

    def test_display_names_and_joined_slots_resolve(self):
        self.assertEqual(
            _examples("# (Tahm\n#   Kench W+R / Jarvan IV R / Wukong R / Ornn BASE)"),
            [("TahmKench", "W"), ("TahmKench", "R"), ("JarvanIV", "R"),
             ("MonkeyKing", "R"), ("Ornn", "BASE")],
        )

    def test_wrong_kind_is_reported(self):
        planted = {"FIELD": "(Ziggs E minefield / Brand W)"}
        bad = _mismatches(planted, zonecontrol._ZONECONTROL_REGISTRY)
        self.assertEqual(len(bad), 2, bad)

    def test_paren_names_reject_unknown(self):
        with self.assertRaises(AssertionError):
            _paren_names("(Master Yi / Zedd / most assassins)")
        self.assertEqual(_paren_names("(Master Yi / Zed / most of the roster)"),
                         ["MasterYi", "Zed"])

    def test_missing_kind_section_fails(self):
        with self.assertRaises(AssertionError):
            _kind_sections("#   1.00 TERRAIN  - x", _ZC_KINDS)


class ZoneControlComment(unittest.TestCase):
    def sections(self) -> dict[str, str]:
        block = _block(_ZC_SRC, "# Control-kind -> weight.", "_ZONECONTROL_KIND_WEIGHT: dict")
        return _kind_sections(block, _ZC_KINDS)

    def test_every_example_holds_a_row_of_its_kind(self):
        self.assertEqual(_mismatches(self.sections(), zonecontrol._ZONECONTROL_REGISTRY), [])

    def test_every_kind_names_examples(self):
        for kind, text in self.sections().items():
            self.assertTrue(_examples(text), kind)

    def test_docstring_high_and_low_lists(self):
        high, low = _high_low(_ZC_SRC)
        self.assertGreaterEqual(len(high), 5)
        self.assertGreaterEqual(len(low), 3)
        for champ in high:
            self.assertTrue(champ in zonecontrol._ZONECONTROL_REGISTRY, champ)
        for champ in low:
            self.assertFalse(champ in zonecontrol._ZONECONTROL_REGISTRY, champ)


class AllyAmpComment(unittest.TestCase):
    def sections(self) -> dict[str, str]:
        block = _block(_AA_SRC, "# Amplification-kind -> weight.", "_ALLYAMP_KIND_WEIGHT: dict")
        return _kind_sections(block, _AA_KINDS)

    def test_every_example_holds_a_row_of_its_kind(self):
        self.assertEqual(_mismatches(self.sections(), allyamp._ALLYAMP_REGISTRY), [])

    def test_every_kind_names_examples(self):
        for kind, text in self.sections().items():
            self.assertTrue(_examples(text), kind)

    def test_docstring_high_and_low_lists(self):
        high, low = _high_low(_AA_SRC)
        self.assertGreaterEqual(len(high), 10)
        self.assertGreaterEqual(len(low), 3)
        for champ in high:
            self.assertTrue(champ in allyamp._ALLYAMP_REGISTRY, champ)
        for champ in low:
            self.assertFalse(champ in allyamp._ALLYAMP_REGISTRY, champ)

    def test_dsp7_bucket_examples(self):
        text = _block(_AA_SRC, "enchanter SHIELD / HEAL buckets", "The complementary")
        pairs = re.findall(r"(\w+) (P|Q|W|E|R) (SHIELD|HEAL)\b", _flat(text))
        self.assertTrue(pairs)
        for champ, slot, kind in pairs:
            self.assertIn(kind, _kinds_at(allyamp._ALLYAMP_REGISTRY, champ, slot))


class MobilityComments(unittest.TestCase):
    def test_global_examples_exceed_the_cap(self):
        text = _block(_MOB_SRC, "# Per-displacement saturation", "_MAX_DASH_UNITS = ")
        examples = _examples(text)
        self.assertGreaterEqual(len(examples), 3)
        for champ, slot in examples:
            rows = [e for e in mobility._MOBILITY_REGISTRY.get(champ, ()) if e.spell == slot]
            self.assertTrue(rows, f"{champ} {slot}")
            self.assertTrue(
                any(e.range_units > mobility._MAX_DASH_UNITS for e in rows), f"{champ} {slot}"
            )

    def test_sustained_examples_leave_duration_unset(self):
        text = _block(_MOB_SRC, "# A sustained / toggle MS buff", "_MS_SUSTAINED_WINDOW_S = ")
        examples = _examples(text)
        self.assertGreaterEqual(len(examples), 3)
        for champ, slot in examples:
            rows = [
                e for e in mobility._MOBILITY_REGISTRY.get(champ, ())
                if e.spell == slot and e.kind == "MS_STEROID"
            ]
            self.assertTrue(rows, f"{champ} {slot}")
            self.assertTrue(all(e.duration_s == 0.0 for e in rows), f"{champ} {slot}")


if __name__ == "__main__":
    unittest.main()
