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
* S144-D-466: a capitalised word before a slot letter that the roster cannot
  resolve (a misspelt "Poppyy R") fails instead of dropping out of the parse.
* S144-D-472c (waveclear ``_WAVECLEAR_KIND_WEIGHT`` comment): FULL_AOE named
  Anivia E (a SINGLE_TARGET row); AOE_DOT named Rumble E and Swain W (a
  SINGLE_TARGET and a FULL_AOE row) and slot-less Heimerdinger turrets;
  MULTI_HIT named Viktor (no MULTI_HIT row); CLEAVE_AA named Tristana E (a
  FULL_AOE row); SINGLE_TARGET named Zed (no SINGLE_TARGET row).
* S144-D-472d (threatrange ``_THREATRANGE_BAND_WEIGHT`` comment): LONG named
  Morgana Q, Lux E and Caitlyn Q (ARTILLERY rows) and Jhin (no LONG row);
  SHORT now names only casts whose reach fits its ~300-500 text.
* S144-D-472e (scaling ``_SCALING_KIND_WEIGHT`` comment): every example now
  names its slot; Kayle drops out of FORM_SPIKE (the row sits on R, the kit's
  forms are the passive) and Sion out of INFINITE_STACK (the row sits on P,
  the kit's stacking health is W Soul Furnace).
* S144-D-472f: the waveclear / threatrange / scaling comments join this guard
  (the objdamage comment joins with its own slice, S144-D-472b).
* S144-D-474 (waveclear docstring): Zed was listed as a low-score champion
  who "must last-hit one minion at a time", but Zed holds two MULTI_HIT rows
  and scores above the roster median (52nd percentile at ENGINE 1.291.0).
  The waveclear / threatrange docstring high lists must score above the
  roster median and the low lists below it; the scaling docstring
  hypercarries must slope up and the lane bullies down.
* S144-D-472b (objdamage ``_OBJDAMAGE_KIND_WEIGHT`` comment): MONSTER_BONUS
  named slot-less Varus / Kai'Sa / Shyvana / Belveth (Kai'Sa and Shyvana hold
  no MONSTER_BONUS row); SUSTAINED_DPS named six slot-less champions;
  SUMMON_DPS named Heimerdinger turrets (the row sits on W, the kit's turret
  is Q), slot-less Yorick ghouls and Elise spiders; BURST_SECURE named
  Karthus R, whose kit Requiem hits enemy champions only, so it cannot snipe
  a Smite contest. The objdamage docstring also listed Karthus as a high
  scorer below the roster median.
* S144-D-475: two parser blind spots close. A lowercase word before a slot
  letter inside a parenthetical example list ("kogmaw W") fails, and a
  capitalised parenthetical item that names no roster champion ("Zedd")
  fails instead of parsing to nothing.
* S144-D-476 (waveclear FULL_AOE): Sivir Q left the "one cast clears"
  examples; its kit damage is reduced per non-champion hit. A FULL_AOE
  example whose kit text says so fails.
* S144-D-478: the BURST_SECURE kit check is generic. It fails any example
  whose kit text names enemy champions and no other target class (no
  "enemies", no monster), instead of matching two exact Karthus phrases.
* S144-D-479 (extendedduel ``_EXTENDEDDUEL_KIND_WEIGHT`` comment): RAMP named
  Jax E (an ENDURE row), Master Yi Q (a RESET row) and slot-less Kayle /
  Vayne / Kennen / Tryndamere fury; RESET named Renekton fury (P is a RAMP
  row) and slot-less Katarina / Akali / Riven / Camille / Fiora vitals;
  DUELHEAL named Sett W (an ENDURE row) and a slot-less "Dr Mundo" the roster
  cannot resolve; ENDURE named Garen P (no Garen P row) and slot-less Yone
  "no-mana". Kept RESET / DUELHEAL / ENDURE examples must also say so in
  their kit text (a reset, recast or cooldown cut; a heal or regeneration; a
  shield, damage reduction, minimum health or immunity).
* S144-D-480 (extendedduel docstring): Camille sat in the "built-to-duel"
  high list while scoring below the roster median (0.674 vs 0.725 at ENGINE
  1.291.0); Olaf (1.763) replaces her. The low clause stays prose only.
* S144-D-481 (extendedduel docstring + ``tools/ds_extendedduel_build.py``):
  "Renekton fury resets AND endures" named two rows on one slot that do not
  exist (Renekton holds P RAMP, Q DUELHEAL, E RESET); the builder comment
  also called Tryndamere R "ENDURE + fury". Every two-kinds example must
  name one slot holding both kinds.
* S144-D-482: three guard blind spots close. (a) A kit that only "resets
  ... basic attack timer" (Garen Q, Vayne Q) no longer passes as a RESET
  cooldown reset; the comment lists those two in their own attack-timer
  clause, and the guard checks that clause against the timer wording.
  (b) ``_champions_only`` counts minions, units and non-champions as other
  target classes (a number before "units" is a distance). (c) An "enemy"
  that names a side or a place ("the enemy team") does not clear a
  champions-only ult.
* S144-D-483: the DUELHEAL kit wording read "health" as a heal, so every
  kit naming health passed it; it now needs a heal or a regeneration.
* S144-D-484: three more guard blind spots close. (a) The hyphenated
  distance "600-unit" no longer reads as a target class. (b) The
  attack-timer strip never eats a span that also names a cooldown, so
  "Resets the cooldown of Q and the basic attack timer" stays a cooldown
  reset. (c) Decided: a camp counts as another target class (it is
  monsters); structures, turrets, inhibitors, the nexus and wards do not,
  since none is an epic monster and counting them would loosen the
  BURST_SECURE check.
* S144-D-485: (a) "cool down" and "cool-down" name a cooldown, so the
  attack-timer strip leaves such a span alone. (b) The live pin scans each
  slot's joined kit text, the text the strip is handed.
* S144-D-486: the passive "the attack timer is reset" (Aphelios P) is a
  timer reset, so it no longer passes as a cooldown reset; the sentence text
  before it is kept, so a recast there still counts.
* S144-D-487: the period in "Dr. Mundo" no longer ends a span or starts a
  sentence, so Dr. Mundo E's timer reset no longer passes as a cooldown
  reset.
