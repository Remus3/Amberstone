"""item_advisor.endgame_boots_swap_target never names an item the exclusion table calls redundant (S144-P-1176).

dashboard/_liveclient.py shows the SR "sell boots for" hint from
endgame_boots_swap_target without asking is_redundant, while the same module's
next-items view drops every suggestion is_redundant flags. The swap target
reads its own hand-written owned sets: a "lifeline" set of Maw of Malmortius,
Sterak's Gage and Hexdrinker, an armor-pen set of Lord Dominik's Regards and
Mortal Reminder, and an AD anti-heal set. data/item_exclusions.json, aligned
with the DS engine's unique_passive_key sets by earlier s144 cycles, says more:
Immortal Shieldbow, Protoplasm Harness and Seraph's Embrace are Lifeline items
too, Serylda's Grudge is a Last Whisper item, and Lord Dominik's Regards and
Mortal Reminder exclude each other.

Measured on the 16.24.1 catalog (SR, map 11): with every one of the threat
flags the swap reads set or clear, and each SR item owned alone,
``_BASELINE`` holds every owned -> target pair the swap names while
is_redundant calls the target redundant against that owned item, with the
exclusion group that says so. Two are reachable from a curated build: Jinx,
Vayne, Tristana, Caitlyn, Nilah and Miss Fortune all carry Lord Dominik's
Regards and Immortal Shieldbow, so a full-build Jinx holding Lord Dominik's
Regards is told to swap her boots for Mortal Reminder against heavy healing
(the engine counts one Last Whisper), and one holding Immortal Shieldbow is
told to buy Maw of Malmortius against burst (the engine counts one Lifeline).

item_advisor.py carries unlanded lane/true-audit commits, so this lane does
not edit it: the fix is filed (S144-P-1177) and ``_BASELINE`` only shrinks. A
new pair fails test_no_pair_beyond_the_baseline; a fixed pair fails
test_baseline_is_exact until it is dropped here. ``_CLEAN`` names reached
pairs the table allows, so the scan is anchored.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

import item_advisor as ia
from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts

ROOT = Path(__file__).resolve().parents[1]

# "<owned> -> <target>": the exclusion group is_redundant names. Only shrinks.
_BASELINE = {
    "Chemtech Putrifier -> Mortal Reminder": "antiheal_finished",
    "Edge of Night -> Banshee's Veil": "annul_spell_shield",
    "Immortal Shieldbow -> Maw of Malmortius": "lifeline_passive",
    "Lord Dominik's Regards -> Mortal Reminder": "ad_armor_pen_legendary",
    "Oblivion Orb -> Mortal Reminder": "antiheal_orb_vs_ad",
    "Protoplasm Harness -> Maw of Malmortius": "lifeline_passive",
    "Seraph's Embrace -> Maw of Malmortius": "lifeline_passive",
    "Serylda's Grudge -> Lord Dominik's Regards": "ad_armor_pen_legendary",
    "Serylda's Grudge -> Mortal Reminder": "ad_armor_pen_legendary",
}

# Reached pairs the table allows: the anchor that the scan can say "clean".
_CLEAN = {
    "Infinity Edge -> Mercurial Scimitar",
    "Infinity Edge -> Mortal Reminder",
    "Infinity Edge -> Maw of Malmortius",
    "Infinity Edge -> Lord Dominik's Regards",
    "Infinity Edge -> Banshee's Veil",
    "Infinity Edge -> Guardian Angel",
}

_THREATS = ("need_qss", "need_anti_heal", "need_anti_burst", "need_armor_pen")
# The Banshee's Veil branch reads enemy names, not a threat flag.
_ENEMIES = ([], ["Syndra"])

_DOC_QUALIFIERS = ("SR", "catalog", "curated", "reached", "threat")


def _patch() -> str:
    return (ROOT / "data/daemon_slayer/current.txt").read_text(encoding="utf-8").strip()


def _sr_names() -> list:
    """Every SR (map 11) item name in the current DS catalog."""
    path = ROOT / f"data/daemon_slayer/{_patch()}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {_patch()}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return sorted(
        {v["name"] for v in data.get("data", data).values() if isinstance(v, dict) and (v.get("maps") or {}).get("11")}
    )


def _scan(owned_names, redundant=None) -> tuple:
    """Return (reached pairs, {pair: group}) over every threat mix and owned item.

    ``redundant`` defaults to item_advisor.is_redundant, read at call time.
    """
    redundant = redundant or ia.is_redundant
    reached: set = set()
    bad: dict = {}
    with pytest.MonkeyPatch.context() as mp:
        for bits in itertools.product((False, True), repeat=len(_THREATS)):
            threats = dict(zip(_THREATS, bits))
            mp.setattr(ia, "analyze_enemy_comp", lambda _enemies, threats=threats: dict(threats))
            for enemies, owned in itertools.product(_ENEMIES, owned_names):
                target, _why = ia.endgame_boots_swap_target("Jinx", list(enemies), [owned])
                if target is None:
                    continue
                pair = f"{owned} -> {target}"
                reached.add(pair)
                is_red, reason = redundant(target, [owned])
                if is_red:
                    bad[pair] = reason.split(":", 1)[0]
    return reached, bad


def test_scan_is_anchored():
    names = _sr_names()
    assert len(names) >= 150, len(names)
    reached, bad = _scan(names)
    targets = {p.split(" -> ", 1)[1] for p in reached}
    assert targets >= {
        "Mercurial Scimitar",
        "Mortal Reminder",
        "Maw of Malmortius",
        "Lord Dominik's Regards",
        "Banshee's Veil",
        "Guardian Angel",
    }, sorted(targets)
    assert reached >= _CLEAN, sorted(_CLEAN - reached)
    assert not _CLEAN & set(bad), sorted(_CLEAN & set(bad))


def test_no_pair_beyond_the_baseline():
    _reached, bad = _scan(_sr_names())
    worse = {k: v for k, v in bad.items() if _BASELINE.get(k) != v}
    assert worse == {}, (
        "endgame_boots_swap_target names an item that is_redundant calls "
        "redundant against the owned item (owned -> target: group) - make the "
        "swap's owned sets agree with data/item_exclusions.json, or ask "
        f"is_redundant:\n  {worse}"
    )


def test_baseline_is_exact():
    _reached, bad = _scan(_sr_names())
    stale = {k: (v, bad.get(k)) for k, v in _BASELINE.items() if bad.get(k) != v}
    assert stale == {}, (
        "these baseline pairs are no longer named, or another group now "
        f"blocks them - shrink _BASELINE to match: (baseline, now)\n  {stale}"
    )


def test_positive_control():
    """A predicate that blocks one reached pair reports that pair alone."""

    def blocks_ga(target, owned):
        if target == "Guardian Angel" and owned == ["Infinity Edge"]:
            return True, "probe_group: owned infinity edge"
        return False, ""

    reached, bad = _scan(["Infinity Edge"], redundant=blocks_ga)
    assert "Infinity Edge -> Guardian Angel" in reached
    assert bad == {"Infinity Edge -> Guardian Angel": "probe_group"}
    # The real table, on the same owned item, blocks nothing.
    _reached, real = _scan(["Infinity Edge"])
    assert real == {}
    # And it does block one baseline pair, read on its own.
    _reached, one = _scan(["Immortal Shieldbow"])
    assert one == {"Immortal Shieldbow -> Maw of Malmortius": "lifeline_passive"}


def test_the_curated_builds_reach_the_named_pairs():
    """Pin the docstring: every curated champion carries both owned items."""
    for champ, cfg in ia.CHAMPION_BUILDS.items():
        slots = set(cfg["default"]) | set(cfg.get("alt", []))
        slots |= {cfg[k]["item"] for k in ("anti_tank", "anti_burst") if k in cfg}
        assert {"Lord Dominik's Regards", "Immortal Shieldbow"} <= slots, champ


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """Pin that the docstring names ``_BASELINE`` and restates no count of it.

    Read through the shared detector, and through ``local_counts`` for this
    guard's own nouns (pairs, targets, items, groups), so any count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=_DOC_QUALIFIERS), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical: {running}"
    local = beyond_kept(local_counts(doc, ("pairs?", "targets?", "items?", "groups?"), _DOC_QUALIFIERS), ())
    assert not local, f"the docstring restates a count of pairs, targets, items or groups: {local}"
