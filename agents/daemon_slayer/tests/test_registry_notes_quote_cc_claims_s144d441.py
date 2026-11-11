"""S144-D-440..444 - a CC verb in a DS sidecar quote is named by the row's
own slot in the shipped kit snapshot.

WHY. S144-D-437 checks every ``cc_output`` row's ``cc_kind`` against its
slot text, and S144-D-428 checks the ability NAME a sidecar quote opens on,
but nothing read the CC CLAIM a quote makes in the other ten sidecars. A
quote could say "Empowered version roots" for Swain's Q (five bolts, magic
damage only) or "slam stuns briefly" for Syndra's W (a 25% slow) and pass
every guard. The quotes are the provenance the registry rows cite, so an
invented CC there misleads the next re-key.

* S144-D-441 (guard): for every row of the ten sidecars keyed to a slot
  (P / Q / W / E / R), each CC verb the quote uses (stun, root, knock-up,
  knockback, pull, charm, fear, taunt, silence, suppress, sleep, polymorph,
  blind) must be named (one of a few stems) by that slot's
  effects_descriptions / notes / name in
  ``data/daemon_slayer/<current.txt>/champion_abilities.json``. Departures
  are pinned below with a reason; each pin is asserted still present.
* S144-D-442 (fix, threatrange sidecar text only): 17 quotes reworded to
  the snapshot CC (Aatrox W pulls, Syndra W slows, Sett R suppresses, Ornn
  W applies Brittle and his passive knocks back, ...). Jayce's P row quotes
  Q's To the Skies (a slow); its verb is fixed, the keying is not
  (``_REWORDED`` cannot check it against P's text).
* S144-D-443 (fix, zonecontrol / scaling sidecar text only): 8 quotes
  reworded the same way (Evelynn P: the level-6 spike is Demon Shade's
  camouflage; Allure's charm has no level gate).
* S144-D-444 (Tier-2, NOT done here): threatrange CC rows whose slot deals
  the enemy no CC are pinned in ``_UNBACKED_KIND``; Swain Q is one too, but
  its reworded quote makes no CC claim, so ``_UNBACKED_KIND_REWORDED``
  tracks it. Re-keying one changes a registry and needs an ENGINE_VERSION
  bump.

MEASURED 2026-11-10 (patch 16.22.1, ENGINE 1.291.0; ten sidecars, 2511
rows, 2093 keyed to a slot): 44 departures before the rewording; 25 rows
reworded; 20 departures pinned after it (13 context, 7 unbacked kind).

LIMITS (a clean run is not proof every quote is right): BASE and other
non-slot rows are not checked (they have no slot text); ``cc_output`` is
S144-D-437's; the stems are loose on purpose ("knock" backs a knock-up and
a knockback alike); only CC verbs are read (ranges, durations, slows and
magnitudes are not); a verb named anywhere in the slot passes even if
another form of that slot owns it; a negated verb ("no stun") counts as a
claim, so a rewrite must not name the CC it removes.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from typing import Any, Iterable, Mapping

_REPO = Path(__file__).resolve().parents[3]
_DS_DIR = _REPO / "agents" / "daemon_slayer"
_DS_DATA = _REPO / "data" / "daemon_slayer"

AXES = (
    "allyamp",
    "antitank",
    "extendedduel",
    "mobility",
    "objdamage",
    "scaling",
    "sustain",
    "threatrange",
    "waveclear",
    "zonecontrol",
)
_SLOTS = ("P", "Q", "W", "E", "R")

# claim -> (pattern over the quote, lower-case stems that back it in the slot).
_CLAIMS: dict[str, tuple[re.Pattern[str], tuple[str, ...]]] = {
    "STUN": (re.compile(r"\bstun", re.I), ("stun",)),
    "ROOT": (re.compile(r"\broot", re.I), ("root", "snare", "immobiliz")),
    "KNOCKUP": (
        re.compile(r"knock(?:s|ed|ing)?[ -]?up|airborne", re.I),
        ("knock", "airborne", "suspend", "toss"),
    ),
    "KNOCKBACK": (
        re.compile(r"knock(?:s|ed|ing)?[ -]?back", re.I),
        # No "displace": K'Sante W, Sett R and Ornn W name only their own
        # "displacement immunity", which would back any knockback claim.
        ("knock", "push"),
    ),
    "PULL": (re.compile(r"\bpull", re.I), ("pull", "drag")),
    "CHARM": (re.compile(r"\bcharm", re.I), ("charm",)),
    "FEAR": (re.compile(r"\bfear", re.I), ("fear", "flee")),
    "TAUNT": (re.compile(r"\btaunt", re.I), ("taunt",)),
    "SILENCE": (re.compile(r"\bsilenc", re.I), ("silenc",)),
    "SUPPRESS": (re.compile(r"\bsuppress", re.I), ("suppress",)),
    "SLEEP": (re.compile(r"\bsleep|\bdrows", re.I), ("sleep", "drows")),
    "POLYMORPH": (re.compile(r"polymorph", re.I), ("polymorph",)),
    "BLIND": (re.compile(r"\bblind", re.I), ("blind",)),
}

Key = tuple[str, str, str, str]  # (axis, champion, slot, claim)

# Context: the claim is true of the champion but delivered by another slot,
# the passive, a pet, or it is not a CC on an enemy at all.
_CONTEXT: dict[Key, str] = {
    ("mobility", "Zac", "E", "PULL"): "Zac pulls himself taut (self, not CC)",
    ("threatrange", "Shen", "Q", "PULL"): "Shen pulls his own spirit blade",
    ("waveclear", "Shen", "Q", "PULL"): "Shen pulls his own spirit blade",
    ("threatrange", "JarvanIV", "E", "KNOCKUP"): "the E+Q combo; Q's dash owns the knock-up",
    ("waveclear", "JarvanIV", "E", "KNOCKUP"): "the E+Q combo; Q's dash owns the knock-up",
    ("threatrange", "Jhin", "R", "ROOT"): "R shots on targets rooted by W",
    ("threatrange", "Heimerdinger", "R", "STUN"): "R+E grenade; E owns the stun",
    ("threatrange", "Kennen", "R", "STUN"): "passive Mark of the Storm stun",
    ("threatrange", "Vex", "W", "FEAR"): "passive Doom 'n Gloom fear on the empowered cast",
    ("waveclear", "Vex", "E", "FEAR"): "passive Doom 'n Gloom fear; row mis-keyed (S144-D-430)",
    ("threatrange", "Ornn", "W", "KNOCKBACK"): "W applies Brittle; passive Temper attacks knock back",
    ("threatrange", "Ivern", "R", "KNOCKUP"): "Daisy's knock-up lives in her pet kit, not R's text",
    ("zonecontrol", "Ivern", "R", "KNOCKUP"): "Daisy's knock-up lives in her pet kit, not R's text",
}

# S144-D-444 / S144-D-436: a threatrange CC row whose slot deals the enemy
# no CC in the snapshot (the quote's verb is the row's whole CC claim).
_UNBACKED_KIND: dict[Key, str] = {
    ("threatrange", "Rengar", "W", "FEAR"): "Battle Roar damages, heals and cleanses; no CC",
    ("threatrange", "Yone", "E", "KNOCKUP"): "Soul Unbound is a dash + mark; Q3 / R knock up",
    ("threatrange", "Nidalee", "W", "ROOT"): "Bushwhack trap deals damage over 4 s; no root",
    ("threatrange", "KSante", "E", "KNOCKBACK"): "Footwork is a dash + shield; W knocks back",
    ("threatrange", "Taric", "R", "PULL"): "Cosmic Radiance is a delayed invulnerability",
    ("threatrange", "RekSai", "Q", "KNOCKUP"): "Queen's Wrath / Prey Seeker deal damage only",
    ("threatrange", "Aurora", "W", "PULL"): "Across the Veil is a hop; filed S144-D-436",
}

# S144-D-444 rows whose reworded quote no longer makes a CC claim, so no
# departure tracks them: the row must stay a CC row and the quote must keep
# saying it is unbacked until the re-key drops this entry.
_UNBACKED_KIND_REWORDED: dict[tuple[str, str, str], str] = {
    ("threatrange", "Swain", "Q"): "the CC row is unbacked, S144-D-444",
}

# S144-D-442..443: each reworded quote carries this snapshot fragment, which
# must also be in the slot text.
_REWORDED: dict[tuple[str, str, str], str] = {
    ("threatrange", "Aatrox", "W"): "pulled to the center of the area",
    ("threatrange", "Fiddlesticks", "Q"): "slows affected targets by 90%",
    ("threatrange", "Syndra", "W"): "slowed by 25% for 1.5 seconds",
    ("threatrange", "Volibear", "E"): "slows them by 40% for 2 seconds",
    ("threatrange", "Sett", "R"): "slowed by 99% for 1 second",
    ("threatrange", "Swain", "Q"): "five bolts",
    ("threatrange", "Swain", "W"): "slowing them for 1.5 seconds",
    ("threatrange", "Evelynn", "E"): "all enemies within her path",
    ("threatrange", "Belveth", "Q"): "enemies she passes through",
    ("threatrange", "Graves", "R"): "recoil 400 units",
    ("threatrange", "Graves", "W"): "nearsight",
    ("threatrange", "Yuumi", "R"): "up to a total strength of 50%",
    ("threatrange", "Lulu", "W"): "disarms them",
    ("threatrange", "Mordekaiser", "R"): "banishing them with him to the Death Realm",
    ("threatrange", "Sylas", "E"): "stun them for 0.5 seconds",
    ("threatrange", "Ornn", "W"): "Brittle for 3 seconds",
    ("zonecontrol", "Swain", "R"): "slows them by 75%",
    ("zonecontrol", "Yuumi", "R"): "up to a total strength of 50%",
    ("zonecontrol", "Briar", "R"): "fears all non-marked targets for 1.5 seconds",
    ("zonecontrol", "Chogath", "Q"): "slowing them by 60% for 1.5 seconds",
    ("scaling", "Amumu", "R"): "stunning them for 1.5 seconds",
    ("scaling", "Fiddlesticks", "R"): "murder of crows",
    ("scaling", "KSante", "Q"): "pulls them towards him",
    ("scaling", "Evelynn", "P"): "Demon Shade also grants camouflage",
}


def _patch() -> str:
    return (_DS_DATA / "current.txt").read_text(encoding="utf-8").strip()


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _slot_text(kit: Mapping[str, Any], slot: str) -> str:
    parts: list[str] = []
    for form in kit.get(slot) or []:
        for key in ("effects_descriptions", "notes", "name"):
            parts.append(str(form.get(key) or ""))
    return " ".join(parts).lower()


def claim_departures(
    axis: str,
    entries: Iterable[Mapping[str, Any]],
    abilities: Mapping[str, Any],
) -> set[Key]:
    """(axis, champion, slot, claim) for every CC claim in a slot row's quote
    that no stem of that slot's text backs. Non-slot rows are skipped."""
    out: set[Key] = set()
    for e in entries:
        slot = e.get("source") or e.get("spell")
        if slot not in _SLOTS:
            continue
        quote = str(e.get("source_quote") or "")
        text = _slot_text(abilities.get(e["champion"], {}), slot)
        for claim, (pattern, stems) in _CLAIMS.items():
            if pattern.search(quote) and not any(s in text for s in stems):
                out.add((axis, e["champion"], slot, claim))
    return out