* S144-D-488: (a) the "." in a decimal ("1.5 seconds") no longer ends a
  span, so a timer reset past one is stripped. (b) Decided: a timer reset
  whose sentence also names a cooldown is kept, so Zeri E ("resets Zeri's
  basic attack timer and Burst Fire's cooldown") reads as a cooldown reset.
* S144-D-489: the same holds for a cooldown named earlier in the sentence.
* S144-D-490: the live pin records the one 16.22.1 read the sentence rule
  changes (Zeri E).
* S144-D-491..493: a timer span starts at its last "reset"; a cooldown cut
  is read in every verb form of "reduce", in either order.
* S144-D-494: in the reverse order the cooldown must be the subject of the
  cut, so "On cooldown, damage taken is reduced." is no cooldown reset.
* S144-D-495: the forward order never reads a cooldown named as a state
  ("while Q is on cooldown").
* S144-D-496: a refunded or halved cooldown is a cut (Illaoi R, "Harsh
  Lesson's cooldown is halved").
* S144-D-497: (a) after "cooldown," only a past participle is a cut ("While
  off cooldown, reduces damage taken" is none; Evelynn P "static cooldown,
  reduced to 1.25 seconds" stays read); (b) a spaced duration ("on a 3
  second cooldown") names a state too; (c) an "on <name>" phrase joins the
  cooldown subject like "of" ("The cooldown on Q is reduced"), but only a
  short one with no comma or "and".
* S144-D-498: a static, global or shared cooldown named as a state ("on a
  4-second static cooldown") is a state too.
* S144-D-499: (a) a cooldown named as a state is never the subject of a cut
  in the reverse order, save a participle with its amount right after the
  comma (Evelynn P); (b) a plural duration ("on a 3 seconds cooldown") names
  a state; (c) a space before the comma ("cooldown , reduced") changes
  nothing.
* S144-D-500: (a) a state names one cooldown, so "on cooldowns" no longer
  hides the cooldowns a cut acts on; (b) a state duration is one well-formed
  number, so "on a 1.5.5 second cooldown" names no state.

Every example in those comments was also read against the 16.22.1 kit
text (``champion_abilities.json``): the guard checks the registry kind, the
kit read keeps an example whose slot holds the row but whose kit text says
otherwise out of the comment.

Names map through the shipped patch ``champions.json`` (display name and id),
so "Tahm Kench" and "Jarvan IV" resolve; nothing is copied from the registry.
"""
from __future__ import annotations

import json
import re
import time
import unittest
from pathlib import Path

from agents.daemon_slayer import (
    allyamp,
    extendedduel,
    mobility,
    objdamage,
    scaling,
    threatrange,
    waveclear,
    zonecontrol,
)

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
# Any capitalised word before a slot letter: a name the roster cannot resolve
# must fail loudly, never drop out of the parsed set.
_LOOSE = re.compile(r"(?<![A-Za-z'.])([A-Z][A-Za-z']+) (" + _SLOTS + r")(?![A-Za-z])")
# S144-D-475 (a): a lowercase word before a slot letter is a misspelt name.
_LOWER = re.compile(r"(?<![A-Za-z'.])([a-z][A-Za-z']*) (" + _SLOTS + r")(?![A-Za-z])")


def _flat(text: str) -> str:
    return " ".join(text.replace("#", " ").split())


def _check_paren_items(flat: str) -> None:
    """S144-D-475: every parenthetical example item is prose or a roster name.

    Items split on " / " and ", ". An item that starts with a capital letter
    must hold a roster name; a lowercase word may not sit before a slot.
    """
    for group in re.findall(r"\(([^()]*)\)", flat):
        for item in (part.strip() for part in re.split(r" / |, ", group)):
            lower = _LOWER.search(item)
            if lower:
                raise AssertionError(f"lowercase name {lower.group(0)!r} in {flat!r}")
            if item[:1].isupper() and not _NAME_RE.search(item):
                raise AssertionError(f"item {item!r} names no roster champion in {flat!r}")


def _examples(text: str) -> list[tuple[str, str]]:
    """Every roster name in ``text`` with its slot(s); a slot-less name fails."""
    flat = _flat(text)
    _check_paren_items(flat)
    out: list[tuple[str, str]] = []
    spans = []
    for m in _NAME_RE.finditer(flat):
        slot = _SLOT_AFTER.match(flat, m.end())
        if not slot:
            raise AssertionError(f"example {m.group(1)!r} names no slot in {flat!r}")
        spans.append((m.start(), slot.end()))
        for s in slot.group(1).split("+"):
            out.append((_ROSTER[m.group(1)], s))
    for loose in _LOOSE.finditer(flat):
        if not any(a <= loose.start() and loose.end() <= b for a, b in spans):
            raise AssertionError(f"unresolved champion name {loose.group(1)!r} in {flat!r}")
    return out


def _block(src: str, start: str, stop: str) -> str:
    for marker in (start, stop):
        if marker not in src:
            raise AssertionError(f"marker {marker!r} not found")
    return src[src.index(start):src.index(stop)]


def _kind_sections(block: str, kinds: tuple[str, ...]) -> dict[str, str]:
    heads = list(re.finditer(r"#\s+[\d.]+ (" + "|".join(kinds) + r")\s*-", block))
    if {h.group(1) for h in heads} != set(kinds):
        raise AssertionError(f"kind sections {[h.group(1) for h in heads]} != {kinds}")
    out = {}
    for i, head in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(block)
        out[head.group(1)] = block[head.end():end]
    return out


def _kinds_at(
    registry: dict, champ: str, slot: str, attr: str = "source", kind_attr: str = "kind",
) -> set[str]:
    return {getattr(e, kind_attr) for e in registry.get(champ, ()) if getattr(e, attr) == slot}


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


def _mismatches(
    sections: dict[str, str], registry: dict, kind_attr: str = "kind",
) -> list[str]:
    bad = []
    for kind, text in sections.items():
        for champ, slot in _examples(text):
            held = _kinds_at(registry, champ, slot, kind_attr=kind_attr)
            if kind not in held:
                bad.append(f"{kind}: {champ} {slot} holds {sorted(held) or 'no row'}")
    return bad


class ParserSelfChecks(unittest.TestCase):
    def test_slotless_example_fails(self):
        with self.assertRaises(AssertionError):
            _examples("# (Heimerdinger Q turrets / Elise spiders)")

    def test_unresolved_name_before_a_slot_fails(self):
        with self.assertRaises(AssertionError):
            _examples("# (Poppyy R / Singed Q)")
        with self.assertRaises(AssertionError):
            _examples("# (Zyra W plants / Kogmaww W)")
        self.assertEqual(
            _examples("# (Miss Fortune E / Master Yi E / Kog'Maw W on-hit / Veigar P AP)"),
            [("MissFortune", "E"), ("MasterYi", "E"), ("KogMaw", "W"), ("Veigar", "P")],
        )

    def test_lowercase_or_unknown_paren_item_fails(self):
        for planted in ("# (kogmaw W)", "# (Zedd)", "# (Ziggs Q / Zedd / most mages)",
                        "# (Vayne W, kaisa P)"):
            with self.subTest(planted=planted), self.assertRaises(AssertionError):
                _examples(planted)
        self.assertEqual(
            _examples("# (hyper-carries, on-hit, AS bruisers - Jax P / big-damage ults)"),
            [("Jax", "P")],
        )

    def test_band_attribute_is_read(self):
        planted = {"LONG": "(Morgana Q / Ahri Q)"}
        bad = _mismatches(planted, threatrange._THREATRANGE_REGISTRY, kind_attr="band")
        self.assertEqual(bad, ["LONG: Morgana Q holds ['ARTILLERY']"])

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


_WC_SRC = Path(waveclear.__file__).read_text(encoding="utf-8")
_TR_SRC = Path(threatrange.__file__).read_text(encoding="utf-8")
_SC_SRC = Path(scaling.__file__).read_text(encoding="utf-8")
_OD_SRC = Path(objdamage.__file__).read_text(encoding="utf-8")
_ED_SRC = Path(extendedduel.__file__).read_text(encoding="utf-8")
_ED_BUILD_SRC = (_REPO_ROOT / "tools" / "ds_extendedduel_build.py").read_text(encoding="utf-8")

# (source, start marker, stop marker, kinds, registry, kind attribute,
#  kinds whose comment is prose only)
_FULL_ROSTER_AXES = {
    "waveclear": (
        _WC_SRC, "# Wave-clear-kind -> weight.", "_WAVECLEAR_KIND_WEIGHT: dict",
        ("FULL_AOE", "AOE_DOT", "MULTI_HIT", "CLEAVE_AA", "SINGLE_TARGET"),
        waveclear._WAVECLEAR_REGISTRY, "kind", (),
    ),
    "threatrange": (
        _TR_SRC, "# Reach-band -> weight.", "_THREATRANGE_BAND_WEIGHT: dict",
        ("GLOBAL", "ARTILLERY", "LONG", "MEDIUM", "SHORT", "MELEE"),
        threatrange._THREATRANGE_REGISTRY, "band", (),
    ),
    "scaling": (
        _SC_SRC, "# Scaling-kind -> weight.", "_SCALING_KIND_WEIGHT: dict",
        ("INFINITE_STACK", "FORM_SPIKE", "RATIO_HYPERSCALE", "ITEM_RELIANT", "EARLY_FRONTLOAD"),
        scaling._SCALING_REGISTRY, "kind", ("ITEM_RELIANT",),
    ),
    "objdamage": (
        _OD_SRC, "# Objective-damage kind -> weight.", "_OBJDAMAGE_KIND_WEIGHT: dict",
        ("STRUCTURE_BONUS", "MONSTER_BONUS", "SUSTAINED_DPS", "SUMMON_DPS", "BURST_SECURE"),
        objdamage._OBJDAMAGE_REGISTRY, "kind", (),
    ),
    # S144-D-479: a SELECTIVE axis, but its kind comment carries examples too.
    "extendedduel": (
        _ED_SRC, "# Duel-kind -> weight.", "_EXTENDEDDUEL_KIND_WEIGHT: dict",
        ("RAMP", "RESET", "DUELHEAL", "ENDURE"),
        extendedduel._EXTENDEDDUEL_REGISTRY, "kind", (),
    ),
}


def _kit_text(champ: str, slot: str) -> str:
    patch = (_PATCH_ROOT / "current.txt").read_text(encoding="utf-8").strip()
    raw = json.loads(
        (_PATCH_ROOT / patch / "champion_abilities.json").read_text(encoding="utf-8")
    )
    forms = raw["data"].get(champ, {}).get(slot, [])
    if not forms:
        raise AssertionError(f"no kit text for {champ} {slot}")
    return " ".join(" ".join(f.get("effects_descriptions") or []) for f in forms)


# S144-D-476: a cast whose damage falls off per non-champion hit is not a
# one-cast wave clear.
_PER_HIT_FALLOFF = re.compile(r"reduced by [^.]*based on non-champions hit")

# S144-D-478: a kit that names enemy champions and no other target class
# cannot secure an epic monster.
_CHAMPION_TARGET = re.compile(
    r"(?<!non-)\b(?:(?:all|targetable|enemy) )*champions?\b", re.I
)
# S144-D-482 (b): minions, units and non-champions are target classes too; a
# number before "units" is a distance, not a target. S144-D-484 (a): so is
# the hyphenated "600-unit". (c): a camp is monsters; structures, turrets,
# inhibitors, the nexus and wards are never an epic monster, so they stay out.
_OTHER_TARGET = re.compile(
    r"\benem(?:y|ies)\b|\bmonsters?\b|\bminions?\b|\bnon-champions?\b"
    r"|\bcamps?\b|(?<![\d)\]%] )(?<![\d)\]%]-)\bunits?\b",
    re.I,
)
# S144-D-482 (c): an "enemy" naming a side or a place is no target class.
_NON_TARGET_ENEMY = re.compile(
    r"\benemy (?:team|lines|base|fountain|jungle|vision|territory)\b", re.I
)


def _champions_only(text: str) -> bool:
    if not _CHAMPION_TARGET.search(text):
        return False
    rest = _NON_TARGET_ENEMY.sub(" ", _CHAMPION_TARGET.sub(" ", text))
    return _OTHER_TARGET.search(rest) is None


# A span of one sentence. S144-D-487: the period in "Dr. Mundo" does not end
# it; S144-D-488 (a): nor does the "." in a decimal ("1.5").
_SPAN = r"(?:[^.]|(?<=\bDr)\.|(?<=\d)\.(?=\d))"
_COOLDOWN = re.compile(r"cool[\s-]*down", re.I)

# S144-D-479: what the kit text must say for an extendedduel example of that
# kind. RAMP is left to the registry check: its kit wording (stacks, fury,
# empowered attacks, on-hit steroids) has no one shared phrase.
# S144-D-492, decided: a cooldown cut is read in any verb form of "reduce"
# ("reduced", "reducing") and in either order within one sentence ("cooldown
# is reduced"); the stat noun "cooldown reduction" is not one.
_REDUCE = r"\breduc(?:e[sd]?|ing)\b"
# S144-D-496, decided: a refunded or halved cooldown is a cut too ("cooldown
# is refunded", "refunds 40% of the ability's total cooldown", "cooldown is
# halved"). "lower" is not: "if its current cooldown is lower than 4 seconds"
# (Ekko R) is a condition.
_CUT = rf"(?:{_REDUCE}|\brefund(?:s|ed|ing)?\b|\bhalv(?:e[sd]?|ing)\b)"
# S144-D-495, decided: a cooldown named as a STATE ("while Q is on cooldown",
# "placed on a 3-second cooldown") is not the object of a cut, so the forward
# order never reads past one. S144-D-497 (b): a spaced duration ("on a 3
# second cooldown") is one too. S144-D-498, decided: so is a "static",
# "global" or "shared" cooldown, like "full". S144-D-499 (b), decided: so is a
# plural duration ("on a 3 seconds cooldown"). S144-D-500 (a), decided: a
# state names one cooldown, so "on cooldowns" ("Reduces the time remaining on
# cooldowns") is the object of a cut, not a state. (b), decided: the duration
# is one well-formed number ("3", "1.5", ".5"); a malformed one ("1.5.5")
# names no state.
_STATE_COOLDOWN = (
    r"\b(?:on|off)\s+(?:(?:a|an|the|its|his|her|their|full|static|global|shared"
    r"|(?:\d+(?:\.\d+)?|\.\d+)(?:-|\s+)seconds?)\s+)*"
    + _COOLDOWN.pattern
    + r"\b"
)
# S144-D-494, decided: in the reverse order the cooldown is the subject of the
# cut. The verb follows it directly ("cooldown is reduced", "cooldown, reduced")
# or after an "of" phrase ("cooldowns of Ezreal's abilities, including Mystic
# Shot's, are reduced") or an "and" noun with a plural verb ("cooldown and
# cast time are reduced"). "On cooldown, damage taken is reduced." is no cut.
# S144-D-497 (a), decided: after "cooldown," only a past participle is a cut
# ("static cooldown, reduced to 1.25 seconds", Evelynn P); an active verb
# there starts a new clause ("While off cooldown, reduces damage taken").
# S144-D-497 (c), decided: an "on <name>" phrase joins the subject like "of"
# ("The cooldown on Q is reduced"), but only a short one (at most five words)
# with no comma, semicolon or "and", so "goes on cooldown on cast and its
# damage is reduced" is no cut.
# S144-D-499 (a), decided: a cooldown named as a state is never the subject
# ("Q goes on cooldown on hit reducing armor" is no cut). Python re has no
# variable-width lookbehind, so the subject is matched from a sentence start
# over a span that steps over a state cooldown, or any other cooldown, only as
# a whole. The one state read is a participle with its amount right after the
# comma (Evelynn P "on a 4-second static cooldown, reduced to 1.25 seconds");
# "While on cooldown, reduced damage taken" is none. S144-D-499 (c), decided:
# a space before that comma ("cooldown , reduced") changes nothing.
_NOT_IS = rf"(?:(?!\b(?:is|are)\b){_SPAN})"
_PARTICIPLE = r"\b(?:reduced|refunded|halved)\b"
_ON_PHRASE = r"\s+on\b(?:\s+(?!(?:and|or|is|are)\b)[\w':-]+){1,5}?"
_COOLDOWN_SUBJECT = (
    rf"{_COOLDOWN.pattern}s?(?:\s+of\b{_NOT_IS}*?|{_ON_PHRASE}"
    r"|\s+and\b(?:(?!\b(?:is|are)\b)[^.,])*?(?=\s+are\b))?"
    rf"(?:\s*,\s+(?:(?:is|are)\s+{_CUT}|{_PARTICIPLE})|\s+(?:(?:is|are)\s+)?{_CUT})"
)
# A sentence starts after every "." the lead does not step over. The lead
# steps over what _SPAN does and a "." before a digit (".5"), so a state
# duration ("on a .5 second cooldown") is never cut in two. Each lead unit has
# one parse ("cooldowns" is a cooldown, then an "s"; "Dr.5" and "1.5" one
# point each), or a failing search backtracks exponentially over a run of
# them.
_SENTENCE_START = r"(?:^|(?<=\.)(?<!\bDr\.)(?!\d))"


def _reset_wording(state: str) -> re.Pattern:
    """The RESET kit wording over one state-cooldown pattern.

    S144-D-500: one builder, so a live pin compares the guard with an earlier
    state over the same subject and lead.
    """
    lead = (
        rf"(?:{state}|{_COOLDOWN.pattern}"
        rf"|(?!{state}|{_COOLDOWN.pattern})(?:{_SPAN}|(?<!\d)(?<!\bDr)\.(?=\d)))*?"
    )
    return re.compile(
        rf"\breset|\brecast"
        rf"|{_CUT}(?:(?!{state}){_SPAN})*{_COOLDOWN.pattern}"
        rf"|{_SENTENCE_START}{lead}{_COOLDOWN_SUBJECT}"
        rf"|{state}\s*,\s+{_PARTICIPLE}\s+(?:to|by)\b",
        re.I,
    )


_DUEL_KIT_WORDING = {
    "RESET": _reset_wording(_STATE_COOLDOWN),
    # S144-D-483: "health" is not a heal.
    "DUELHEAL": re.compile(r"\bheal(?!th)|\bregenerat", re.I),
    "ENDURE": re.compile(
        r"\bshield|damage reduction|reduces incoming damage|minimum health|\bimmun", re.I
    ),
}

# S144-D-482 (a): "resets ... basic attack timer" re-fires one empowered hit,
# not the combo. The RESET comment lists those in their own clause, and the
# cooldown wording is read with them stripped out of the kit text.
# S144-D-484 (b): a span naming a cooldown is a cooldown reset; never strip it.
# S144-D-485 (a): "cool down" and "cool-down" name one too. S144-D-487: the
# period in "Dr. Mundo" neither ends a span nor starts a sentence. S144-D-486:
# the passive "the attack timer is reset" (Aphelios P) is a timer reset too; a
# span runs from the sentence start, and the text before the timer is kept.
# S144-D-488 (a): nor does the "." in a decimal ("1.5"). S144-D-488 (b) and
# S144-D-489, decided: the cooldown check reads the whole sentence, so a
# cooldown named after the timer (Zeri E) or before it keeps the span too.
# S144-D-491: the span starts at the LAST reset before the timer, so an
# earlier reset in the sentence ("W resets and Q resets the basic attack
# timer") is left to be read.
_ATTACK_TIMER_RESET = re.compile(
    rf"\breset\w*\s(?:(?!\breset){_SPAN})*?\bbasic attack timer"
    rf"|(?:^|(?<=\.)(?<!\bDr\.)\s)(?P<keep>{_SPAN}*?)"
    r"\b(?:basic )?attack timer (?:is|gets) reset\b",
    re.I,
)
_SENTENCE_BREAK = re.compile(r"((?<=\.)(?<!\bDr\.)\s+)")
_ATTACK_TIMER_CLAUSE = "basic-attack-timer reset"


def _strip_attack_timer_resets(text: str) -> str:
    return "".join(
        part
        if _COOLDOWN.search(part)
        else _ATTACK_TIMER_RESET.sub(lambda m: (m.group("keep") or "") + " ", part)
        for part in _SENTENCE_BREAK.split(text)
    )


def _cooldown_reset(text: str) -> re.Match | None:
    return _DUEL_KIT_WORDING["RESET"].search(_strip_attack_timer_resets(text))


def _reset_clauses(section: str) -> tuple[str, str]:
    """The RESET section split into its cooldown and attack-timer clauses."""
    flat = _flat(section)
    if _ATTACK_TIMER_CLAUSE not in flat:
        raise AssertionError(f"RESET section has no {_ATTACK_TIMER_CLAUSE!r} clause")
    cut = flat.index(_ATTACK_TIMER_CLAUSE)
    return flat[:cut], flat[cut:]


class FullRosterAxisComments(unittest.TestCase):
    """S144-D-472f: the per-(champion, source) axes with a kind comment."""

    def sections(self, axis: str) -> dict[str, str]:
        src, start, stop, kinds = _FULL_ROSTER_AXES[axis][:4]
        return _kind_sections(_block(src, start, stop), kinds)

    def test_every_example_holds_a_row_of_its_kind(self):
        for axis, spec in _FULL_ROSTER_AXES.items():
            registry, kind_attr = spec[4], spec[5]
            with self.subTest(axis=axis):
                self.assertEqual(_mismatches(self.sections(axis), registry, kind_attr), [])

    def test_every_kind_names_examples(self):
        for axis, spec in _FULL_ROSTER_AXES.items():
            prose_only = spec[6]
            for kind, text in self.sections(axis).items():
                with self.subTest(axis=axis, kind=kind):
                    if kind in prose_only:
                        self.assertEqual(_examples(text), [])
                    else:
                        self.assertTrue(_examples(text))

    def test_full_aoe_examples_keep_full_damage_through_a_wave(self):
        examples = _examples(self.sections("waveclear")["FULL_AOE"])
        self.assertGreaterEqual(len(examples), 5)
        for champ, slot in examples:
            with self.subTest(example=f"{champ} {slot}"):
                self.assertIsNone(_PER_HIT_FALLOFF.search(_kit_text(champ, slot)))

    def test_falloff_pattern_reads_the_sivir_kit(self):
        self.assertIsNotNone(_PER_HIT_FALLOFF.search(_kit_text("Sivir", "Q")))

    def test_burst_secure_examples_can_hit_monsters(self):
        # S144-D-472b / S144-D-478: a champions-only ult cannot secure an epic
        # monster.
        examples = _examples(self.sections("objdamage")["BURST_SECURE"])
        self.assertGreaterEqual(len(examples), 2)
        for champ, slot in examples:
            with self.subTest(example=f"{champ} {slot}"):
                self.assertFalse(_champions_only(_kit_text(champ, slot)))

    def test_champions_only_reads_the_kits(self):
        self.assertTrue(_champions_only(_kit_text("Karthus", "R")))
        for champ in ("Ezreal", "Riven"):
            with self.subTest(champ=champ):
                self.assertFalse(_champions_only(_kit_text(champ, "R")))
        self.assertTrue(_champions_only("Deals damage to champions hit."))
        self.assertFalse(_champions_only("Deals damage to enemies and champions."))
        self.assertFalse(_champions_only("Deals damage to the target."))

    def test_extendedduel_examples_match_the_kit(self):
        sections = self.sections("extendedduel")
        for kind, wording in _DUEL_KIT_WORDING.items():
            text = sections[kind]
            if kind == "RESET":
                text = _reset_clauses(text)[0]
            examples = _examples(text)
            self.assertGreaterEqual(len(examples), 4, kind)
            for champ, slot in examples:
                kit = _kit_text(champ, slot)
                if kind == "RESET":
                    kit = _strip_attack_timer_resets(kit)
                with self.subTest(kind=kind, example=f"{champ} {slot}"):
                    self.assertIsNotNone(wording.search(kit))

    def test_duel_kit_wording_rejects_a_non_reset(self):
        # Fiora P holds a RESET row, but its kit text names no reset.
        self.assertIsNone(_DUEL_KIT_WORDING["RESET"].search(_kit_text("Fiora", "P")))
        self.assertIsNotNone(_DUEL_KIT_WORDING["RESET"].search(_kit_text("Fiora", "Q")))

    def test_duelheal_wording_does_not_read_health_as_a_heal(self):
        # S144-D-483: "\bheal" matched "health", so every kit passed.
        wording = _DUEL_KIT_WORDING["DUELHEAL"]
        self.assertIsNone(wording.search("Deals 5% of the target's maximum health."))
        self.assertIsNone(wording.search(_kit_text("Karthus", "R") + " Bonus health."))
        self.assertIsNotNone(wording.search("Aatrox heals for 100% of the damage."))
        self.assertIsNotNone(wording.search("Gains bonus health regeneration."))

    def test_reset_wording_skips_an_attack_timer_reset(self):
        # S144-D-482 (a): a basic-attack-timer reset is not a cooldown reset.
        for champ in ("Garen", "Vayne"):
            with self.subTest(champ=champ):
                self.assertIsNone(_cooldown_reset(_kit_text(champ, "Q")))
        self.assertIsNone(_cooldown_reset("Tumble resets Vayne's basic attack timer."))
        self.assertIsNotNone(_cooldown_reset(_kit_text("Riven", "Q")))
        self.assertIsNotNone(_cooldown_reset(_kit_text("MasterYi", "Q")))

    def test_attack_timer_reset_examples_match_the_kit(self):
        # S144-D-482 (a): the attack-timer clause holds its own examples.
        cooldown, timer = _reset_clauses(self.sections("extendedduel")["RESET"])
        self.assertGreaterEqual(len(_examples(cooldown)), 4)
        examples = _examples(timer)
        self.assertGreaterEqual(len(examples), 2)
        for champ, slot in examples:
            with self.subTest(example=f"{champ} {slot}"):
                self.assertIsNotNone(_ATTACK_TIMER_RESET.search(_kit_text(champ, slot)))

    def test_champions_only_counts_every_other_target_class(self):
        # S144-D-482 (b): minions, units and non-champions are other targets;
        # a distance in units is not.
        for planted in (
            "Deals damage to champions and minions.",
            "Deals damage to enemy champions and other units hit.",
            "Deals damage to champions hit. Non-champions take 50% damage.",
            "Deals damage to enemies hit and to champions.",
        ):
            with self.subTest(planted=planted):
                self.assertFalse(_champions_only(planted))
        self.assertTrue(_champions_only("Deals damage to champions within 600 units."))

    def test_stray_enemy_does_not_clear_champions_only(self):
        # S144-D-482 (c): an "enemy" that names no target class is not one.
        self.assertTrue(
            _champions_only("Deals damage to enemy champions. The enemy team is revealed.")
        )
        self.assertFalse(_champions_only("Deals damage to the enemy hit and champions."))

    def test_hyphenated_distance_is_not_a_target(self):
        # S144-D-484 (a): "600-unit" is a distance, like "600 units".
        self.assertTrue(_champions_only("Deals damage to champions in a 600-unit radius."))
        self.assertTrue(_champions_only("Marks champions within (600-units) of her."))
        self.assertFalse(
            _champions_only("Deals damage to champions and units in a 600-unit radius.")
        )

    def test_attack_timer_strip_keeps_a_cooldown_reset(self):
        # S144-D-484 (b): a clause that resets a cooldown is a cooldown reset,
        # even when it also resets the basic attack timer.
        self.assertIsNotNone(
            _cooldown_reset("Resets the cooldown of Q and the basic attack timer.")
        )
        self.assertIsNone(_cooldown_reset("Resets Garen's basic attack timer."))

    def test_attack_timer_strip_keeps_only_live_cooldown_sentences(self):
        # S144-D-484 (b) / S144-D-485 (b): each slot's joined kit text is
        # scanned, as _kit_text hands it to the strip. S144-D-490: the
        # sentence-wide cooldown check (S144-D-488 b / S144-D-489) changes one
        # 16.22.1 read against stripping every timer span: Zeri E, whose
        # sentence also resets Burst Fire's cooldown. A new hit is re-read.
        # S144-D-493: since S144-D-492 the full wording reads Zeri E's later
        # "cooldown is reduced" either way, so the pin reads the reset words
        # alone, the only wording a timer span can hold.
        patch = (_PATCH_ROOT / "current.txt").read_text(encoding="utf-8").strip()
        raw = json.loads(
            (_PATCH_ROOT / patch / "champion_abilities.json").read_text(encoding="utf-8")
        )
        kits = {
            (champ, slot): _kit_text(champ, slot)
            for champ, slots in raw["data"].items()
            for slot in slots
        }
        spans = [m for kit in kits.values() for m in _ATTACK_TIMER_RESET.finditer(kit)]
        self.assertGreaterEqual(len(spans), 20)
        self.assertEqual([m.group(0) for m in spans if _COOLDOWN.search(m.group(0))], [])

        def strip_all(text: str) -> str:
            return _ATTACK_TIMER_RESET.sub(lambda m: (m.group("keep") or "") + " ", text)

        wording = re.compile(r"\breset|\brecast", re.I)
        changed = [
            key
            for key, kit in kits.items()
            if (wording.search(_strip_attack_timer_resets(kit)) is None)
            != (wording.search(strip_all(kit)) is None)
        ]
        self.assertEqual(changed, [("Zeri", "E")])

    def test_attack_timer_strip_keeps_a_spelled_out_cooldown_reset(self):
        # S144-D-485 (a): "cool down", "cool-down" and "cooldowns" name a
        # cooldown too, so the strip leaves those spans alone.
        for planted in (
            "Resets the cool down of Q and the basic attack timer.",
            "Resets the cool-down of Q and the basic attack timer.",
            "Resets the cooldowns of Q and W and the basic attack timer.",
            "Resets the cool  down of Q and the basic attack timer.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))

    def test_attack_timer_strip_reads_a_passive_timer_reset(self):
        # S144-D-486: "the attack timer is reset" (Aphelios P) is a timer
        # reset, not a cooldown reset; the text before it is kept.
        self.assertIsNone(_cooldown_reset(_kit_text("Aphelios", "P")))
        self.assertIsNone(_cooldown_reset("Once caught, the attack timer is reset."))
        self.assertIsNotNone(
            _cooldown_reset("Recasts W once, and the basic attack timer is reset.")
        )
        self.assertIsNotNone(
            _cooldown_reset("The cooldown of Q and the attack timer is reset.")
        )

    def test_attack_timer_strip_reads_past_an_abbreviation(self):
        # S144-D-487: the period in "Dr. Mundo" does not end the span.
        self.assertIsNone(_cooldown_reset(_kit_text("DrMundo", "E")))
        self.assertIsNone(_cooldown_reset("Q resets Dr. Mundo's basic attack timer."))
        self.assertIsNotNone(
            _cooldown_reset("Q resets the cooldown of Dr. Mundo's E and basic attack timer.")
        )
        self.assertIsNotNone(
            _cooldown_reset("The cooldown of Dr. Mundo's Q and the attack timer is reset.")
        )

    def test_camps_count_and_buildings_do_not(self):
        # S144-D-484 (c), decided: a camp is monsters, so it is another target
        # class. Structures, turrets, inhibitors, the nexus and wards are never
        # an epic monster; counting them would let a champions-only ult pass
        # the BURST_SECURE check, so they stay out.
        self.assertFalse(_champions_only("Deals damage to champions and jungle camps."))
        self.assertFalse(_champions_only("Deals damage to champions and the enemy jungle camp."))
        for building in ("turrets", "structures", "inhibitors", "the nexus", "wards"):
            with self.subTest(building=building):
                self.assertTrue(_champions_only(f"Deals damage to champions and {building}."))

    def test_attack_timer_strip_reads_past_a_decimal(self):
        # S144-D-488 (a): the "." in "1.5" neither ends a span nor a sentence.
        for planted in (
            "Lasts 1.5 seconds and the attack timer is reset.",
            "Q resets after 0.25 seconds the basic attack timer.",
            "Lasts 1.5 seconds. Q resets the basic attack timer.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))
        self.assertIsNotNone(
            _cooldown_reset("Recasts W within 1.5 seconds, and the attack timer is reset.")
        )

    def test_attack_timer_strip_keeps_a_cooldown_named_after_the_timer(self):
        # S144-D-488 (b), decided: a timer reset whose sentence names a cooldown
        # anywhere is kept. Live: Zeri E resets Burst Fire's cooldown too.
        self.assertIsNotNone(_cooldown_reset(_kit_text("Zeri", "E")))
        self.assertIsNotNone(
            _cooldown_reset("Q resets the basic attack timer and the cooldown of W.")
        )
        self.assertIsNone(
            _cooldown_reset("Q resets the basic attack timer. W has a 5 second cooldown.")
        )

    def test_attack_timer_strip_keeps_a_cooldown_named_before_the_timer(self):
        # S144-D-489: the same holds for a cooldown named earlier in the sentence.
        for planted in (
            "The cooldown of W is reset when Q resets the basic attack timer.",
            "The cool-down of W is reset and the attack timer is reset.",
            "Lasts 1.5 seconds; W's cooldown is reset when Q resets the basic attack timer.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        self.assertIsNone(
            _cooldown_reset("W has a 5 second cooldown. Q resets the basic attack timer.")
        )

    def test_attack_timer_strip_starts_at_the_last_reset(self):
        # S144-D-491: an earlier reset in the sentence is not part of the timer
        # reset, so the strip leaves it to be read.
        for planted in (
            "W resets after 1.5 seconds and Q resets the basic attack timer.",
            "W resets and Q resets the basic attack timer.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        self.assertIsNone(_cooldown_reset("Q resets and refreshes the basic attack timer."))

    def test_reset_wording_reads_every_reduce_form(self):
        # S144-D-492, decided: a cooldown cut is read in any verb form of
        # "reduce" and in either order, within one sentence. The stat noun
        # "cooldown reduction" is not a cut.
        for planted in (
            "Q's current cooldown is reduced by 1.5 seconds.",
            "Reduced the cooldown of Q.",
            "Reducing Q's cool-down by 2 seconds.",
            "Tumble has a reduced cooldown.",
            "Reduces Dr. Mundo's Q cooldown.",
            "Reduces by 0.5 seconds the cooldown of Q.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        for planted in (
            "Gains 10% cooldown reduction.",
            "Reduces damage taken. Q has a 5 second cooldown.",
            "Q has a 5 second cooldown. Damage is reduced by 20%.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))

    def test_cut_wording_changes_four_live_reset_rows(self):
        # S144-D-492: against the old "reduces? ... cooldown" wording, the
        # 16.22.1 RESET rows whose read changes. A new hit is re-read. A BASE
        # row is tied to no one ability, so it has no kit text to read.
        # S144-D-496: Illaoi R ("Harsh Lesson's cooldown is halved") joins.
        old = re.compile(r"\breset|\brecast|\breduces? [^.]*cooldown", re.I)
        rows = sorted(
            (champ, entry.source)
            for champ, entries in extendedduel._EXTENDEDDUEL_REGISTRY.items()
            for entry in entries
            if entry.kind == "RESET" and entry.source != "BASE"
        )
        self.assertGreaterEqual(len(rows), 20)
        changed = []
        for champ, slot in rows:
            kit = _strip_attack_timer_resets(_kit_text(champ, slot))
            if (old.search(kit) is None) != (_DUEL_KIT_WORDING["RESET"].search(kit) is None):
                changed.append((champ, slot))
        self.assertEqual(
            changed, [("Diana", "E"), ("Ezreal", "Q"), ("Illaoi", "R"), ("Vayne", "R")]
        )

    def test_reverse_order_reads_a_cooldown_subject_only(self):
        # S144-D-494, decided: the cooldown is the subject of the cut.
        for planted in (
            "Q's cooldown is reduced by 2 seconds.",
            "The cooldown of Deathbringer Stance is reduced by 1 second.",
            "The cooldowns of Ezreal's abilities, including Mystic Shot's, are"
            " reduced by 1.5 seconds.",
            "Its cooldown and cast time are reduced.",
            "Q's cooldown, reduced to 1 second.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        for planted in (
            "On cooldown, damage taken is reduced.",
            "While Q is on cooldown, its damage is reduced.",
            "Q has a 5 second cooldown and its damage is reduced.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))

    def test_forward_order_skips_a_state_cooldown(self):
        # S144-D-495, decided: "on cooldown" names a state, not the object.
        for planted in (
            "Reduces damage taken while Q is on cooldown.",
            "Damage is reduced, and Q is placed on a 3-second cooldown.",
            "Reduces mana costs while off cooldown.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))
        for planted in (
            "Reduces Q's current cooldown by 1 second.",
            "Reduces, based on level, Q's cooldown.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))

    def test_refund_and_halve_are_cuts(self):
        # S144-D-496, decided: a refunded or halved cooldown is a cut; a
        # cooldown "lower than" a number is a condition.
        for planted in (
            "Q's cooldown is refunded.",
            "Refunds 40% of the ability's total cooldown.",
            "Harsh Lesson's cooldown is halved.",
            "Its cooldown and mana cost are refunded.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        for planted in (
            "Refunds 50% of the mana cost.",
            "Its mana cost is halved. Q has a 5 second cooldown.",
            "If its current cooldown is lower than 4 seconds, Ekko appears.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))

    def test_cut_wording_changes_twelve_live_kits(self):
        # S144-D-494..496: against the S144-D-492 wording, every 16.22.1 kit
        # whose read changes. 494 and 495 drop none; 496 adds the refunded and
        # halved cooldowns. A new hit is re-read.
        cooldown = _COOLDOWN.pattern
        old = re.compile(
            rf"\breset|\brecast|{_REDUCE}{_SPAN}*{cooldown}|{cooldown}{_SPAN}*{_REDUCE}",
            re.I,
        )
        patch = (_PATCH_ROOT / "current.txt").read_text(encoding="utf-8").strip()
        raw = json.loads(
            (_PATCH_ROOT / patch / "champion_abilities.json").read_text(encoding="utf-8")
        )
        kits = sorted((champ, slot) for champ, slots in raw["data"].items() for slot in slots)
        self.assertGreaterEqual(len(kits), 600)
        gained, dropped = [], []
        for champ, slot in kits:
            kit = _strip_attack_timer_resets(_kit_text(champ, slot))
            was = old.search(kit) is not None
            now = _DUEL_KIT_WORDING["RESET"].search(kit) is not None
            if was != now:
                (dropped if was else gained).append(f"{champ} {slot}")
        self.assertEqual(dropped, [])
        self.assertEqual(
            gained,
            [
                "Fiddlesticks W", "Gnar Q", "Illaoi R", "Janna E", "Kaisa W",
                "Leblanc Q", "LeeSin W", "Nasus R", "Nautilus Q", "TahmKench W",
                "Udyr P", "Vex E",
            ],
        )

    def test_bare_comma_reads_a_participle_only(self):
        # S144-D-497 (a), decided: after "cooldown," the verb must be a past
        # participle; an active verb there starts a new clause.
        for planted in (
            "Places it on a 4-second static cooldown, reduced to 1.25 seconds.",
            "Q's cooldown, reduced to 1 second.",
            "Its cooldown, refunded on kill.",
            "The cooldowns of Q and W, halved.",
            "Q's cooldown, is reduced by 1 second.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        for planted in (
            "While off cooldown, reduces damage taken by 10%.",
            "When off cooldown, reducing damage taken.",
            "On cooldown, halves the mana cost.",
            "Q's cooldown, refunds mana on kill.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))
        evelynn = _kit_text("Evelynn", "P")
        self.assertIn("static cooldown, reduced to 1.25", evelynn)
        self.assertIsNotNone(_cooldown_reset(evelynn))

    def test_state_cooldown_reads_a_spaced_duration(self):
        # S144-D-497 (b): "on a 3 second cooldown" is the same state as "on a
        # 3-second cooldown" (Rek'Sai R notes spell it both ways).
        for planted in (
            "Damage is reduced, and Q is placed on a 3 second cooldown.",
            "Reduces damage, and Q goes on a 0.5 second cooldown.",
            "Reduces damage; Void Rush goes on a  5 second cooldown.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))
        self.assertIsNotNone(_cooldown_reset("Reduces by 3 seconds the cooldown of Q."))

    def test_on_phrase_joins_the_cooldown_subject(self):
        # S144-D-497 (c), decided: "The cooldown on Q is reduced" names the
        # cooldown as the subject, like "of". The "on" phrase is short (at
        # most five words) and spans no comma, semicolon or "and", so a state
        # cooldown followed by "on <event>" and a new clause is no cut.
        for planted in (
            "The cooldown on Q is reduced by 2 seconds.",
            "The cooldown on Command: Shockwave is reduced.",
            "The cooldown on all of her abilities is halved.",
            "The cooldown on Q, reduced to 1 second.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        for planted in (
            "Q goes on cooldown on cast and its damage is reduced.",
            "Q goes on cooldown on cast, and damage is reduced.",
            "Q goes on cooldown on cast; damage is reduced.",
            "The Ball incurs a cooldown on all of her abilities. Damage is reduced.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))
        self.assertIsNone(_cooldown_reset(_kit_text("Orianna", "P")))

    def test_state_cooldown_reads_static_global_and_shared(self):
        # S144-D-498, decided: "static", "global" and "shared" qualify a
        # cooldown named as a state just as "full" does (Evelynn P "on a
        # 4-second static cooldown"); without "on" or "off" they qualify the
        # object of a cut.
        for planted in (
            "Reduces damage taken while on a static cooldown.",
            "Damage is reduced, placing it on a 4-second static cooldown.",
            "Reduces mana costs while on a global cooldown.",
            "Reduces damage while off its shared cooldown.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))
        for planted in (
            "Reduces the static cooldown of Q.",
            "Reduces the shared cooldown by 1 second.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))

    def test_cut_wording_497_498_change_no_live_kit(self):
        # S144-D-497..498: against the S144-D-496 wording, no 16.22.1 kit
        # read changes (the live gains of 494..496 stay pinned above).
        cooldown = _COOLDOWN.pattern
        state = (
            r"\b(?:on|off)\s+(?:(?:a|an|the|its|his|her|their|full|[\d.]+-second)\s+)*"
            + cooldown
        )
        subject = (
            rf"{cooldown}s?(?:\s+of\b{_NOT_IS}*?"
            r"|\s+and\b(?:(?!\b(?:is|are)\b)[^.,])*?(?=\s+are\b))?"
            rf",?\s+(?:(?:is|are)\s+)?{_CUT}"
        )
        old = re.compile(
            rf"\breset|\brecast|{_CUT}(?:(?!{state}){_SPAN})*{cooldown}|{subject}", re.I
        )
        patch = (_PATCH_ROOT / "current.txt").read_text(encoding="utf-8").strip()
        raw = json.loads(
            (_PATCH_ROOT / patch / "champion_abilities.json").read_text(encoding="utf-8")
        )
        kits = sorted((champ, slot) for champ, slots in raw["data"].items() for slot in slots)
        self.assertGreaterEqual(len(kits), 600)
        changed = []
        for champ, slot in kits:
            kit = _strip_attack_timer_resets(_kit_text(champ, slot))
            if (old.search(kit) is None) != (_DUEL_KIT_WORDING["RESET"].search(kit) is None):
                changed.append(f"{champ} {slot}")
        self.assertEqual(changed, [])

    def test_state_cooldown_is_never_the_subject(self):
        # S144-D-499 (a), decided: a cooldown named as a state is not the
        # subject of a cut in the reverse order either. The one exception is
        # a past participle with its amount right after the comma (Evelynn P
        # "on a 4-second static cooldown, reduced to 1.25 seconds").
        for planted in (
            "While on cooldown on cast, reduced damage.",
            "Q goes on cooldown on hit reducing armor.",
            "While on cooldown, reduced damage taken.",
            "Q goes on a 1.5 second cooldown is reduced.",
            "W is off its shared cooldown, reducing armor.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))
        for planted in (
            "Places it on a 4-second static cooldown, reduced to 1.25 seconds.",
            "Goes on cooldown, reduced by 2 seconds per kill.",
            "Q goes on cooldown. Its cooldown is reduced by 1 second.",
            "Q has a 5 second cooldown and its cooldown is reduced by 1 second.",
            "While W is on cooldown, the cooldown of Q is reduced.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))

    def test_state_cooldown_reads_a_plural_duration(self):
        # S144-D-499 (b), decided: "on a 3 seconds cooldown" names the same
        # state as "on a 3 second cooldown".
        for planted in (
            "Damage is reduced, and Q is placed on a 3 seconds cooldown.",
            "Reduces damage; Q goes on a 0.5-seconds cooldown.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))

    def test_spaced_comma_joins_the_subject(self):
        # S144-D-499 (c), decided: a space before the comma ("cooldown ,
        # reduced") does not split the subject from its participle.
        for planted in (
            "Q's cooldown , reduced to 1 second.",
            "Places it on a 4-second static cooldown , reduced to 1.25 seconds.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        self.assertIsNone(_cooldown_reset("While off cooldown , reduces damage taken."))

    def test_subject_reads_after_a_bare_point(self):
        # S144-D-499, verifier round 1: a "." that _SPAN does not step over
        # (no digit before it) starts a sentence, so the subject after it is
        # still read; a decimal point does not start one.
        for planted in (
            "Ranks .5: Q cooldown is reduced by 1 second.",
            "Lasts 2 seconds.3 cooldowns are reduced.",
            "Placed on cooldown.5 cooldown is reduced.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        for planted in (
            "Q goes on a 1.5 second cooldown is reduced.",
            # Verifier round 2: a leading-point duration is one state too.
            "Q goes on a .5 second cooldown is reduced.",
            "Q goes on a .5 second cooldown, reduced damage.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))

    def test_failing_subject_search_is_linear(self):
        # S144-D-499, verifier round 1: a run of plural cooldowns with no cut
        # once took seconds (two parses of "cooldowns" per word); every lead
        # unit keeps one parse.
        for unit in (
            "cooldowns ", "Dr.5 ", "1.5 ", ".5 ", "on a .5 second cooldown ",
            # S144-D-500: a plural and a malformed duration are no state.
            "on cooldowns ", "on a 1.5.5 second cooldown ", "on a 12 second cooldown ",
        ):
            with self.subTest(unit=unit):
                text = "Q " + unit * 40 + "x."
                started = time.perf_counter()
                self.assertIsNone(_cooldown_reset(text))
                self.assertLess(time.perf_counter() - started, 5.0)

    def test_cut_wording_499_changes_no_live_kit(self):
        # S144-D-499: against the S144-D-497..498 wording, no 16.22.1 kit read
        # changes.
        cooldown = _COOLDOWN.pattern
        state = (
            r"\b(?:on|off)\s+(?:(?:a|an|the|its|his|her|their|full|static|global|shared"
            r"|[\d.]+(?:-|\s+)second)\s+)*" + cooldown
        )
        subject = (
            rf"{cooldown}s?(?:\s+of\b{_NOT_IS}*?|{_ON_PHRASE}"
            r"|\s+and\b(?:(?!\b(?:is|are)\b)[^.,])*?(?=\s+are\b))?"
            rf"(?:,\s+(?:(?:is|are)\s+{_CUT}|{_PARTICIPLE})|\s+(?:(?:is|are)\s+)?{_CUT})"
        )
        old = re.compile(
            rf"\breset|\brecast|{_CUT}(?:(?!{state}){_SPAN})*{cooldown}|{subject}", re.I
        )
        patch = (_PATCH_ROOT / "current.txt").read_text(encoding="utf-8").strip()
        raw = json.loads(
            (_PATCH_ROOT / patch / "champion_abilities.json").read_text(encoding="utf-8")
        )
        kits = sorted((champ, slot) for champ, slots in raw["data"].items() for slot in slots)
        self.assertGreaterEqual(len(kits), 600)
        changed = []
        for champ, slot in kits:
            kit = _strip_attack_timer_resets(_kit_text(champ, slot))
            if (old.search(kit) is None) != (_DUEL_KIT_WORDING["RESET"].search(kit) is None):
                changed.append(f"{champ} {slot}")
        self.assertEqual(changed, [])

    def test_state_cooldown_is_singular(self):
        # S144-D-500 (a), decided: a state names one cooldown ("on cooldown");
        # "on cooldowns" names the cooldowns a cut acts on, so it no longer
        # hides them. A singular state still does.
        for planted in (
            "Abilities on cooldowns are reduced by 1 second.",
            "Reduces the time remaining on cooldowns by 1 second.",
            "Reduces the time left on cool-downs by 10%.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))
        for planted in (
            "Reduces damage taken while on cooldown.",
            "Abilities on cooldown take reduced damage.",
            "Damage is reduced, and Q goes on a 3 second cooldown.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))

    def test_state_duration_is_one_well_formed_number(self):
        # S144-D-500 (b), decided: a state duration is one number ("3", "1.5",
        # ".5"). A malformed one names no state, so the cooldown after it is
        # read like any other: "1.5.5" now reads, the same as "3.", "5.-" and
        # "1..5", whose "." before a non-digit ends a sentence (accepted).
        for planted in (
            "Q goes on a 1.5 second cooldown is reduced.",
            "Q goes on a .5 second cooldown is reduced.",
            "Q goes on a 10-second cooldown is reduced.",
            "Q goes on a 2.25 seconds cooldown is reduced.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNone(_cooldown_reset(planted))
        for planted in (
            "Q goes on a 1.5.5 second cooldown is reduced.",
            "Q goes on a 3. second cooldown is reduced.",
            "Q goes on a 5.-second cooldown is reduced.",
            "Q goes on a 1..5 second cooldown is reduced.",
        ):
            with self.subTest(planted=planted):
                self.assertIsNotNone(_cooldown_reset(planted))

    def test_cut_wording_500_changes_no_live_kit(self):
        # S144-D-500: against the S144-D-499 wording, no 16.22.1 kit read
        # changes.
        old = _reset_wording(
            r"\b(?:on|off)\s+(?:(?:a|an|the|its|his|her|their|full|static|global|shared"
            r"|[\d.]+(?:-|\s+)seconds?)\s+)*" + _COOLDOWN.pattern
        )
        patch = (_PATCH_ROOT / "current.txt").read_text(encoding="utf-8").strip()
        raw = json.loads(
            (_PATCH_ROOT / patch / "champion_abilities.json").read_text(encoding="utf-8")
        )
        kits = sorted((champ, slot) for champ, slots in raw["data"].items() for slot in slots)
        self.assertGreaterEqual(len(kits), 600)
        changed = []
        for champ, slot in kits:
            kit = _strip_attack_timer_resets(_kit_text(champ, slot))
            if (old.search(kit) is None) != (_DUEL_KIT_WORDING["RESET"].search(kit) is None):
                changed.append(f"{champ} {slot}")
        self.assertEqual(changed, [])

    def test_reset_wording_builds_the_live_pattern(self):
        # S144-D-500: the builder the live pin uses is the one the guard uses.
        self.assertEqual(
            _reset_wording(_STATE_COOLDOWN).pattern, _DUEL_KIT_WORDING["RESET"].pattern
        )


def _score_lists(src: str) -> tuple[list[str], list[str]]:
    doc = src.split('"""')[1]
    found = re.search(r";\s+a\s+low\s+score\s+means", doc)
    if not found:
        raise AssertionError("docstring has no '; a low score means' clause")
    high = _block(doc, "A high score means", found.group(0))
    low = doc[found.start():doc.index("\n\n", found.start())]
    return _paren_names(high), _paren_names(low)


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


class DocstringScoreLists(unittest.TestCase):
    """S144-D-474: docstring example champions score the way the prose says."""

    def _check(self, src: str, registry: dict, score) -> None:
        median = _median([score(c) for c in registry])
        high, low = _score_lists(src)
        self.assertGreaterEqual(len(high), 5)
        self.assertGreaterEqual(len(low), 3)
        for champ in high:
            self.assertGreater(score(champ), median, champ)
        for champ in low:
            self.assertLess(score(champ), median, champ)

    def test_waveclear_high_and_low_lists(self):
        self._check(
            _WC_SRC, waveclear._WAVECLEAR_REGISTRY,
            lambda c: waveclear.compute_waveclear(c).waveclear_score,
        )

    def test_threatrange_high_and_low_lists(self):
        self._check(
            _TR_SRC, threatrange._THREATRANGE_REGISTRY,
            lambda c: threatrange.compute_threatrange(c).threatrange_score,
        )

    def test_scaling_hypercarries_and_bullies(self):
        doc = _flat(_SC_SRC.split('"""')[1])
        up = _paren_names(_block(doc, "late-game hypercarry", "scores a high late power"))
        down = _paren_names(_block(doc, "early-lane bully", "scores a high early power"))
        self.assertGreaterEqual(len(up), 5)
        self.assertGreaterEqual(len(down), 5)
        late_median = _median(
            [scaling.compute_scaling(c).late_power for c in scaling._SCALING_REGISTRY]
        )
        for champ in up:
            result = scaling.compute_scaling(champ)
            self.assertGreater(result.scaling_slope, 0.0, champ)
            self.assertGreater(result.late_power, late_median, champ)
        for champ in down:
            result = scaling.compute_scaling(champ)
            self.assertLess(result.scaling_slope, 0.0, champ)
            self.assertGreater(result.early_power, result.late_power, champ)

    def test_objdamage_high_list(self):
        # S144-D-472b: the docstring has no named low list (prose only).
        median = _median([
            objdamage.compute_objdamage(c).objdamage_score
            for c in objdamage._OBJDAMAGE_REGISTRY
        ])
        doc = _flat(_OD_SRC.split('"""')[1])
        high = _paren_names(_block(doc, "A high score means", "A low score means"))
        self.assertGreaterEqual(len(high), 5)
        for champ in high:
            self.assertGreater(objdamage.compute_objdamage(champ).objdamage_score, median, champ)

    def test_extendedduel_high_list(self):
        # S144-D-480: every "built-to-duel" champion scores above the median;
        # the low clause names nobody.
        median = _median([
            extendedduel.compute_extendedduel(c).duel_score
            for c in extendedduel._EXTENDEDDUEL_REGISTRY
        ])
        doc = _flat(_ED_SRC.split('"""')[1])
        high = _paren_names(_block(doc, "A high score means", "A low score"))
        self.assertGreaterEqual(len(high), 8)
        for champ in high:
            self.assertGreater(
                extendedduel.compute_extendedduel(champ).duel_score, median, champ
            )
        low = _block(doc, "A low score", "Purely ADDITIVE")
        self.assertIsNone(_NAME_RE.search(low), low)

    def test_planted_low_example_is_caught(self):
        planted = _WC_SRC.replace("(Vayne / Draven / Warwick /", "(Ziggs / Draven / Warwick /")
        with self.assertRaises(AssertionError):
            self._check(
                planted, waveclear._WAVECLEAR_REGISTRY,
                lambda c: waveclear.compute_waveclear(c).waveclear_score,
            )


_VERB_KIND = {"ramps": "RAMP", "resets": "RESET", "heals": "DUELHEAL", "endures": "ENDURE"}


def _two_kind_pairs(item: str, kinds: list[str]) -> tuple[str, str, list[str]]:
    examples = _examples(item)
    if len(examples) != 1 or len(kinds) != 2 or len(set(kinds)) != 2:
        raise AssertionError(f"{item!r} is not one slot with two kinds")
    return examples[0][0], examples[0][1], kinds


def _docstring_two_kinds() -> list[tuple[str, str, list[str]]]:
    group = re.search(r"carry two kinds \(([^()]*)\)", _flat(_ED_SRC.split('"""')[1]))
    if not group:
        raise AssertionError("docstring has no 'carry two kinds (...)' list")
    out = []
    for item in group.group(1).split("; "):
        verbs = re.findall(r"\b(" + "|".join(_VERB_KIND) + r")\b", item)
        out.append(_two_kind_pairs(item, [_VERB_KIND[v] for v in verbs]))
    return out


def _builder_two_kinds(src: str) -> list[tuple[str, str, list[str]]]:
    group = re.search(r"duel mechanisms \(([^()]*)\)", _flat(src))
    if not group:
        raise AssertionError("builder has no 'duel mechanisms (...)' list")
    out = []
    for item in group.group(1).split("; "):
        found = re.fullmatch(r"(.+) = (\w+) \+ (\w+)", item)
        if not found:
            raise AssertionError(f"{item!r} is not '<champion> <slot> = KIND + KIND'")
        out.append(_two_kind_pairs(found.group(1), [found.group(2), found.group(3)]))
    return out


class ExtendedDuelTwoKindExamples(unittest.TestCase):
    """S144-D-481: a two-kinds example names one slot that holds both rows."""

    @staticmethod
    def _mismatches(pairs: list[tuple[str, str, list[str]]]) -> list[str]:
        bad = []
        for champ, slot, kinds in pairs:
            held = _kinds_at(extendedduel._EXTENDEDDUEL_REGISTRY, champ, slot)
            if not set(kinds) <= held:
                bad.append(f"{champ} {slot} {kinds} holds {sorted(held)}")
        return bad

    def test_docstring_examples(self):
        pairs = _docstring_two_kinds()
        self.assertGreaterEqual(len(pairs), 2)
        self.assertEqual(self._mismatches(pairs), [])

    def test_builder_comment_examples(self):
        pairs = _builder_two_kinds(_ED_BUILD_SRC)
        self.assertGreaterEqual(len(pairs), 2)
        self.assertEqual(self._mismatches(pairs), [])

    def test_planted_wrong_pair_is_caught(self):
        planted = "# duel mechanisms (Aatrox P = RAMP + DUELHEAL; Renekton P = RESET + ENDURE)"
        self.assertEqual(
            self._mismatches(_builder_two_kinds(planted)),
            ["Renekton P ['RESET', 'ENDURE'] holds ['RAMP']"],
        )
        with self.assertRaises(AssertionError):
            _builder_two_kinds("# duel mechanisms (Renekton fury = RESET + ENDURE)")
        with self.assertRaises(AssertionError):
            _builder_two_kinds("# duel mechanisms (Aatrox P = RAMP + RAMP)")


if __name__ == "__main__":
    unittest.main()
