"""Challenger-level TFT coaching engine.

tft/tft_coach_engine.py

Challenger-level TFT coaching engine.
Analyses live game state and produces structured advice for all coaching panels.
Writes structured JSON to data/tft_coaching_data.json for the overlay.
The system prompt is built per resolved set by tft/tft_prompt.py (RM-845).
"""

import json
import logging
import math
import re
import threading
import time
from pathlib import Path

import anthropic

from core import anthropic_key
from core.coaching_payload import tft_advice_payload, tft_blank_payload
from core.polled_json import atomic_write_json
from core.tft_stage_gate import STAGE_MAX
from tft import tft_set as _tft_set
from tft.tft_standalone import SOURCE_TAG as _STANDALONE_TAG

logger = logging.getLogger("rc.tft.coach")

# RM-845: the system prompt is no longer a constant. The hand-written Set 17
# copy that lived here (3471 chars: Realm of Gods round structure, nine gods
# with hand-graded boon tiers) went to every game after RM-840 made Set 18 the
# default. tft/tft_prompt.py now builds it per resolved set from that set's
# ingested data files. (The PBE twin engine that sent the same text was
# deleted by RM-292 (b), 2026-10-25.)


def _system_prompt() -> str:
    """The resolved set's system prompt (tft/tft_prompt.py; never raises)."""
    from tft import tft_prompt
    return tft_prompt.build_system_prompt()


def _set_has_gods() -> bool:
    """True only when the resolved set's meta records Realm of the Gods."""
    try:
        from tft import tft_prompt
        return tft_prompt.set_has_gods()
    except Exception:  # noqa: BLE001
        return False


def _resolved_set():
    """The TFT set this prompt is for (tft/tft_set.py resolve_set: a live set
    noted from the LCU queue or game data, RC_TFT_SET, then the newest
    ingested set); None when it cannot be resolved."""
    try:
        from tft import tft_set
        return tft_set.resolve_set()
    except Exception:  # noqa: BLE001
        return None


def _meta_verified() -> bool:
    """True only when the resolved set's meta holds verified comp data.

    RM-845 / RM-846: the meta's comps, trait_augments and double_up sections
    were third-party opinion (tiers, ratings, comp plans) until RM-846 cut
    Set 17 to a skeleton like Set 18. _build_prompt uses those sections only
    behind this gate, so a skeleton - or the same content flagged unverified
    - adds no line rather than a borrowed or invented tier.
    """
    try:
        from tft import tft_prompt
        return tft_prompt.meta_verified()
    except Exception:  # noqa: BLE001
        return False


# S136 T9: which source each prompt fact comes from. Live QA (s136, match run
# 20261025-153652, stage 2-2) had the coach name units the player did not have
# ("Krug A1 ... Warwick B3") and plan "hit 50g by 2-4" at 10 gold: the prompt
# read gold, HP, the board and the traits ONLY from the vision file, whose
# writer (tft/tft_live_analysis.py _write) emits no "gold" key, while the
# state dict the worker submits (tft/tft_state_reader.py _parse) held the OCR
# gold, the standalone EoG health and the EoG board - the source the D1 payload
# and /api/state show. The state dict is now the authority; the vision file
# is a fallback only, and its board units must be on the resolved set's roster.
_LIVE_DATA_FILE = Path(__file__).parent.parent / "data" / "tft_live_data.json"


def _live_data() -> dict:
    """The vision file, {} when absent / unreadable / not an object."""
    try:
        data = json.loads(_LIVE_DATA_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def _bounded_int(value, hi: int):
    """``value`` as an int in 0..hi, else None (bool, None, text, NaN)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or not (0 <= f <= hi):
        return None
    return int(f)


def _prompt_gold(state: dict, live: dict):
    """The reader's gold unless it says it has no read yet (``gold_known``
    False: OCR silent, the 0 is its default); then the vision gold; None =
    unknown, never a guessed 0."""
    if state.get("gold_known") is not False:
        gold = _bounded_int(state.get("gold"), 999)
        if gold is not None:
            return gold
    return _bounded_int(live.get("gold"), 999) or None


# tft/tft_state_reader.py _parse: the *_str default before any read.
_NO_READ_STR = "unavailable"


def _known_vital(state: dict, key: str, known_flag: str, lo: int, hi: int):
    """S136 T11: the reader's ``key`` for the coach payload; None = unknown.
    None while the reader flags it unread (``known_flag`` False: the value
    is its default, level 1 / gold 0) or when it is not an int in lo..hi.
    The payload wrote those defaults and the overlay painted them as fact
    ("LEVEL 1 / GOLD 0"); a READ gold of 0 stays 0."""
    if state.get(known_flag) is False:
        return None
    value = _bounded_int(state.get(key), hi)
    return value if value is not None and value >= lo else None


def _stale_standalone(state: dict) -> bool:
    """True for a standalone-source state whose per-round file is NOT
    positively this game's (tft/tft_standalone.py eog_matches_game: game id
    equal to the current LCU game id, written after the game started). Its
    board and HP may be a PREVIOUS game's (s136 T9 verifier: "Krug*3 ...,
    HP: 37" from a 120 s old file), so they are withheld, never shown."""
    return (state.get("data_source") == _STANDALONE_TAG
            and state.get("eog_match") is not True)


def _authoritative_board(state: dict) -> list:
    """The per-round EoG board the reader carries (tft/tft_state_reader.py
    _apply_standalone: [{"name", "api", "star", "items"}]); [] without one, or when
    the file is not positively this game's."""
    if _stale_standalone(state):
        return []
    board = state.get("board")
    if not isinstance(board, list):
        return []
    return [u for u in board
            if isinstance(u, dict) and isinstance(u.get("name"), str) and u["name"].strip()]


def _shared_name_traits(set_n: int) -> dict[str, str]:
    """Return {unit id: its traits} for the set's units that share a name."""
    # S144-R-243: Set 19 has two units called "Akali" (K/DA, True Damage).
    rows = _tft_set.load_cdragon(set_n).get("units")
    by_name: dict = {}
    for u in rows if isinstance(rows, list) else []:
        if not isinstance(u, dict):
            continue
        api, name, traits = u.get("apiName"), u.get("name"), u.get("traits")
        if isinstance(api, str) and isinstance(name, str):
            named = [t.encode("ascii", "ignore").decode("ascii").strip()
                     for t in (traits if isinstance(traits, list) else []) if isinstance(t, str)]
            by_name.setdefault(name, {})[api] = "/".join(t for t in named if t)
    return {api: text for forms in by_name.values() if len(forms) > 1
            for api, text in forms.items() if text}