def _entries(axis: str) -> list[dict[str, Any]]:
    return _load(_DS_DIR / f"{axis}_registry_notes.json")["entries"]


def _abilities() -> dict[str, Any]:
    return _load(_DS_DATA / _patch() / "champion_abilities.json")["data"]


class TestQuoteCcClaims(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.abilities = _abilities()
        cls.rows = {axis: _entries(axis) for axis in AXES}
        cls.departures: set[Key] = set()
        for axis, entries in cls.rows.items():
            cls.departures |= claim_departures(axis, entries, cls.abilities)

    def test_every_claim_is_named_by_its_own_slot(self) -> None:
        allowed = set(_CONTEXT) | set(_UNBACKED_KIND)
        self.assertEqual(sorted(self.departures - allowed), [])

    def test_every_pin_is_still_a_departure(self) -> None:
        # A reworded quote or a re-keyed row (S144-D-444) must drop its pin.
        stale = (set(_CONTEXT) | set(_UNBACKED_KIND)) - self.departures
        self.assertEqual(sorted(stale), [])

    def test_pins_do_not_overlap(self) -> None:
        self.assertEqual(sorted(set(_CONTEXT) & set(_UNBACKED_KIND)), [])

    def test_pins_are_real_rows(self) -> None:
        for axis, champ, slot, _claim in set(_CONTEXT) | set(_UNBACKED_KIND):
            with self.subTest(axis=axis, champion=champ, slot=slot):
                self.assertTrue(
                    any(e["champion"] == champ and (e.get("source") or e.get("spell")) == slot for e in self.rows[axis])
                )

    def test_unbacked_kind_pins_are_cc_rows(self) -> None:
        # The pin says the registry row's CC KIND is unbacked, so the row
        # must be a CC row. (A blanket "no CC word in the slot" check is too
        # strict: Yone E's notes list CC that delays HIS recast, Rek'Sai Q's
        # notes say what happens if SHE is blinded.)
        for axis, champ, slot, _claim in _UNBACKED_KIND:
            with self.subTest(champion=champ, slot=slot):
                kinds = {e["kind"] for e in self.rows[axis] if e["champion"] == champ and e.get("source") == slot}
                self.assertIn("CC", kinds)

    def test_reworded_unbacked_rows_stay_tracked(self) -> None:
        # Swain Q: a re-key (kind no longer CC) must drop the entry, and the
        # quote must keep its "unbacked" note while the row is CC.
        for (axis, champ, slot), note in _UNBACKED_KIND_REWORDED.items():
            with self.subTest(champion=champ, slot=slot):
                rows = [e for e in self.rows[axis] if e["champion"] == champ and e.get("source") == slot]
                self.assertEqual([e["kind"] for e in rows], ["CC"])
                self.assertIn(note, rows[0]["source_quote"])
                text = _slot_text(self.abilities[champ], slot)
                stems = [s for _p, ss in _CLAIMS.values() for s in ss if s in text]
                self.assertEqual(stems, [])

    def test_reworded_quotes_quote_the_snapshot(self) -> None:
        for (axis, champ, slot), fragment in _REWORDED.items():
            with self.subTest(axis=axis, champion=champ, slot=slot):
                self.assertIn(fragment.lower(), _slot_text(self.abilities[champ], slot))
                quotes = [
                    e["source_quote"] for e in self.rows[axis] if e["champion"] == champ and e.get("source") == slot
                ]
                self.assertTrue(quotes)
                self.assertTrue(any(fragment in q for q in quotes), quotes)


class TestDetectorOnPlantedRows(unittest.TestCase):
    """The detector must see each defect shape, so an empty result is real."""

    _KIT = {
        "Ekko": {
            "Q": [{"name": "Timewinder", "effects_descriptions": "['slows them by 40%']"}],
            "W": [
                {
                    "name": "Parallel Convergence",
                    "effects_descriptions": "['stuns enemies inside']",
                    "notes": "Ekko is knocked back if ...",
                }
            ],
        }
    }

    def _run(self, slot: str, quote: str, key: str = "source") -> set[Key]:
        rows = [{"champion": "Ekko", key: slot, "source_quote": quote}]
        return claim_departures("threatrange", rows, self._KIT)

    def test_backed_claim_passes(self) -> None:
        self.assertEqual(self._run("W", "Parallel Convergence stuns"), set())

    def test_claim_of_another_slot_is_a_departure(self) -> None:
        self.assertEqual(
            self._run("Q", "Timewinder stuns on return"),
            {("threatrange", "Ekko", "Q", "STUN")},
        )

    def test_notes_back_a_claim(self) -> None:
        self.assertEqual(self._run("W", "knocks back"), set())

    def test_spell_key_rows_are_read(self) -> None:
        self.assertEqual(
            self._run("Q", "roots", key="spell"),
            {("threatrange", "Ekko", "Q", "ROOT")},
        )

    def test_base_rows_are_skipped(self) -> None:
        self.assertEqual(self._run("BASE", "stuns and roots"), set())

    def test_missing_champion_is_a_departure(self) -> None:
        rows = [{"champion": "Nobody", "source": "Q", "source_quote": "pulls"}]
        self.assertEqual(
            claim_departures("threatrange", rows, self._KIT),
            {("threatrange", "Nobody", "Q", "PULL")},
        )

    def test_several_claims_in_one_quote(self) -> None:
        self.assertEqual(
            self._run("Q", "knockup and silence"),
            {("threatrange", "Ekko", "Q", "KNOCKUP"), ("threatrange", "Ekko", "Q", "SILENCE")},
        )

    def test_claim_patterns(self) -> None:
        cases = {
            "KNOCKUP": ("knock-up", "knocks up", "knockup", "Airborne"),
            "KNOCKBACK": ("knockback", "knocks back", "knocked back"),
            "SILENCE": ("silences", "silenced"),
            "ROOT": ("roots", "rooted"),
        }
        for claim, texts in cases.items():
            for text in texts:
                with self.subTest(claim=claim, text=text):
                    self.assertIsNotNone(_CLAIMS[claim][0].search(text))
        self.assertIsNone(_CLAIMS["KNOCKUP"][0].search("knocks them back"))
        self.assertIsNone(_CLAIMS["ROOT"][0].search("taproot"))


if __name__ == "__main__":
    unittest.main()