def _fmt_board(units: list, shared: dict[str, str]) -> str:
    """One entry per board piece: ``Name (2-star) [items]``; a 1-star (or
    unreadable star) unit is untagged. S136 T14: the old ``Name*2`` had no
    legend and the model read it as two copies (live game: 2-star units given
    two slots in 55 of 102 outputs, 11 slots for 7 units). A unit in ``shared``
    (_shared_name_traits) also names its traits, and its star even at 1:
    ``Akali (K/DA, 1-star)``."""
    parts = []
    for u in units:
        star = u.get("star")
        text = u["name"]
        tags = [t for t in [shared.get(u.get("api"))] if t]
        if isinstance(star, int) and not isinstance(star, bool) and (star >= 2 or (tags and star == 1)):
            tags.append(f"{star}-star")
        if tags:
            text += f" ({', '.join(tags)})"
        items = [i for i in (u.get("items") or []) if isinstance(i, str) and i]
        if items:
            text += f" [{', '.join(items)}]"
        parts.append(text)
    return ", ".join(parts)


_VISION_PLACEHOLDERS = frozenset({"", "empty", "unknown", "spectating"})
_STAR_SUFFIX_RE = re.compile(r"\s*[1-3]\s*-?\s*(?:star|\*)\s*$", re.IGNORECASE)


def _vision_board(live: dict, set_n) -> list:
    """Vision board units on the resolved set's roster; placeholders and any
    name off the roster (or every name, with no roster) are dropped."""
    units = live.get("board_units")
    if not isinstance(units, list):
        return []
    roster: set = set()
    if set_n is not None:
        try:
            from tft import tft_set
            roster = {n.lower() for n in tft_set.roster(set_n)}
        except Exception:  # noqa: BLE001
            roster = set()
    kept = []
    for u in units:
        text = u.strip() if isinstance(u, str) else ""
        if text.lower() in _VISION_PLACEHOLDERS:
            continue
        base = _STAR_SUFFIX_RE.sub("", text.split("(")[0].strip()).strip().lower()
        if base in roster:
            kept.append(text)
        else:
            logger.debug("TFT prompt: vision board unit %r is not on the set %s "
                         "roster - dropped", text, set_n)
    return kept


FIELD_MAP = {
    "action":    "action",
    "board":     "board",
    "econ":      "econ",
    "rolldown":  "rolldown",
    "items":     "items",
    # LANE 8 CYCLE 30 (W1): the Set 17 prompt asks for "God pick:" and the
    # payload contract (core/coaching_payload.TftPayload.god_pick, and the
    # reset defaults in coaches/tft_coach.py) reads god_pick. FIELD_MAP knew
    # only "carousel", so the God pick line matched NO prefix, fell into the
    # continuation branch, and was appended to the PRECEDING field (items).
    # RM-845: the label is per set (tft/tft_prompt.py pick_label) - "God
    # pick" for a Realm of the Gods set, "Carousel" when the set's data names
    # carousel rounds, else "Pick". All three land in god_pick, the one key
    # the payload contract declares.
    "god pick":  "god_pick",
    "carousel":  "god_pick",
    "pick":      "god_pick",
    "placement": "placement",
    "upgrade":   "upgrade",
    "risk":      "risk",
}


# RM-840: one section of the RESOLVED set's meta file (tft/tft_set.py picks
# the set: live set id, then RC_TFT_SET, then the newest ingested set; PBE
# twin when comp_state.json says pbe and the set has one). Cached per
# (path, section), so a set change mid-process reads the new set's file
# instead of serving the first set forever. Before RM-840 both loaders were
# hard-wired to tft_set17_*.json and cached for the process lifetime.
_META_SECTION_CACHE: dict = {}


def _load_meta_section(section: str) -> dict:
    try:
        from tft import tft_set
        path = tft_set.meta_path(pbe=tft_set.pbe_flag())
    except Exception:  # noqa: BLE001
        return {}
    key = (str(path), section)
    if key not in _META_SECTION_CACHE:
        value = tft_set.load_json_file(path).get(section, {})
        _META_SECTION_CACHE[key] = value if isinstance(value, dict) else {}
    return _META_SECTION_CACHE[key]


def _load_trait_augment_data() -> dict:
    """Trait augment definitions of the resolved set (cached per meta path)."""
    return _load_meta_section("trait_augments")


def _load_double_up_rules() -> dict:
    """Double Up rules of the resolved set (cached per meta path)."""
    return _load_meta_section("double_up")


def _build_augment_context(items_str: str, trait_augments: dict, gods: bool = True) -> list:
    """
    Parse active augments from items_str and inject trait augment bonuses.
    Handles three augment name formats:
      1. Standard Heart/Crest/Crown: "Vanguard Heart", "Rogue Crest", "N.O.V.A. Crown"
      2. Reversed: "Heart of Vanguard", "Crest of Rogue"
      3. Realm of the Gods boon: "Soraka God of Stars - Giant's Belt", "Aurelion Sol God of Wonders - Trait Quest"
         - only when ``gods`` (RM-845: the resolved set's meta records that mechanic)
    Returns a list of prompt lines describing each active trait augment and its decision impact.
    """
    if not items_str or not trait_augments:
        return []

    lines = []
    augment_keywords = [p.strip() for p in items_str.split(",") if p.strip()]
    if not augment_keywords:
        return []

    matched_augments = []
    for aug_name in augment_keywords:
        aug_lower = aug_name.lower()

        # Skip clearly non-augment strings
        if len(aug_lower) < 4:
            continue

        # Realm of the Gods boon format: "[God] God of [Domain] - [Item/Effect]"
        # These provide item components, not trait bonuses  -  note them but skip DB match
        if gods and (" god of " in aug_lower or " god " in aug_lower):
            item_part = ""
            if " - " in aug_name:
                item_part = aug_name.split(" - ", 1)[1].strip()
            if item_part:
                lines_buf = [
                    f"  [GOD BOON] {aug_name}",
                    f"    Effect: Provides {item_part} component/item  -  equip on priority carry immediately.",
                ]
                if "trait quest" in aug_lower:
                    lines_buf.append("    Decision: Trait Quest boon  -  activate your dominant trait at max breakpoint to trigger bonus.")
                matched_augments.append(("_god_boon", aug_name, lines_buf))
            continue

        # Try trait augment DB match (Heart/Crest/Crown)
        for trait_name, variants in trait_augments.items():
            if trait_name.startswith("_"):
                continue
            for variant_key, aug_data in variants.items():
                if not isinstance(aug_data, dict):
                    continue
                trait_lower = trait_name.lower()
                variant_lower = variant_key.lower()
                # Match forward ("Vanguard Heart") and reverse ("Heart of Vanguard")
                if ((trait_lower in aug_lower and variant_lower in aug_lower) or
                        (variant_lower in aug_lower and trait_lower in aug_lower)):
                    matched_augments.append((trait_name, variant_key, aug_data))
                    break

    if not matched_augments:
        return []

    lines.append("ACTIVE AUGMENTS  -  DECISION IMPACT:")
    for entry in matched_augments:
        if entry[0] == "_god_boon":
            lines.extend(entry[2])
            continue
        trait_name, variant_key, aug_data = entry
        tier = aug_data.get("tier", "unknown").upper()
        category = aug_data.get("category", "")
        effect = aug_data.get("effect", "")
        decision_note = aug_data.get("decision_note", "")
        impact = aug_data.get("impact", 1)
        best_holders = aug_data.get("best_holders", [])
        pivot = aug_data.get("pivot_threshold", "")
        impact_label = {1: "minor", 2: "notable", 3: "comp-shifting", 4: "WIN-CONDITION"}.get(impact, "")
        lines.append(f"  [{tier}] {trait_name} {variant_key} ({category}, impact={impact_label}): {effect}")
        if decision_note:
            lines.append(f"    Decision: {decision_note}")
        if best_holders:
            lines.append(f"    Best holders: {', '.join(best_holders)}")
        if pivot:
            lines.append(f"    Pivot threshold: {pivot}")

    return lines


def _roll_odds_lines(level: int, set_n: int) -> list[str]:
    """Return the prompt's roll-odds lines for this level and the next one."""
    # S144-R-94: the client's cap (L10, see max_level_for_stage) has no next
    # level to state, but it still has its own odds. A level the set's table
    # lacks gets no line, and never another set's row.
    from tft.tft_data import odds_level_verified, tier_odds_for_set
    odds = tier_odds_for_set(set_n) or {}
    out = []
    for lv in (level, level + 1) if level < 10 else (level,):
        row = odds.get(lv)
        if row:
            # S156: only a row read off the live HUD is stated as fact.
            tag = "" if odds_level_verified(lv, set_n) else " [unverified: not read in client]"
            shares = "  ".join(f"{c}c={v:.0%}" for c, v in row.items() if v > 0)
            out.append(f"Roll odds at Lv{lv}: {shares}{tag}")
    return out


def _build_prompt(state: dict) -> str:
    level     = state.get("level", 1)
    stage     = state.get("stage", 1)
    rnd       = state.get("round", 1)
    streak    = state.get("streak", 0)
    event     = state.get("round_event", "pvp")
    is_car    = state.get("is_carousel", False)
    tempo     = state.get("tempo_note", "")
    kills     = state.get("kills", 0)
    deaths    = state.get("deaths", 0)
    alive     = state.get("alive_others", 7)
    dead      = state.get("dead_others", 0)
    items_str = state.get("items_str", "none")
    variant   = state.get("variant", "standard")
    streak_str = (f"{'WIN+' if streak > 0 else 'LOSS'}{streak}  "
                  f"Rounds won/lost: {kills}/{deaths}"
                  if streak and state.get("streak_known") is True else "unknown")

    # RM-845: set-specific wording follows the resolved set's data, and the
    # meta's opinion sections are read only from a verified meta.
    _gods = _set_has_gods()
    _pick_noun = "God boon" if _gods else "carousel"
    _verified = _meta_verified()
    # S134: roll odds and XP come from the resolved set's own tables, resolved
    # once here. Importing tft_data.TIER_ODDS directly sent a Set 17 game
    # (revival queue 6110) the Set 18 odds.
    _set_n = _resolved_set()

    round_type = "CAROUSEL" if is_car else ("PVE" if event == "pve" else "PVP")
    # S156: the client's level cap is 10 (Set 18 HUD showed L10 as the max
    # state, QA 20261025-081234), so the late stages no longer say 9.
    max_level_for_stage = {1: 3, 2: 5, 3: 6, 4: 8, 5: 9, 6: 10, 7: 10}.get(stage, 10)

    # S136 T9: the state dict is the authority (see _LIVE_DATA_FILE); the
    # vision file fills only what the reader lacks.
    _ld = _live_data()
    _auth_board = _authoritative_board(state)
    if _auth_board:
        # The EoG board supersedes the vision board panel read, and the
        # traits / comp derived from that same read (QA 2-1: eight traits
        # listed, none active).
        _live_board = _fmt_board(_auth_board, _shared_name_traits(_set_n))
        _board_n = len(_auth_board)
        _live_traits = ""
    else:
        _vis_units = _vision_board(_ld, _set_n)
        _live_board = ", ".join(_vis_units)
        _board_n = len(_vis_units)
        _live_traits = ", ".join(str(t) for t in (_ld.get("traits_active") or []) if t)
    _live_augments = _ld.get("augments") or []
    if not isinstance(_live_augments, list):
        _live_augments = []
    _live_gold = _prompt_gold(state, _ld)
    # The reader's health (Live Client / EoG, its OCR fallback); a vision HP
    # is never shown as player HP (QA: vision 35, every player at 100), nor
    # a per-round file's HP that is not positively this game's.
    _hp = None if _stale_standalone(state) else _bounded_int(state.get("health"), 100)
    hp_display = _hp if _hp is not None else "unknown"  # S135: never "HP: None"
    gold_display = _live_gold if _live_gold is not None else "unknown"
    # The reader's level is its default 1 until the Live Client or OCR reads
    # one (``level_known`` False): "unknown", and no XP / odds built on it.
    _level_known = state.get("level_known") is not False
    level_display = level if _level_known else "unknown"

    # Resolve partner HP for Double Up
    _partner_hp = _ld.get("partner_hp", state.get("partner_hp"))

    lines = [
        f"=== Stage {stage}-{rnd} | Level {level_display} | Round type: {round_type} ===",
        f"Game time: {int(state.get('game_time_s', 0)//60)}:{int(state.get('game_time_s', 0)%60):02d}",
        f"HP: {hp_display}  Gold: {gold_display}",
        f"Streak: {streak_str}",
    ]

    # S135 verifier 4b: the standalone source serves None while the lobby's
    # start-of-game placeholders make the count unknowable; say so rather
    # than a number ("Players alive: 1 (8 eliminated)" read as GAME OVER).
    def _is_count(v) -> bool:
        return isinstance(v, int) and not isinstance(v, bool)
    _counts_known = _is_count(alive) and _is_count(dead)
    if _counts_known:
        # Round 2: the local player adds 1 alive only when KNOWN alive
        # (is_dead False); an eliminated local adds 1 eliminated instead. The
        # standalone source's lobby-wide players_alive (the one rule) wins.
        _local_dead = state.get("is_dead") is True
        _lobby_alive = state.get("players_alive")
        alive_total = (_lobby_alive if _is_count(_lobby_alive)
                       else alive + (1 if state.get("is_dead") is False else 0))
        dead_total = dead + (1 if _local_dead else 0)
    if variant == "double_up":
        partner_hp_str = str(int(_partner_hp)) if _partner_hp is not None else "?"
        if _counts_known:
            player_count = alive_total
            team_count = (player_count + 1) // 2
            lines.append(f"Players alive: {player_count} ({team_count} teams) | Your HP: {hp_display} | Partner HP: {partner_hp_str}")
        else:
            lines.append(f"Players alive: unknown (lobby HP not readable yet) | Your HP: {hp_display} | Partner HP: {partner_hp_str}")
        if _partner_hp is not None:
            if int(_partner_hp) < 25:
                lines.append(f"[!]  PARTNER HP CRITICAL ({_partner_hp})  -  donate tank unit immediately")
            elif int(_partner_hp) < 35:
                lines.append(f"Partner HP low ({_partner_hp})  -  consider donating frontline unit")
    elif _counts_known:
        lines.append(f"Players alive: {alive_total} ({dead_total} eliminated)")
    else:
        lines.append("Players alive: unknown (lobby HP not readable yet)")

    lines += [
        f"Board size: {level_display} units | Grid: Row 4=FRONTLINE(enemy side), Row 1=BACKLINE(bench side), Col 1=left Col 7=right",
        f"Max feasible level this stage: {max_level_for_stage}",
    ]

    if _live_traits:
        lines.append(f"Active traits: {_live_traits}")
    if _live_board:
        lines.append(f"Board units: {_live_board}")
        # S136 T14: the count, one slot per unit, and what a star tag means.
        # Only the EoG board leaves a 1-star unit untagged; vision leaves an
        # unread star untagged too, so it makes no 1-star claim.
        _legend = '"2-star" = star level, not copies'
        if _auth_board:
            _legend += "; untagged = 1-star"
        lines.append(f"Units on board: {_board_n} (one slot each; {_legend})")

    #  -  -  Augment context  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -
    # Build augment string from live data or items_str
    _aug_str = ""
    if _live_augments:
        _aug_str = ", ".join(str(a) for a in _live_augments if a)
    elif items_str and items_str != "none":
        _aug_str = items_str

    # Inject trait augment decision data (verified meta only - the ratings
    # in this section were third-party until RM-846 emptied it)
    trait_augment_db = _load_trait_augment_data() if _verified else {}
    augment_context_lines = _build_augment_context(_aug_str, trait_augment_db, gods=_gods)
    if augment_context_lines:
        lines.append("")
        lines.extend(augment_context_lines)

    # XP context for leveling decisions. The tables are keyed by the CURRENT
    # level (the HUD "x/68" denominator); reading level + 1 was one level off
    # (S134). Buys round UP: 10 XP is 3 buys, not 2.
    from tft.tft_data import XP_BUY_COST, xp_table_verified, xp_to_next_level
    xp_needed = (xp_to_next_level(level, _set_n)
                 if _set_n is not None and _level_known else None)
    if xp_needed and level < 10:
        buys = -(-xp_needed // XP_BUY_COST)
        # S156: a table that was not read off the client HUD is said to be
        # unverified, never stated as fact (only Set 18's was read).
        _xp_tag = "" if xp_table_verified(_set_n) else " [unverified: not read in client]"
        lines.append(f"XP to Lv{level + 1}: {xp_needed}XP = {buys} buys ({buys * XP_BUY_COST}g at {XP_BUY_COST}g each){_xp_tag}")

    # Interest context from the resolved gold (reader first, vision fallback)
    if _live_gold and _live_gold > 0:
        _interest = min(5, int(_live_gold) // 10)
        lines.append(f"Current gold: {int(_live_gold)}g | Interest: +{_interest}g/round | {'AT CAP' if _interest >= 5 else f'Next bracket: {(_interest+1)*10}g'}")

    if is_car:
        lines.append(f"CAROUSEL ROUND: Do NOT suggest rolling or leveling  -  only {_pick_noun} pick advice.")
        _comp = "" if _auth_board else str(_ld.get("comp", "") or "")
        if _comp or _live_traits:
            lines.append(f"Current comp: {_comp}  Active traits: {_live_traits}")
            lines.append(f"{_pick_noun.capitalize()} advice: recommend completed items for this carry, or emblems for active traits.")

    if event == "pve":
        lines.append("PVE ROUND: No opponent to position against  -  focus on econ/leveling decisions.")
    if tempo:
        lines.append(f"Milestone: {tempo}")

    if variant == "hyper_roll":
        lines += [
            "",
            "MODE: HYPER ROLL  -  Gold cap 10g. No interest economy. Roll every round.",
            "Hyper Roll rules: ALWAYS roll  -  never save gold. Prioritize 3-starring cheap units.",
            "Win condition: 3-star a 1-2 cost carry ASAP. Reroll aggressively every round.",
        ]
    elif variant == "double_up":
        du_rules = _load_double_up_rules() if _verified else {}
        coord_signals = du_rules.get("coordination_signals", {})
        if not isinstance(coord_signals, dict):
            coord_signals = {}
        lines += [
            "",
            "MODE: DOUBLE UP  -  Playing with a partner. Shared HP pool.",
            "Coordination: ONE player AD carry, ONE player AP carry. Do not contest partner reroll targets.",
            "Donation rule: Send overflow units + 2nd tank if partner HP < 30.",
        ]
        if coord_signals:
            lines.append("Donation signals: " + " | ".join(f"{k}: {v}" for k, v in list(coord_signals.items())[:3]))

    # S136 T9: items_str is the Live Client's me.items; the standalone source
    # has none, so its "none" is a default, not a read (QA 2-1: "items: none
    # yet" while Xayah held Sparring Gloves). The EoG board carries the
    # equipped items, so with it "none" is never claimed.
    _items_line = items_str
    if _auth_board and items_str in ("", "none"):
        _items_line = "unknown (equipped items are listed on Board units)"
    lines += [
        "",
        f"Your items/augments: {_items_line}",
    ]

    #  -  -  Selected comp context (from overlay comp selector)  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -
    try:
        # Phase 7 P1-A PBE-aware meta path; RM-840: the set comes from
        # tft/tft_set.py, never a hard-wired tft_set17_*.json.
        from tft import tft_set as _ts
        _cs = _ts.comp_state()
        _meta_file = _ts.meta_path(_set_n, pbe=_ts.pbe_enabled(_cs))
        if _cs and _meta_file.exists():
            _comp_name = _cs.get("selected", "")
            _ignore_emb = _cs.get("ignore_emblems", False)
            # RM-845: a comp is cited only from a verified meta. On a
            # skeleton (Set 17 and 18 since RM-846) a stale comp_state
            # selection adds no line, so no comp plan is borrowed or invented.
            if _comp_name and _verified:
                _meta = _ts.load_json_file(_meta_file)
                _comps = _meta.get("comps")
                _cd = _comps.get(_comp_name, {}) if isinstance(_comps, dict) else {}
                if _cd and isinstance(_cd, dict):
                    _lvplan = _cd.get("level_plan", "")
                    _gplan  = _cd.get("gameplan", "")
                    _core   = ", ".join(_cd.get("core_units", [])[:5])
                    _lv9    = ", ".join(_cd.get("lv9", [])[:9])
                    _aug    = _cd.get("augment_advice", {})
                    _items_d= _cd.get("items", {})
                    _pivot  = _cd.get("pivot_conditions", "")
                    # Build comp section
                    lines.append("")
                    lines.append(f"SELECTED COMP: {_comp_name}")
                    if _lvplan: lines.append(f"  Level plan: {_lvplan}")
                    if _gplan:  lines.append(f"  Gameplan: {_gplan}")
                    if _core:   lines.append(f"  Core units: {_core}")
                    if _lv9:    lines.append(f"  Lv9 board: {_lv9}")
                    if _pivot:  lines.append(f"  Pivot trigger: {_pivot}")
                    # BIS items per carry
                    _built = _cs.get("built_items", {})
                    if _built:
                        _bl = [f"{k}: {v}" for k,v in _built.items() if v]
                        if _bl:
                            lines.append(f"  BUILT ITEMS (equipped): {' | '.join(_bl[:6])}")
                            lines.append("  Do NOT re-recommend already-built items.")
                    if _items_d and not _cs.get("ignore_emblems", False):
                        _bis_lines = []
                        for _u, _ui in list(_items_d.items())[:4]:
                            _bis = ", ".join((_ui.get("bis") or [])[:3])
                            if _bis: _bis_lines.append(f"{_u}: {_bis}")
                        if _bis_lines:
                            lines.append(f"  BIS items: {' | '.join(_bis_lines)}")
                    # Phase 7 P2-A: suppress emblem advice when ignore_emblems=True
                    _ignore_emb = _cs.get("ignore_emblems", False)

                    # Augment priorities
                    if _aug and not _ignore_emb:
                        _pris = ", ".join((_aug.get("prismatic") or [])[:3])
                        _gold = ", ".join((_aug.get("gold") or [])[:3])
                        if _pris: lines.append(f"  Prismatic augments: {_pris}")
                        if _gold: lines.append(f"  Gold augments: {_gold}")
                    # Pivot advice vs current board
                    if _live_traits and _comp_name:
                        _ct_lower = _live_traits.lower()
                        _expected_traits = [t.lower() for t in (_cd.get("core_units", []) or [])]
                        lines.append("  Tailor all advice (Board/Items/Econ/Upgrade) to this comp.")
                        lines.append(f"  If current traits diverge significantly from {_comp_name}, advise pivot in Upgrade field.")
    except Exception:  # noqa: BLE001
        pass

    # Roll odds of the resolved set; none for a set RC has no table for.
    odds_lines = _roll_odds_lines(level, _set_n) if _set_n is not None and _level_known else []
    if odds_lines:
        lines += ["", *odds_lines]

    return "\n".join(lines)


_LEVEL_9_RE = re.compile(r"\blevel 9\b", re.IGNORECASE)
# A round the prompt allows Lv9 at (tft/tft_prompt.py `_RULES`: Lv9@5-1+).
_LEVEL_9_ROUND_RE = re.compile(r"\b[5-7]-[1-7]\b")
_LEVEL_9_STAGE = 5


def _clamp_level_advice(fields: dict, stage: int) -> None:
    """Replace level advice that comes before its stage, in place."""
    # S144-R-99: the stage was read from a key nothing had set yet, so this ran
    # as stage 0 and rewrote correct LEVEL 7 / 8 / 9 advice at every stage. Text
    # that plans level 9 for a stage 5+ round is correct earlier and is kept.
    action = fields.get("action", "")
    if "LEVEL 9" in action and stage < _LEVEL_9_STAGE:
        fields["action"] = "LEVEL 8" if stage == _LEVEL_9_STAGE - 1 else "PLAY STRONGEST BOARD"
    elif ("LEVEL 8" in action or "LEVEL 7" in action) and stage < 3:
        fields["action"] = "PLAY STRONGEST BOARD"

    if stage < _LEVEL_9_STAGE:
        for key in ("econ", "rolldown", "upgrade"):
            # Only a field the reply had: an added key would hide an unparsed
            # reply from the empty-fields guard in _write_fields.
            if key in fields and not _LEVEL_9_ROUND_RE.search(fields[key]):
                fields[key] = _LEVEL_9_RE.sub("hold", fields[key])


def _parse_response(text: str, *, gods: bool | None = None, stage: object = None) -> dict:
    """Model reply -> payload fields. ``gods`` None = the resolved set's
    (RM-845): only a Realm of the Gods set rewrites "carousel" to "God boon".
    ``stage`` not 1-7 (None, 0) = unknown: no level advice is clamped."""
    if gods is None:
        gods = _set_has_gods()
    fields      = {}
    current_key = None
    current_val = []

    text = re.sub(r"\*{1,3}(.*?)\*{1,3}", r"\1", text)

    for line in text.strip().splitlines():
        s = line.strip()
        if not s:
            continue
        matched = False
        for prefix, key in FIELD_MAP.items():
            if s.lower().startswith(prefix + ":"):
                if current_key:
                    fields[current_key] = " ".join(current_val).strip()
                current_key = key
                current_val = [s[len(prefix)+1:].strip()]
                matched = True
                break
        if not matched and current_key:
            current_val.append(s)

    if current_key:
        fields[current_key] = " ".join(current_val).strip()

    _CUTOFF = ("---", "**context", "**reasoning", "context:",
               "reasoning:", "note:", "explanation:")
    _BANNED  = ("placeholder", "<placeholder>", "[placeholder]",
                "blank", "n/a", "<none>", "[none]")
    for key, raw_val in list(fields.items()):
        if not raw_val:
            continue
        val = re.sub(r"\*{1,3}(.*?)\*{1,3}", r"\1", raw_val)
        lower = val.lower()
        if lower.strip() in _BANNED:
            fields[key] = ""
            continue
        for marker in _CUTOFF:
            idx = lower.find(marker)
            if idx > 10:
                val = val[:idx].rstrip(" .-")
                lower = val.lower()
        if len(val) > 150:
            val = val[:147].rstrip() + "..."
        fields[key] = val.strip()

    if "action" in fields:
        fields["action"] = re.sub(r"[^A-Z0-9 /]", "",
                                   fields["action"].upper()).strip()

    # Strip "contested" from all fields
    for _fkey in list(fields.keys()):
        _fval = fields.get(_fkey, "")
        if isinstance(_fval, str) and "contested" in _fval.lower():
            for _cw in ["heavily contested", "highly contested", "contested", "Contested"]:
                _fval = _fval.replace(_cw, "uncertain")
            fields[_fkey] = _fval

    # A Realm of the Gods set has no carousel: replace "carousel" with
    # "God boon". RM-845: ONLY for such a set - this ran for every set, so it
    # rewrote real carousel advice in a Set 18 game.
    if gods:
        for _fk2 in list(fields.keys()):
            _fv2 = fields.get(_fk2, "")
            if isinstance(_fv2, str) and "carousel" in _fv2.lower():
                _fv2 = _fv2.replace("carousel", "God boon").replace("Carousel", "God boon").replace("CAROUSEL", "GOD BOON")
                fields[_fk2] = _fv2
        if fields.get("action", "").upper() in ("CAROUSEL PICK", "CAROUSEL"):
            fields["action"] = "GOD BOON"

    known_stage = _bounded_int(stage, STAGE_MAX)
    if known_stage:
        _clamp_level_advice(fields, known_stage)
    return fields


# S144-R-102: serializes the engine's data-file writes against shutdown().
# Held only across file I/O, never across the model call (self._lock is).
_DATA_FILE_LOCK = threading.Lock()


class TftCoachEngine:
    # S144-R-102: set by shutdown(); a closed engine publishes nothing more.
    _closed = False
    # True once this engine's advice or status is in the data file.
    _published = False

    def __init__(self, data_file: Path, debug: bool = False) -> None:
        self._data_file   = data_file
        self._debug       = debug
        self._lock        = threading.Lock()
        self._last_call   = 0.0
        self._last_round  = (0, 0)
        self._last_fields: dict = {}

        # ENV-APIKEY (s112): the ONE shared lookup (env first VALID, then the
        # repo-root key file), replacing a private `env or _read_key_file()`.
        api_key = anthropic_key.read_anthropic_key()
        self._client = anthropic.Anthropic(api_key=api_key, base_url="https://api.anthropic.com") if api_key else None

        cfg_path = Path(__file__).parent.parent / "config" / "coach_settings.json"
        self._model      = "claude-haiku-4-5-20251001"
        self._debounce_s = 45.0   # raised from 15s  -  fires once per round + max 1 urgent/30s
        self._timeout    = 20
        self._max_tokens = 600    # reduced from 800  -  9 short fields don't need more
        if cfg_path.exists():
            try:
                self._apply_config(json.loads(cfg_path.read_text(encoding="utf-8")))
            except Exception as exc:  # noqa: BLE001
                logger.warning("coach_settings.json unreadable, using defaults: %s", exc)

        # LANE 8 CYCLE 30 (W7): this line used to say "ready" unconditionally.
        # With no API key `submit()` returns immediately at every call, so a
        # key-less box logged a healthy start and then silently never coached -
        # byte-identical, from outside, to a working engine.
        if self._client is None:
            logger.warning(
                "TftCoachEngine DISABLED: no API key (checked ANTHROPIC_API_KEY "
                "and API-Key-Claude.txt) - TFT text coaching will not run")
        else:
            logger.info("TftCoachEngine ready [v3-trait-augments] (model=%s debounce=%.0fs)",
                        self._model, self._debounce_s)

    def _apply_config(self, cfg: dict) -> None:
        """Adopt coach_settings.json values, rejecting anything unusable.

        LANE 8 CYCLE 30 (W9): these were adopted verbatim. A string
        `debounce_seconds` made `(now - self._last_call) < self._debounce_s`
        raise TypeError out of submit() and into the TFT poll loop; a
        non-positive `max_tokens` or `timeout` is refused by the API on every
        call. A bad config value degrades to the default, loudly.
        """
        if not isinstance(cfg, dict):
            logger.warning("coach_settings.json is not an object, using defaults")
            return

        def _num(key, current, *, minimum, maximum, cast):
            if key not in cfg:
                return current
            val = cfg[key]
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                logger.warning("coach_settings.%s must be a number, got %r - keeping %r",
                               key, val, current)
                return current
            if not (minimum <= val <= maximum):
                logger.warning("coach_settings.%s out of range [%s, %s], got %r - keeping %r",
                               key, minimum, maximum, val, current)
                return current
            return cast(val)

        model = cfg.get("model", self._model)
        if isinstance(model, str) and model.strip():
            self._model = model
        elif "model" in cfg:
            logger.warning("coach_settings.model must be a non-empty string, got %r - keeping %r",
                           model, self._model)

        self._debounce_s = _num("debounce_seconds", self._debounce_s,
                                minimum=0, maximum=3600, cast=float)
        self._timeout    = _num("timeout", self._timeout,
                                minimum=1, maximum=600, cast=float)
        self._max_tokens = _num("max_tokens", self._max_tokens,
                                minimum=1, maximum=8192, cast=int)

    @staticmethod
    def _coerce_hp(value):
        """One definition of a usable vision HP reading, shared by the urgency
        gate and the rendered payload.

        LANE 8 CYCLE 30 (W10): submit() accepted a STRING hp for the urgency
        decision while _write_fields rejected it for the payload, so the two
        halves disagreed about the same file; and _write_fields' isinstance
        check accepted a BOOL, because bool subclasses int, rendering
        `"hp": true` as 1 HP (critical).
        """
        if isinstance(value, bool) or value is None:
            return None
        try:
            hp = float(value)
        except (TypeError, ValueError):
            return None
        if not (0 < hp <= 100):
            return None
        return int(hp)

    def _vision_hp(self, loader=None):
        """Read hp from data/tft_live_data.json, or None if unusable."""
        try:
            data = loader() if loader is not None else _live_data()
            if not isinstance(data, dict):
                return None
            return self._coerce_hp(data.get("hp"))
        except Exception:  # noqa: BLE001
            return None

    def _resolve_hp(self, state: dict, default: int | None = 100) -> int | None:
        """The state reader's HP wins (Live Client / standalone EoG health,
        its OCR fallback; never a per-round file that is not positively this
        game's), then vision, then the default. S136 T9: vision won
        first, so a vision read of 35 with every player at 100 (QA run
        20261025-153652) reached the payload and the urgency gate.
        The payload passes ``default=None`` (S136 T11: unknown is null, never
        a painted 100); submit()'s urgency gate keeps 100 = not critical."""
        api = None if _stale_standalone(state) else self._coerce_hp(state.get("health"))
        if api is not None:
            return api
        vision = self._vision_hp()
        if vision is not None:
            return vision
        return default

    def submit(self, state: dict) -> None:
        if not self._client or self._closed:
            return
        now       = time.time()
        sr        = (state.get("stage", 0), state.get("round", 0))
        # Use vision HP for urgency check when API health is unavailable
        hp = self._resolve_hp(state)
        new_round = sr != self._last_round
        # Urgent: HP critical, but cap at one call per 30s to prevent end-game burst
        urgent    = hp <= 30 and (now - self._last_call) >= 30.0

        if new_round:
            pass  # new round always fires once
        elif urgent:
            pass  # HP critical fires at most every 30s
        elif (now - self._last_call) < self._debounce_s:
            return

        self._last_round = sr
        self._last_call  = now
        threading.Thread(target=self._run_safe, args=(state,),
                         daemon=True, name="TftCoach").start()

    def reset_state(self) -> None:
        self._last_round  = (0, 0)
        self._last_call   = 0.0
        self._last_fields = {}
        # Phase 6 Step 2 Fix 7: write blank TFT coaching artifact on reset
        # so stale TFT advice from the previous game is not visible.
        # RM-292 (d): the blank is the declared TftPayload shape, not a
        # hand-copied literal. Its numbers are overlay-neutral (0), where the
        # literal's level 1 pinned the dashboard level and its stage 1 fed
        # performance_tracker's stage fallback a stage nobody measured.
        # alive_others is not declared (an undeclared key's default is its
        # own decision), so the blank omits it and save_tft_rating keeps its
        # .get default of 7 - the same placement the old literal produced.
        try:
            atomic_write_json(self._data_file, tft_blank_payload())
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to reset TFT coaching data: %s", exc)

    def shutdown(self) -> None:
        """Close the engine for good and clear what it published.

        The game-end path blanks the data file before it stops the worker, so
        advice written between the two would stay up in the lobby. A model
        call still running is not waited for: its write is dropped. An engine
        that published nothing leaves the file alone, because a late teardown
        can overlap the next game.
        """
        with _DATA_FILE_LOCK:
            self._closed = True
            if self._published:
                try:
                    atomic_write_json(self._data_file, tft_advice_payload())
                    self._published = False
                except OSError as exc:
                    logger.warning("Last game's TFT advice not cleared: %s", exc)
        logger.info("TftCoachEngine shutdown")

    def _publish(self, payload: dict) -> bool:
        """Write payload to the data file; False when the engine is closed."""
        with _DATA_FILE_LOCK:
            if self._closed:
                logger.debug("TFT coach call outlived its game - not published")
                return False
            atomic_write_json(self._data_file, payload)
            self._published = True
        return True

    def _run_safe(self, state: dict):
        if not self._lock.acquire(blocking=False):
            logger.debug("TFT coach busy  -  skipping")
            return
        try:
            self._run(state)
        except Exception as exc:  # noqa: BLE001
            # Raw exception goes to the log only - the risk field rendered by
            # _write_status is user-facing, so degrade to a friendly message.
            logger.error("TFT coach error: %s", exc)
            self._write_status("Coaching paused - retrying")
        finally:
            self._lock.release()

    def _run(self, state: dict):
        # Spend-gate: TFT Anthropic calls off via Settings kill-switch.
        # LANE 8 CYCLE 30 (W8): this used to `pass` on any failure, so a
        # broken cost_tracker import turned the operator's spend kill-switch
        # into a no-op and the paid call went out anyway. Fail CLOSED.
        try:
            from core.cost_tracker import get_tracker as _gt
            if _gt().gate_disabled("tft"):
                return
        except Exception as exc:  # noqa: BLE001
            logger.error("TFT spend-gate unavailable, refusing to call: %s", exc)
            return
        t0     = time.time()
        prompt = _build_prompt(state)
        if self._debug:
            logger.debug("TFT prompt:\n%s", prompt)

        # LANE 8 CYCLE 30 (W6): self._timeout was assigned twice and read
        # nowhere, so this call carried only the SDK default. _run_safe holds
        # self._lock across it, so one hung request wedged the TFT coach and
        # every later submit logged "busy - skipping" for the duration.
        response = self._client.messages.create(
            model      = self._model,
            max_tokens = self._max_tokens,
            timeout    = self._timeout,
            system     = [{"type": "text", "text": _system_prompt(),
                           "cache_control": {"type": "ephemeral"}}],
            messages   = [{"role": "user", "content": prompt}],
        )
        # AUDIT 2026-05-23 (cost-trace gap C): feed cost_tracker. POLLING
        # cadence (45s debounce) - the biggest untracked HAIKU lane.
        try:
            from core.cost_tracker import record_anthropic_response
            record_anthropic_response(response, model=self._model, purpose="tft_coach")
        except Exception as exc:  # noqa: BLE001
            logger.debug("cost_tracker record: %s", exc)
        latency = int((time.time() - t0) * 1000)
        raw     = response.content[0].text
        logger.info("TFT coach response in %dms", latency)
        if self._debug:
            logger.debug("TFT response:\n%s", raw)
        self._write_fields(raw, state)

    def _write_fields(self, raw: str, state: dict):
        fields = _parse_response(raw, stage=state.get("stage"))
        # LANE 8 CYCLE 30 (W5): `fields["_stage_round"]` used to be assigned
        # HERE, one line above the guard, so `not fields` could never be true
        # and the guard below was dead code. An unparseable response therefore
        # blanked every field on the overlay instead of retaining the last good
        # advice, and the diagnostic warning never once fired.
        if not fields:
            logger.warning("TFT: no fields parsed from response (first 200 chars): %s",
                           raw[:200].replace("\n", " | "))
            return
        fields["_stage_round"] = state.get("stage_round", "")

        _WATCH = ("action", "board", "econ", "rolldown", "items",
                  "god_pick", "placement", "upgrade", "risk")
        if self._last_fields:
            changed = any(fields.get(k) != self._last_fields.get(k) for k in _WATCH)
            if not changed:
                logger.debug("TFT: advice unchanged, skipping overlay write")
                return

        # Resolve HP: the reader's health, fallback vision (S136 T9). S136 T11:
        # an unknown HP / level / gold is null (None), never the placeholder
        # 100 / 1 / 0 the overlay painted as fact; the same signals the prompt
        # reads (level_known / gold_known, _stale_standalone).
        _out_hp = self._resolve_hp(state, default=None)

        output = {
            "mode":         "tft",
            "game_time_s":  state.get("game_time_s",  0),
            "stage":        state.get("stage",         1),
            "round":        state.get("round",         1),
            "level":        _known_vital(state, "level", "level_known", 1, 10),
            "gold":         _known_vital(state, "gold", "gold_known", 0, 999),
            "health":       _out_hp,
            "stage_round":  state.get("stage_round",   ""),
            "kills":        state.get("kills",         0),
            "deaths":       state.get("deaths",        0),
            "alive_others": state.get("alive_others",  7),
            "items_str":    state.get("items_str",     ""),
            "traits_str":   state.get("traits_str",    ""),
            # S136 T11 UI audit: the reader's no-read "unavailable" is no
            # board; web/js/lib/overlay_tft.js parseBoardStr painted it as a
            # unit chip ("unavailable", board count 1) with no per-round file.
            "board_str":    ("" if state.get("board_str") == _NO_READ_STR
                             else state.get("board_str", "")),
            "bench_str":    state.get("bench_str",     ""),
            "shop_str":     state.get("shop_str",      ""),
            "variant":      state.get("variant",       "standard"),
            "partner_hp":   state.get("partner_hp"),
            "action":       fields.get("action",       ""),
            "board":        fields.get("board",        ""),
            "econ":         fields.get("econ",         ""),
            "rolldown":     fields.get("rolldown",     ""),
            "items":        fields.get("items",        ""),
            "god_pick":     fields.get("god_pick",     ""),
            "placement":    fields.get("placement",    ""),
            "upgrade":      fields.get("upgrade",      ""),
            "risk":         fields.get("risk",         ""),
        }

        try:
            if not self._publish(output):
                return
            # S144-Q-542: only advice that landed counts as already shown.
            self._last_fields = dict(fields)
            logger.debug("TFT coaching data written (%d fields)", len(fields))
            # arch: phase 3 step 1.1 - write TFT coaching timestamp only after payload write succeeds
            # Mirrors SR/ARAM/Arena/Brawl successful-write semantics.
            try:
                from core.coaching_timestamps import write_coaching_ts as _wcts
                _wcts("tft")
            except Exception:  # noqa: BLE001
                pass  # non-fatal
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to write TFT coaching data: %s", exc)

    def _write_status(self, msg: str):
        """Degraded-mode payload. `msg` is ALWAYS a friendly string chosen by
        the caller - never raw API error text (CLAUDE.md "Error Handling").

        LANE 8 CYCLE 30 (RM-211): this wrote the polled destination DIRECTLY -
        no scratch file, no rename - so a poller mid-read saw a truncated
        artifact. The sibling PBE engine (deleted by RM-292 (b), 2026-10-25)
        had carried the atomic fix since 2026-04-27; the audit that fixed the
        twin missed the LIVE engine.

        RM-292 (d): the keys are the ADVICE shape (core.coaching_payload
        ``tft_advice_payload``: mode, action and the advice strings), the
        same shape as the disabled placeholder. This docstring used to say
        they "mirror the reset payload"; they never did, and they must not:
        this write lands MID-GAME, and a numeric seed key would render as 0
        on the dashboard wherever the live value is absent.
        """
        # S144-Q-542: the status replaces the advice, so the next reply is
        # written even when it repeats the last one.
        self._last_fields = {}
        try:
            payload = tft_advice_payload(action="ERROR", risk=msg)
            self._publish(payload)
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to write TFT status payload: %s", exc)
