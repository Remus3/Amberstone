"""Post Game Review "last match" builders.

Payload-boundary slice of the former monolithic `dashboard.builders`
(AUTONOMOUS_AUDIT spec 4.C, 2026-05-18). Holds the last-match cluster:
`_compute_wrong_team_from_enriched`, `_compute_quick_review`,
`_build_last_match`.

`dashboard.builders` re-exports these names so existing call sites keep
working without churn. Function bodies are extracted byte-verbatim -
behavior is pinned by the last-match / quick-review tests.
"""
import math
import sqlite3

from dashboard._context import (
    APP_DIR as _APP_DIR,
    DB_CONN_LOCAL as _DB_CONN_LOCAL,  # noqa: F401 - read by tests/snapshot_panels
    evict_conn as _evict_conn,
    log as _log,
    ro_conn as _ro_conn,
)
from dashboard.builders_lcu_enrich import (
    _attach_match_timeline,
    _enrich_from_lcu,
    detail_is_later_game,
    rewind_match_id,
)
from core import carry_benchmarks as _carry_benchmarks
from core.carry_share import dmg_share_pct, gold_share_pct
from core.match_db import league_rows_sql
# queue_id_of is the module's own documented id parser (its input contract),
# the one mode_key_from_queue_id applies; reused so the rotating-queue check
# reads an id exactly as the family lookup did.
from core.queue_modes import mode_key_from_queue_id, queue_id_of as _queue_id_of
from tft import tft_final_board, tft_match_v1_history

# match_history.db mode strings -> the Match-V5 game_mode keys the carry
# benchmark corpus (rewind_history.db) groups on. Used only when the row
# has no LCU enrichment (enriched.game_mode is preferred).
_MODE_TO_BENCH = {"SR": "CLASSIC", "ARAM": "ARAM", "ARENA": "CHERRY"}

# A game mode whose own benchmark group does not qualify -> the corpus it is
# rated against instead (S144-U-928). The corpus is Match-V5, which serves no
# event mode, so it holds one ARAM Mayhem (KIWI) match, under the 50-row
# floor: every enriched Mayhem game painted no band, while an unenriched row
# of the same store mode "ARAM" was rated against the ARAM corpus. Mayhem is
# ARAM on the Howling Abyss, five a side, and save_rating stores it as ARAM.
# The game's own group is tried first, so a KIWI group that reaches the
# floor wins. KIWI only: no other mode borrows a corpus.
_BENCH_FALLBACK_MODE = {"KIWI": "ARAM"}


def _resolve_bench(role: object, mode: object, duration_s: int) -> tuple:
    """Resolve the game's own benchmark, then its fallback mode's corpus.

    Returns:
        (bench_key, metrics) from core.carry_benchmarks.resolve: the game
        mode's own group when one qualifies, else the _BENCH_FALLBACK_MODE
        corpus for that mode, else (None, {}).

    """
    bench_key, metrics = _carry_benchmarks.resolve(role, mode, duration_s)
    if bench_key is None and isinstance(mode, str) \
            and mode in _BENCH_FALLBACK_MODE:
        return _carry_benchmarks.resolve(
            role, _BENCH_FALLBACK_MODE[mode], duration_s)
    return bench_key, metrics


def _bench_role(enriched, lcu_detail) -> str | None:
    """SR benchmark role (team_position vocabulary) for the operator.

    Only CLASSIC games have lane roles; every other mode benchmarks on the
    mode-wide group. The LCU participant's timeline.lane/timeline.role pair
    maps onto Match-V5 team_position: BOTTOM splits into BOTTOM (carry) vs
    UTILITY (support); TOP/JUNGLE/MIDDLE pass through."""
    if not enriched or enriched.get("game_mode") != "CLASSIC":
        return None
    me = next((r for r in (enriched.get("roster") or []) if r.get("is_me")),
              None)
    if me is None:
        return None
    pid = me.get("participant_id")
    part = next((p for p in ((lcu_detail or {}).get("participants") or [])
                 if p.get("participantId") == pid), None)
    if part is None:
        return None
    tl = part.get("timeline") or {}
    lane = str(tl.get("lane") or "").upper()
    role = str(tl.get("role") or "").upper()
    if lane == "BOTTOM":
        return "UTILITY" if role in ("SUPPORT", "DUO_SUPPORT") else "BOTTOM"
    if lane in ("TOP", "JUNGLE", "MIDDLE"):
        return lane
    return None


def _carry_normalized(match_row: dict, enriched, lcu_detail) -> dict:
    """OQ12 normalized carry-metrics block for the PGR payload.

    FROZEN CONTRACT (frontend slice codes to this verbatim):
      {"bench_key": "BOTTOM|mid" | None,
       "kp_pct":         {value, p25, p50, p75, n, band},
       "gold_share_pct": {...}, "dmg_share_pct": {...}}
    band: low iff value < p25; high iff value > p75; else avg; null when
    the value is null. No benchmark resolved -> bench_key null + all
    p/n/band null but values still populated when computable. Fail-soft:
    any exception degrades to the all-null block - PGR must never break."""
    values = {
        "kp_pct":         match_row.get("kp_pct"),
        "gold_share_pct": match_row.get("gold_share_pct"),
        "dmg_share_pct":  match_row.get("dmg_share_pct"),
    }

    def _null_metric(v):
        return {"value": v, "p25": None, "p50": None, "p75": None,
                "n": None, "band": None}

    try:
        mode = (enriched.get("game_mode") if enriched
                else _MODE_TO_BENCH.get(match_row.get("mode")))
        role = _bench_role(enriched, lcu_detail)
        bench_key, metrics = _resolve_bench(
            role, mode, int(match_row.get("duration_s") or 0))
        out: dict = {"bench_key": bench_key}
        for metric, v in values.items():
            bench = (metrics or {}).get(metric) or {}
            if bench_key is None or not bench:
                out[metric] = _null_metric(v)
            else:
                out[metric] = {
                    "value": v,
                    "p25":   bench.get("p25"),
                    "p50":   bench.get("p50"),
                    "p75":   bench.get("p75"),
                    "n":     bench.get("n"),
                    "band":  _carry_benchmarks.band(v, bench),
                }
        return out
    except Exception as exc:  # noqa: BLE001 - degrade, never break the page
        _log.warning("_carry_normalized: %s", exc)
        return {"bench_key": None,
                **{m: _null_metric(v) for m, v in values.items()}}


# The one team-column line an Arena game gets (S144-U-501). The PGR view
# (web/js/panels/last_match.js _isTakeawayPlaceholder) matches the text's
# lower-cased prefix so the takeaway headline never lifts it: keep them in
# step.
ARENA_TEAM_ROW = {
    "text": "Team checks do not apply in Arena",
    "why":  ("Arena has no single enemy team: you play in a two-player "
             "team against the other teams, with no towers, dragons or "
             "barons, so the first-blood, tower, objective and gold-gap "
             "checks used for Summoner's Rift and ARAM are not run. The "
             "other two columns still read your own game."),
}


# S144-U-917: a game's family comes from the core-pinned queue table
# (core/queue_modes.py mode_key_from_queue_id: an int, an integral float or
# a plain decimal string; junk reads unmapped, never raises), OR the LCU
# game-mode word. The hand-kept lists this replaced missed Swiftplay (480,
# game mode SWIFTPLAY), Legend of the Poro King (920, KINGPORO), ARAM Clash
# (720), every ARAM Mayhem variant and a string queue id. The rotating Rift
# modes the core table also files under "sr" keep the S144-U-498 "other"
# bucket: they run no SR objective checks.
_ARAM_GAME_MODES = frozenset({"ARAM", "KIWI", "KINGPORO"})
_SR_GAME_MODES = frozenset({"CLASSIC", "SWIFTPLAY"})
_ARENA_GAME_MODES = frozenset({"CHERRY"})
_ROTATING_RIFT_QUEUES = frozenset({900, 1020, 1400, 1900})


def _word(value: object) -> str:
    """Return a mode word as trimmed upper-case text ('' for a non-str)."""
    return value.strip().upper() if isinstance(value, str) else ""


def _queue_family(queue_id: object) -> str:
    """Return the core table's family for a queue id ('' when unmapped)."""
    # sr / aram / arena / tft / jade. A rotating Rift mode (ARURF, One for
    # All, Ultimate Spellbook, URF) reads '' here, not sr.
    fam = mode_key_from_queue_id(queue_id) or ""
    if fam == "sr" and _queue_id_of(queue_id) in _ROTATING_RIFT_QUEUES:
        return ""
    return fam


def _is_arena_game(enriched: dict | None, mode: object = "") -> bool:
    """True for an Arena game: the store row's mode ARENA, or an Arena
    queue / CHERRY game mode on whatever enrichment exists (S144-U-505:
    an Arena game gets ARENA_TEAM_ROW with or without enrichment)."""
    if _word(mode) == "ARENA":
        return True
    if not isinstance(enriched, dict):
        return False
    return (_queue_family(enriched.get("queue_id")) == "arena"
            or _word(enriched.get("game_mode")) in _ARENA_GAME_MODES)


# The "No team-level red flags" why lists only the checks the game's mode
# bucket ran (S144-U-498): ARAM has no dragons, Barons or Heralds and no
# tower-diff check, and a mode outside the SR / ARAM buckets (URF, One for
# All and the other Brawl queues) runs first blood / first tower and the
# roster gaps only. The SR line is the original wording.
_NO_FLAGS_CHECKED = {
    "sr":    ("no early-objective loss, tower diff <4, no soul/baron "
              "giveaway, no major gold/kill gap"),
    "aram":  ("no first blood or first tower lost, no towers lost "
              "without one taken back, no major gold/kill gap"),
    "other": ("no first blood or first tower lost, no major gold/kill "
              "gap"),
}


# S144-T-3119: a game recovered from Match-V5 before the tool stored team rows
# carries None for every objective, so "no red flags" would call objectives
# clean that nobody checked. Both texts keep a prefix the page skips as a
# placeholder (_isTakeawayPlaceholder).
def _no_flags_row(teams: list, bucket: str) -> dict:
    """Return the team line of a game in which no team check tripped."""
    if any(t.get("tower_kills", 0) is None for t in teams):
        return {
            "text": "Team data unavailable for objectives",
            "why":  ("Towers, dragons, Barons and first blood were not "
                     "recorded for this recovered game. The checks that could "
                     "run found no major gold/kill gap."),
        }
    return {
        "text": "No team-level red flags this match",
        "why":  ("LCU enrichment surfaced team data but nothing tripped "
                 f"the heuristics ({_NO_FLAGS_CHECKED[bucket]})."),
    }


# The "Lost first tower" why names the game's own map (S144-U-921). The SR
# line is the original wording and also serves the "other" bucket (URF, One
# for All and ARURF run on Summoner's Rift). An ARAM-family game is played on
# the one-lane Howling Abyss: no turret plating, no laning freeze.
_FIRST_TOWER_WHY = {
    "sr":   ("Enemy team took the first tower (250g globally + "
             "platings + first-tower trinket bounty). Indicates "
             "early lane pressure was conceded - common cause: "
             "death timer + freeze break."),
    "aram": ("Enemy team took the first tower. The Howling Abyss has "
             "one lane, so the fight moves up to your next tower - "
             "common cause: a lost early teamfight or slower "
             "waveclear on your side."),
}


# The "Gold deficit" why closes on advice for the game's own map
# (S144-U-925). The SR line is the original wording and also serves the
# "other" bucket (URF, One for All and ARURF run on Summoner's Rift); the
# one-lane Howling Abyss has no dragons, Herald or Baron to trade, and its
# gold swings on teamfight kills and the towers that fall after them. The
# 8000g line itself is shared: replayed read-only over
# data/match_history.db on 2026-12-16 it trips 8.9 pct of 90 ARAM losses
# and 56.5 pct of 23 SR losses, never a win, so it does not over-flag ARAM.
_GOLD_DEFICIT_REVIEW = {
    "sr":   "review mid-game objective trades.",
    "aram": ("review the teamfights where the kills swung and the "
             "towers that fell after them."),
}

# The "Death count cost the team" line trips at the game's own family death
# line (S144-U-923). Measured read-only in data/match_history.db on
# 2026-12-16: an SR game reached 10 deaths in 26.5 pct of 83 recorded games,
# an ARAM game in 74.9 pct of 243 (median 12), so the Rift line flagged three
# ARAM games in four. 15 deaths trips 21.4 pct of the ARAM games, the
# nearest rate at or below the Rift line's. The SR why is the original
# wording and also serves URF / One for All / ARURF and an unknown game; the
# one-lane Howling Abyss has no "map pressure" to hand back.
_DEATH_LINE = {"sr": 10, "aram": 15}
_DEATH_COST_WHY = {
    "sr":   "is gold + 30+s map pressure handed back.",
    "aram": ("hands the enemy a kill bounty and a numbers edge in the "
             "next fight on the one lane."),
}


# The "Deaths above your average" chronic line compares a game with the
# window's games of its own store mode word (S144-U-924). Measured read-only
# in data/match_history.db on 2026-12-16 (243 ARAM rows, median 12 deaths;
# 83 SR and 28 ARENA rows, median 7), replaying the 20-game window: the
# mixed-mode median flagged 21.5 pct of ARAM games and 8.4 pct of SR games;
# a same-mode median with at least 3 games flags 13.2 / 16.9 pct (ARENA
# 3.6 pct). 3 is the grade-slump line's own floor.
_CHRONIC_DEATHS_MIN = 3
_CHRONIC_MODE_LABEL = {"SR": "SR", "ARAM": "ARAM", "ARENA": "Arena",
                       "BRAWL": "rotating-mode"}


# The "High team-fight participation" standout keeps its 70 floor and is
# vetoed when the payload's own KP band (carry_normalized.kp_pct.band, the
# band the page paints under the KP stat) reads "avg" or "low" (S144-U-927).
# The ARAM corpus p75 is 73.0 to 77.1, so a 70 to 77 ARAM KP painted
# "AVG - p50 69" beside the standout: 15 of the 35 benchmarked ARAM games at
# KP >= 70 in data/match_history.db, measured read-only 2026-12-16. Every SR
# benchmark p75 is below 70, so no SR game is vetoed; a game with no band
# (no benchmark resolved) keeps the 70 line. ARAM Mayhem is banded against
# the ARAM corpus (S144-U-928, _BENCH_FALLBACK_MODE), so it is vetoed too.
# _compute_quick_review keeps its own `kp >= 70` test; the floor is named
# here for the helpers below.
_KP_STANDOUT_FLOOR = 70
_KP_BANDS = frozenset({"low", "avg", "high"})
_KP_VETO_BANDS = frozenset({"avg", "low"})


def _kp_bench(current: dict) -> tuple[object, object]:
    """Return (band, p75) of carry_normalized.kp_pct, None where unreadable."""
    cn = current.get("carry_normalized")
    kp = cn.get("kp_pct") if isinstance(cn, dict) else None
    if not isinstance(kp, dict):
        return None, None
    band = kp.get("band") if kp.get("band") in _KP_BANDS else None
    p75 = kp.get("p75")
    if isinstance(p75, bool) or not isinstance(p75, (int, float)) \
            or not math.isfinite(p75):
        p75 = None
    return band, p75


def _kp_vetoed(current: dict) -> bool:
    """Return True when the page's own KP band reads avg or low."""
    return _kp_bench(current)[0] in _KP_VETO_BANDS


def _kp_note_item(current: dict, kp: float) -> str:
    """Return the KP check the "No standout positives" note names."""
    # The band, not the 70 floor, failed a vetoed KP (S144-U-927).
    if kp < _KP_STANDOUT_FLOOR or not _kp_vetoed(current):
        return "KP>=70%"
    p75 = _kp_bench(current)[1]
    return ("KP>=70% and above its "
            + (f"p75 of {p75:g}%" if p75 is not None else "benchmark p75"))


def _death_bucket(enriched: object, mode: object = "") -> str:
    """Return 'aram' for an ARAM-family game, else 'sr' (S144-U-923)."""
    # The enrichment's queue id / game mode decides first, by the same tests
    # the team column's is_aram / is_sr use; the store row's mode word (every
    # ARAM-family game is stored ARAM) decides only when the enrichment
    # names neither family.
    if isinstance(enriched, dict):
        family = _queue_family(enriched.get("queue_id"))
        game_mode = _word(enriched.get("game_mode"))
        if family == "aram" or game_mode in _ARAM_GAME_MODES:
            return "aram"
        if family == "sr" or game_mode in _SR_GAME_MODES:
            return "sr"
    return "aram" if _word(mode) == "ARAM" else "sr"


def _death_line_lead(deaths: int, bucket: str) -> str:
    """Return the why's opening clause for the bucket's death line."""
    # The Rift clause is the original wording; the ARAM clause names the
    # ARAM line with its own number.
    if bucket == "aram":
        return (f"{deaths} deaths is at or past the "
                f"{_DEATH_LINE['aram']}-death ARAM line")
    return f"{deaths} deaths is a {_DEATH_LINE['sr']}+ threshold"


def _compute_wrong_team_from_enriched(enriched: dict, op_k: int, op_d: int,
                                      op_a: int, mode: object = "") -> list[dict]:
    """Team-level "what went wrong" signals derived from LCU enrichment.

    enriched.teams provides:  win, first_blood, first_tower, first_baron,
      first_dragon, first_inhibitor, baron_kills, dragon_kills, tower_kills,
      inhibitor_kills, rift_herald_kills, horde_kills, bans.

    `mode` is the store row's own mode word (core/match_db.py SR / ARAM /
    ARENA / BRAWL / TFT); only ARENA is read, as in _is_arena_game.

    Heuristics per mode bucket (S144-U-917: the family is the core-pinned
    queue table's, else the game-mode word - see _queue_family):
      - SR (a core-table Rift queue other than the rotating modes, or
        CLASSIC / SWIFTPLAY game mode):
          objective-control + soul + baron + tower diff
      - ARAM family (a core-table ARAM queue: 450 / 720 / 920 / the 2400
        Mayhem set; or ARAM / KIWI / KINGPORO game mode):
          tower diff + KDA disparity (only rift to push on)
      - Arena (a core-table Arena queue, CHERRY game mode or the store
        word ARENA):
          no team heuristics (two-player teams, no single enemy team);
          one ARENA_TEAM_ROW line says so instead of an empty column
      - Other (URF / ARURF / One for All / Ultimate Spellbook, unknown):
          first blood / first tower + roster aggregates + operator proxies.

    Each emitted item is {text, why} - `why` backs the tooltip on hover.
    """
    out: list[dict] = []

    family    = _queue_family(enriched.get("queue_id"))
    game_mode = _word(enriched.get("game_mode"))
    if _is_arena_game(enriched, mode):
        # Arena has no single enemy team to compare against, so the
        # team-level heuristics below are not run; the right + chronic
        # sections still fire on operator-side stats. Checked BEFORE the
        # ally / enemy lookup: a real Arena LCU detail can send teams
        # [100, 0] with the operator on teamId 200 (S144-U-501).
        return [dict(ARENA_TEAM_ROW)]

    teams = enriched.get("teams") or []
    if len(teams) < 2:
        return out
    my_tid = enriched.get("team_id")
    me = next((t for t in teams if t.get("team_id") == my_tid), None)
    opp = next((t for t in teams if t.get("team_id") != my_tid), None)
    if not me or not opp:
        return out

    is_aram    = (family == "aram"
                  or game_mode in _ARAM_GAME_MODES)
    is_sr      = (family == "sr"
                  or (game_mode in _SR_GAME_MODES and not is_aram))

    # -- First-objective losses (works in SR + ARAM) --------------------
    if opp.get("first_blood") and not me.get("first_blood"):
        out.append({
            "text": "Lost first blood",
            "why":  ("Enemy team took first blood - early gold + tempo "
                     "advantage. Worth reviewing the lane / fight that opened "
                     "the match in the deep Review page."),
        })
    if opp.get("first_tower") and not me.get("first_tower"):
        out.append({
            "text": "Lost first tower",
            "why":  _FIRST_TOWER_WHY["aram" if is_aram else "sr"],
        })

    # -- Tower differential (SR only - ARAM has its own framing below) -
    my_towers  = int(me.get("tower_kills") or 0)
    opp_towers = int(opp.get("tower_kills") or 0)
    if is_sr and opp_towers - my_towers >= 4:
        out.append({
            "text": f"Tower diff -{opp_towers - my_towers} (lost {opp_towers}-{my_towers})",
            "why":  (f"Enemy took {opp_towers} towers to your {my_towers} - "
                     f"map pressure was lopsided. Each tower is ~430g + "
                     f"vision real estate. Re-watching mid-game roams in "
                     f"the deep Review page would surface where the trades "
                     f"went sideways."),
        })

    if is_sr:
        # -- Dragon control + soul -------------------------------------
        my_drag  = int(me.get("dragon_kills") or 0)
        opp_drag = int(opp.get("dragon_kills") or 0)
        if opp_drag >= 4 and not me.get("win"):
            out.append({
                "text": f"Enemy got soul ({opp_drag} drakes)",
                "why":  (f"4+ dragons = Dragon Soul, a permanent team-wide "
                         f"power-spike. You finished with {my_drag}; review "
                         f"early drake setups + vision in the deep Review."),
            })
        elif opp_drag - my_drag >= 2:
            out.append({
                "text": f"Dragon control lost ({my_drag}-{opp_drag})",
                "why":  (f"Enemy took {opp_drag} dragons to your {my_drag}. "
                         f"Each dragon stack is a teamwide bonus - review "
                         f"who was contesting + your top-side trades that "
                         f"enabled the call."),
            })

        # -- Baron giveaway --------------------------------------------
        my_baron  = int(me.get("baron_kills") or 0)
        opp_baron = int(opp.get("baron_kills") or 0)
        if opp_baron > 0 and my_baron == 0:
            out.append({
                "text": f"Gave up Baron(s) x{opp_baron}",
                "why":  (f"Enemy took {opp_baron} Baron Nashor with zero "
                         f"answer from your team. Baron buff fuels minion "
                         f"empowerment + sieges; review vision setup before "
                         f"the pit fight in the deep Review."),
            })

        # -- Rift Herald -----------------------------------------------
        my_herald  = int(me.get("rift_herald_kills") or 0)
        opp_herald = int(opp.get("rift_herald_kills") or 0)
        if opp_herald > 0 and my_herald == 0:
            out.append({
                "text": "Gave up Rift Herald",
                "why":  ("Enemy took Herald with no answer. Each Herald is "
                         "~5 plates of pressure on whichever lane it gets "
                         "dumped in - review jungle / mid pathing 8-14min."),
            })

    elif is_aram and opp_towers > 0 and my_towers == 0:
        # ARAM Mayhem (KIWI) and ARAM Classic - tower-diff is the
        # main team-level signal; dragons/baron don't exist.
        out.append({
            "text": f"Lost every tower trade ({opp_towers}-0)",
            "why":  (f"Enemy team broke {opp_towers} of your towers "
                     f"without taking one back - pure attrition loss. "
                     f"Common in ARAM when comp lacks AOE waveclear "
                     f"vs siege champions."),
        })

    # -- Roster aggregates (works in any 5v5 mode) ---------------------
    roster = enriched.get("roster") or []
    if roster:
        my_side  = [r for r in roster if r.get("team_id") == my_tid]
        opp_side = [r for r in roster if r.get("team_id") != my_tid]
        if my_side and opp_side:
            my_k  = sum(int(r.get("kills") or 0)  for r in my_side)
            opp_k = sum(int(r.get("kills") or 0)  for r in opp_side)
            if opp_k >= my_k * 1.5 and opp_k - my_k >= 10:
                out.append({
                    "text": f"Team kill deficit ({my_k}-{opp_k})",
                    "why":  (f"Enemy outscored your team {opp_k} kills to "
                             f"{my_k} (1.5x+ ratio with a 10+ gap). Each "
                             f"team-fight you took was net-losing - review "
                             f"engage timings + comp synergy."),
                })
            my_gold  = sum(int(r.get("gold") or 0) for r in my_side)
            opp_gold = sum(int(r.get("gold") or 0) for r in opp_side)
            if opp_gold - my_gold >= 8000:
                out.append({
                    "text": f"Gold deficit -{(opp_gold - my_gold)//1000}k",
                    "why":  (f"Enemy ended {opp_gold - my_gold}g ahead "
                             f"({(opp_gold/1000):.1f}k vs {(my_gold/1000):.1f}k). "
                             # Standard legendaries top out at 3500g on maps
                             # 11 and 12 (DDragon 16.21; the 6000g 22xxxx
                             # ids are mode specials), so 8000g+ is more than
                             # two. No mythics since the 2024 item rework.
                             "That's more than two completed legendary "
                             "items' worth across the team - "
                             f"{_GOLD_DEFICIT_REVIEW['aram' if is_aram else 'sr']}"),
                })

    # -- Operator-side proxies (always fire if applicable) -------------
    death_bucket = _death_bucket(enriched, mode)
    if op_d >= _DEATH_LINE[death_bucket]:
        out.append({
            "text": f"Death count cost the team ({op_d} deaths)",
            "why":  (f"{_death_line_lead(op_d, death_bucket)}. Even with "
                     f"the objectives + team aggregates above, each "
                     f"personal death {_DEATH_COST_WHY[death_bucket]}"),
        })

    # Filler line: the PGR view (web/js/panels/last_match.js
    # _isTakeawayPlaceholder) skips its lower-cased prefix so the takeaway
    # headline never lifts it (S144-U-504); keep them in step.
    if not out:
        bucket = "sr" if is_sr else ("aram" if is_aram else "other")
        out.append(_no_flags_row(teams, bucket))

    return out


def _compute_quick_review(current: dict, history: list[dict]) -> dict:
    """Compute the 3-section Quick Review for the Last Match page.

    `current` is the just-finished match row (parsed). `history` is the
    operator's most recent N non-TFT matches EXCLUDING `current`, used as
    the baseline for "chronic fail" assessment.

    Returns:
      {
        "right":      [{text, why}, ...],   # positive callouts about this match
        "wrong_team": [{text, why}, ...],   # team-level issues this match
        "my_chronic": [{text, why}, ...],   # repeated patterns across history
      }

    v1 heuristics - operator-revisable. The `why` field is shown in a
    tooltip on hover so the analysis stays explainable. Team data is not
    in match_history.db today (only operator-centric stats); the
    wrong_team section degrades gracefully until the Riot Match-V5
    enrich flow ships.

    """
    right: list[dict] = []
    wrong_team: list[dict] = []
    my_chronic: list[dict] = []

    def _kda(k: int, d: int, a: int) -> float:
        return round((k + a) / max(d, 1), 2)

    k = int(current.get("kills") or 0)
    d = int(current.get("deaths") or 0)
    a = int(current.get("assists") or 0)
    cspm = float(current.get("cs_per_min") or 0.0)
    grade = (current.get("grade") or "").upper().strip()
    kp = current.get("kp_pct")

    cur_kda = _kda(k, d, a)

    # -- right: this-match positives -------------------------------------
    if grade in ("S", "A"):
        right.append({
            "text": f"Top-tier performance ({grade})",
            "why": f"Match graded {grade} - operator scored in the top tier on "
                   f"the per-mode rubric used by the Home page Recent 5.",
        })
    if cur_kda >= 3.0:
        right.append({
            "text": f"Excellent KDA ({cur_kda})",
            "why": f"{k}/{d}/{a} = (K+A)/D = {cur_kda}, well above the 3.0 "
                   f"threshold used as the strong-performance gate.",
        })
    if cspm >= 8.0 and current.get("mode") == "SR":
        right.append({
            "text": f"Solid farm ({cspm:.1f} CS/min)",
            "why": f"{int(current.get('cs') or 0)} CS at {cspm:.1f}/min - at "
                   f"or above the 8.0 CS/min standard for SR.",
        })
    if isinstance(kp, (int, float)) and kp >= 70 \
            and not _kp_vetoed(current):
        right.append({
            "text": f"High team-fight participation ({int(kp)}% KP)",
            "why": f"You took part in {int(kp)}% of team kills - strong "
                   f"presence in skirmishes / objective fights.",
        })
    if k >= 10 and d <= 5:
        right.append({
            "text": f"Carry-tier kill output ({k} kills, {d} death{'' if d == 1 else 's'})",
            "why": "10+ kills with <=5 deaths is a snowball signal - you "
                   "converted leads without giving them back.",
        })

    if not right:
        # The note lists only the checks that ran above (S144-U-926): the
        # farm check is SR-only and the KP check needs a numeric kp_pct, so
        # an ARAM / Arena / Brawl game never reads "CS/min>=8" as a miss.
        ran = ["S/A grade", "KDA>=3"]
        if current.get("mode") == "SR":
            ran.append("CS/min>=8")
        if isinstance(kp, (int, float)):
            ran.append(_kp_note_item(current, kp))
        right.append({
            "text": "No standout positives this match",
            "why": f"None of the v1 thresholds tripped ({', '.join(ran)}, "
                   f"or 10+ kills with <=5 deaths).",
        })

    # -- wrong_team: team-level issues this match ------------------------
    # If LCU enrichment is present, surface real team-level signals
    # (objectives lost, comp asymmetry, gold deficit). Falls back to
    # operator-side proxies (death spike + sub-1 KDA) when enrichment
    # is missing (e.g. agent hasn't pushed yet, or pre-s219 row).
    # An Arena game gets the one ARENA_TEAM_ROW line with or without
    # enrichment (S144-U-505): "Team data unavailable" would promise team
    # signals that Arena never unlocks, and the same game's column would
    # change from death / KDA proxies to the Arena line on ingest.
    enriched = current.get("enriched") if isinstance(current, dict) else None
    if isinstance(enriched, dict) and enriched.get("teams"):
        wrong_team.extend(_compute_wrong_team_from_enriched(
            enriched, k, d, a, mode=current.get("mode")))
    elif _is_arena_game(enriched, current.get("mode")):
        wrong_team.append(dict(ARENA_TEAM_ROW))
    else:
        wrong_team.append({
            "text": "Team data unavailable",
            "why": "LCU match detail not ingested yet. The Legion LCU "
                   "agent auto-POSTs on EndOfGame; this section unlocks "
                   "team objectives + roster signals once that lands.",
        })
        death_bucket = _death_bucket(enriched, current.get("mode"))
        if d >= _DEATH_LINE[death_bucket]:
            wrong_team.append({
                "text": f"Death count cost the team ({d} deaths)",
                "why": f"{_death_line_lead(d, death_bucket)} - even with "
                       f"high KP "
                       f"({int(kp) if isinstance(kp,(int,float)) else '?'}%), "
                       f"each death {_DEATH_COST_WHY[death_bucket]}",
            })
        if cur_kda < 1.0 and (k + d + a) > 0:
            wrong_team.append({
                "text": f"Sub-1 KDA ({cur_kda})",
                "why": f"{k}/{d}/{a} = {cur_kda} - below the 1.0 baseline; "
                       f"deaths outpaced (kills + assists), so each fight "
                       f"likely net-negative for the team.",
            })

    # -- my_chronic: repeated patterns across history --------------------
    if history:
        # The deaths median reads only the window's games of this game's
        # own store mode word, and needs _CHRONIC_DEATHS_MIN of them
        # (S144-U-924; the measured trip rates are at _CHRONIC_MODE_LABEL).
        cur_word = _word(current.get("mode"))
        deaths_hist = sorted(int(r.get("deaths") or 0) for r in history
                             if cur_word and _word(r.get("mode")) == cur_word)
        median_d = (deaths_hist[len(deaths_hist) // 2]
                    if len(deaths_hist) >= _CHRONIC_DEATHS_MIN else 0)
        if d > median_d + 3 and median_d > 0:
            label = _CHRONIC_MODE_LABEL.get(cur_word, cur_word)
            my_chronic.append({
                "text": (f"Deaths above your {label} average "
                         f"({d} vs ~{median_d} median)"),
                "why": f"Across your last {len(deaths_hist)} {label} games, "
                       f"your median deaths is {median_d}. This match's {d} "
                       f"is 3+ above that - repeating pattern of "
                       f"overcommitting.",
            })

        cspm_hist = [float(r.get("cs_per_min") or 0.0) for r in history
                     if (r.get("mode") == "SR")]
        if cspm_hist and current.get("mode") == "SR":
            median_cspm = sorted(cspm_hist)[len(cspm_hist) // 2]
            if cspm < median_cspm - 1.0:
                my_chronic.append({
                    "text": f"CS/min below your SR median ({cspm:.1f} vs ~{median_cspm:.1f})",
                    "why": f"Your SR median over the last {len(cspm_hist)} games "
                           f"is {median_cspm:.1f} CS/min. This match's "
                           f"{cspm:.1f} is 1+ below - wave-management/death-cost "
                           f"pattern worth a deeper review.",
                })

        grades_hist = [(r.get("grade") or "").upper().strip() for r in history]
        bad_grades = [g for g in grades_hist if g in ("D", "F")]
        if len(bad_grades) >= max(3, len(history) // 3):
            my_chronic.append({
                "text": f"Recent grade slump ({len(bad_grades)}/{len(history)} at D/F)",
                "why": f"{len(bad_grades)} of your last {len(history)} games "
                       f"graded D or F - a third+ of recent matches in the "
                       f"weak-performance tier. Worth a focused review session.",
            })

    # Filler line: the PGR view (web/js/panels/last_match.js
    # _isTakeawayPlaceholder) skips its lower-cased prefix so the takeaway
    # headline never lifts it (S144-U-504); keep them in step.
    if not my_chronic:
        my_chronic.append({
            "text": "No chronic pattern detected (yet)",
            "why": "Not enough recent matches to compute baselines, or this "
                   "match's stats are within +/-1 SD of your medians.",
        })

    return {
        "right":      right,
        "wrong_team": wrong_team,
        "my_chronic": my_chronic,
    }


def _clamp_baseline(baseline) -> int:
    """s220 baseline window, coerced + clamped to the range the Quick Review
    comparison is defined over. Default 20 preserves pre-s220 behavior.

    Shared with routes_last_match._serve_last_match, which needs the clamped
    value BEFORE it keys the response cache: keying the raw value made
    ?baseline=1 and ?baseline=2 distinct keys holding identical bodies.

    THIS FUNCTION IS THE AUTHORITY, and it is not the only holder of the
    bounds. Four client-side mirrors exist and cannot be removed - JS cannot
    import a Python constant, and the Settings slider's travel is a static
    HTML attribute pair: web/js/panels/{last_match,historical_pgr,dev}.js and
    the #set-pgr-baseline input in web/index.html. RM-166. They are pinned to
    this function by tests/test_pgr_baseline_bounds_contract.py, which probes
    these bounds behaviourally rather than restating them, so changing the
    range here is a one-line edit that goes RED until the mirrors follow.
    """
    try:
        baseline = int(baseline)
    except (TypeError, ValueError):
        baseline = 20
    return max(5, min(50, baseline))


def _latest_tft_record() -> dict | None:
    """Newest finished TFT game in the RM-616 store (tft/tft_placement.py),
    merged across its EOG and match-history records, or None. Fail-soft: a
    broken store must never cost the Post Game Review its LoL path."""
    try:
        from tft import tft_placement
        return tft_final_board.with_set_names(tft_placement.latest())
    except Exception as exc:  # noqa: BLE001
        _log.warning("_build_last_match: TFT store unreadable: %s", exc)
        return None


def _tft_unit_summary(u: dict) -> dict:
    return {"name": u.get("name") or "", "star": u.get("star"),
            "cost": u.get("cost")}


# By tft_match_v1_history.last_refusal: each says only what the last run showed.
_TFT_REFUSED_NOTES = {
    "no_tft_access": (
        "Some values are missing: RC's API key works, but Riot refused it for TFT"
        " games. To fill them in, add TFT access to that key."),
    "account": (
        "Some values are missing: Riot refused RC's TFT API key when RC looked up your"
        " account. To fill them in, check that the key is still valid."),
    "unclear": (
        "Some values are missing: Riot refused the key. Check that it is still valid"
        " and that it has TFT access."),
}
_TFT_MISSING_NOTE = (
    "Level, gold left and last round are missing: the record this game's client"
    " wrote does not hold them.")


def _tft_missing_note(local: dict) -> str:
    """Return why level, gold left and last round are not all known, "" when they are."""
    if all(local.get(key) is not None for key in ("level", "gold_left", "last_round")):
        return ""
    if tft_match_v1_history.last_status() != "refused":
        return _TFT_MISSING_NOTE
    return _TFT_REFUSED_NOTES[tft_match_v1_history.last_refusal()]


def _tft_traits(rec: dict, local: dict) -> tuple[list, bool]:
    """Return (traits, counted): the recorded ones, else those of the final board."""
    if local.get("traits"):
        return local["traits"], False
    return tft_final_board.traits_on_board(rec), True


def _tft_traits_note(rec: dict) -> str:
    """Return why the traits counted from the final board can be too few, else ""."""
    gap = tft_final_board.traits_gap(rec)
    if not gap:
        return ""
    if gap.get("no_data"):
        return "Traits cannot be counted: RC has no data for this game's set."
    said = []
    if gap["partial"]:
        said.append("RC's data for this set lists each unit's origin but not its class yet."
                    if gap["origins_only"]
                    else "RC's data for this set does not list every unit's traits yet.")
    if gap["unknown"]:
        said.append(f"RC has no traits for {', '.join(gap['unknown'])}.")
    return f"Partial count, so real numbers can be higher. {' '.join(said)}"


def _build_tft_last_match(rec: dict) -> dict:
    """Post Game Review payload for a TFT game (s134 QA D4).

    Placement, final board, traits and augments come from the store record.
    The client records no augments and no HP curve (measured s134, both LCU
    routes), so both carry an explicit "recorded" flag instead of a silent
    empty list - the panel says "not recorded", never "none taken"."""
    players = rec.get("players") or []
    local = next((p for p in players if p.get("is_local")), None) or {}
    traits, counted = _tft_traits(rec, local)
    match = {
        "mode":              "TFT",
        "id":                None,
        "game_id":           rec.get("game_id"),
        "timestamp":         rec.get("ended_at_effective") or "",
        "sources":           rec.get("sources") or [],
        "duration_s":        int(rec.get("game_length_s") or 0),
        "queue_id":          rec.get("queue_id"),
        "queue_type":        rec.get("queue_type") or "",
        "set_core_name":     rec.get("set_core_name") or "",
        "set_number":        rec.get("set_number"),
        "placement":         rec.get("local_placement"),
        "lobby_size":        int(rec.get("lobby_size") or len(players)),
        "hp_final":          rec.get("local_hp"),
        "level":             local.get("level"),
        "gold_left":         local.get("gold_left"),
        "last_round":        local.get("last_round"),
        "board":             local.get("board") or [],
        "missing_note":      _tft_missing_note(local),
        "traits":            traits,
        "traits_from_board": counted and bool(traits),
        "traits_note":       _tft_traits_note(rec) if counted else "",
        "augments":          local.get("augments") or [],
        "augments_recorded": bool(rec.get("augments_recorded")),
        "hp_curve":          [],
        "hp_curve_recorded": False,
        "lobby": [{"placement": p.get("placement"),
                   "is_local":  bool(p.get("is_local")),
                   "level":     p.get("level"),
                   "units":     [_tft_unit_summary(u) for u in (p.get("board") or [])]}
                  for p in players],
    }
    return {"found": True, "kind": "tft", "match": match, "history_count": 0,
            "quick_review": {"right": [], "wrong_team": [], "my_chronic": []}}


def tft_review(rec: dict) -> dict:
    """Return the review card's match payload of a stored TFT game, {} when unreadable."""
    # RM-2239: a record that cannot be read into a review costs only the review.
    try:
        return _build_tft_last_match(rec)["match"]
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        _log.warning("review of a post-game TFT record failed: %s", exc)
        return {}


# S144-U-898: each blob field is read on its own. A blob that is empty,
# not JSON or not an object reads as all-empty; a field of the wrong type
# reads as its empty value ([] / "" / {}) and never drops the others (a
# non-string coach_action used to raise inside one shared try and lose the
# LCU detail, the tracked puuid and the ingest stamp read after it).
# ds_picks keeps only its object entries.
def _blob_fields(raw: object) -> tuple[list, str, dict, str, str]:
    """Return (ds_picks, coach_action, lcu_detail, puuid, ingested_at)."""
    import json
    rd = None
    if raw:
        try:
            rd = json.loads(raw)
        except Exception:  # noqa: BLE001 - an unreadable blob reads as empty
            rd = None
    if not isinstance(rd, dict):
        rd = {}

    def _text(key: str) -> str:
        value = rd.get(key)
        return value.strip() if isinstance(value, str) else ""

    picks = rd.get("daemon_slayer_picks")
    ds_picks = ([p for p in picks if isinstance(p, dict)]
                if isinstance(picks, list) else [])
    lcu_detail = rd.get("lcu_match_detail")
    if not isinstance(lcu_detail, dict):
        lcu_detail = {}
    ingested = rd.get("lcu_ingested_at")
    return (ds_picks, _text("coach_action"), lcu_detail,
            _text("tracked_puuid"),
            ingested if isinstance(ingested, str) else "")


# S144-U-929: a detail recording a LATER game (the pre-item-211 ingest race
# stamped the next game's detail on the previous row) reads as no detail, so
# the page never paints another game's scoreboard, mode or benchmark under
# this row's own stats.
def _own_game_detail(lcu_detail: dict, ingested_at: str, row_ts: object,
                     row_game_time_s: object) -> tuple[dict, str]:
    # (lcu_detail, ingested_at) as read, or both emptied for a later game.
    if lcu_detail and detail_is_later_game(lcu_detail, row_ts,
                                           row_game_time_s):
        return {}, ""
    return lcu_detail, ingested_at


def _build_last_match(baseline: int = 20, match_ts: str | None = None) -> dict:
    """Post Game Review payload for the Last Match page.

    Source: data/match_history.db (operator-centric - KDA / CS / gold /
    grade / DS picks). rewind_history.db is stale (Dec 2025) so we do
    NOT enrich from Match-V5 here; the v2 Refresh button will trigger
    that path.

    `match_ts` (HIST2): when None (the live default) the newest non-TFT
    row is returned - unless the RM-616 TFT store holds a game that ended
    later, which is then returned as a kind "tft" payload
    (_build_tft_last_match; s134 QA D4). When set to a
    "YYYY-MM-DD HH:MM:SS" timestamp, the row whose timestamp matches
    EXACTLY is returned instead, so a History / Session match-row click
    can open that specific match's detached historical PGR. An unknown ts
    returns found=False (NOT a silent latest fallback - that would render
    the wrong match under the operator's selection). The Quick Review
    baseline still excludes the selected row by its id, so the chronic
    comparison is correct for the historical row too.

    Returns:
      {
        "found": bool,
        "match": { ... full operator-side stats ... } | None,
        "history_count": int,   # how many rows backed the Quick Review baseline
        "quick_review": {right, wrong_team, my_chronic},  # see _compute_quick_review
      }

    """
    # s220: baseline window is operator-configurable from the Settings
    # page (localStorage rc-pgr-baseline -> ?baseline= query param).
    # Idempotent, so callers that pre-clamp to build a cache key (the
    # /api/last-match route) stay correct when they pass the clamped value.
    baseline = _clamp_baseline(baseline)
    match_ts = (str(match_ts).strip() or None) if match_ts is not None else None
    out: dict = {"found": False, "match": None, "history_count": 0}
    # s134 QA D4: the live path serves the newest TFT game from the RM-616
    # store when it ended after the newest non-TFT row. match_history.db TFT
    # rating rows (estimated placement) stay excluded; the historical
    # match_ts path never serves TFT.
    tft_rec = _latest_tft_record() if match_ts is None else None
    db_path = _APP_DIR / "data" / "match_history.db"
    conn = _ro_conn(db_path)
    if conn is None:
        if tft_rec is not None:
            return _build_tft_last_match(tft_rec)
        out["error"] = "match_history.db missing"
        return out
    try:
        _cols = ("id, timestamp, mode, champion, grade, kda_str, "
                 "game_time_s, kills, deaths, assists, cs, cs_per_min, "
                 "gold, gold_per_min, kp_pct, label, raw_data")
        league = league_rows_sql(conn)
        if match_ts:
            # HIST2: pin a specific historical row by exact timestamp.
            # League rows only, so a TFT row never leaks into the PGR.
            cur = conn.execute(
                f"SELECT {_cols} FROM matches "
                f"WHERE {league} AND timestamp = ? "
                "ORDER BY id DESC LIMIT 1",
                (match_ts,),
            )
        else:
            cur = conn.execute(
                f"SELECT {_cols} FROM matches WHERE {league} "
                "ORDER BY timestamp DESC LIMIT 1"
            )
        latest = cur.fetchone()
        # Both stamps are local "YYYY-MM-DD HH:MM:SS", so they order as text.
        if tft_rec is not None and (
                not latest
                or str(tft_rec.get("ended_at_effective") or "") > str(latest[1] or "")):
            return _build_tft_last_match(tft_rec)
        if not latest:
            return out

        (mid, ts, mode, champ, grade, kda_str, dur,
         k, d, a, cs, cspm, gold, gpm, kp, label, raw) = latest

        (ds_picks, coach_action, lcu_detail, tracked_puuid,
         lcu_ingested_at) = _blob_fields(raw)
        lcu_detail, lcu_ingested_at = _own_game_detail(
            lcu_detail, lcu_ingested_at, ts, dur)

        kda_ratio = round((int(k or 0) + int(a or 0)) / max(int(d or 0), 1), 2)

        # s220 Item E: attach the Match-V5 per-minute timeline (gold/xp/cs
        # differential + objective ribbon) onto the enriched blob for the
        # Post Game Review "Timeline" tab. Server-side fetch - the LCU has
        # no timeline endpoint; Match-V5 is the source (immutable-cached,
        # degrades to a placeholder when the Riot key is unavailable).
        enriched = (_enrich_from_lcu(lcu_detail, tracked_puuid)
                    if (lcu_detail and tracked_puuid) else None)
        if enriched and lcu_detail:
            _attach_match_timeline(enriched, lcu_detail)

        match_row = {
            "id":               int(mid),
            "timestamp":        ts,
            "mode":             mode,
            "champion":         champ or "?",
            "grade":            grade or "-",
            "kda_str":          kda_str or f"{k or 0}/{d or 0}/{a or 0}",
            "kda_ratio":        kda_ratio,
            "duration_s":       int(dur or 0),
            "kills":            int(k or 0),
            "deaths":           int(d or 0),
            "assists":          int(a or 0),
            "cs":               int(cs or 0),
            "cs_per_min":       float(cspm or 0.0),
            "gold":             int(gold or 0) if gold is not None else None,
            "gold_per_min":     float(gpm or 0.0) if gpm is not None else None,
            "kp_pct":           float(kp) if kp is not None else None,
            "gold_share_pct":   (gold_share_pct(enriched.get("roster"))
                                 if enriched else None),
            "label":            label or "",
            "coach_action":     coach_action,
            "ds_picks":         ds_picks,
            "lcu_ingested_at":  lcu_ingested_at,
            "enriched":         enriched,
        }
        # OQ12 slice A: normalized carry-metrics bundle. Appended AFTER the
        # literal closes so the two keys land at the END of the payload
        # (additive - no existing consumer sees a reordered field).
        match_row["dmg_share_pct"] = (dmg_share_pct(enriched.get("roster"))
                                      if enriched else None)
        match_row["carry_normalized"] = _carry_normalized(
            match_row, enriched, lcu_detail)
        # S144-U-688: the rewind store's key for this game. The PGR's rubric
        # and WPA asks look the match up in rewind_history.db by it; "id"
        # above is the match_history ROW id, which that store never holds.
        match_row["match_id"] = rewind_match_id(lcu_detail)

        # Baseline rows for chronic-fail computation (exclude this one)
        history: list[dict] = []
        cur = conn.execute(
            "SELECT mode, grade, kills, deaths, assists, cs, cs_per_min "
            f"FROM matches WHERE {league} AND id != ? "
            "ORDER BY timestamp DESC LIMIT ?",
            (int(mid), baseline)
        )
        for h_mode, h_grade, hk, hd, ha, h_cs, h_cspm in cur:
            history.append({
                "mode": h_mode, "grade": h_grade,
                "kills": hk, "deaths": hd, "assists": ha,
                "cs": h_cs, "cs_per_min": h_cspm,
            })

        out["found"] = True
        out["match"] = match_row
        out["history_count"] = len(history)
        out["quick_review"] = _compute_quick_review(match_row, history)

    except sqlite3.Error as exc:
        # Evict the possibly-poisoned per-thread cached conn so the next
        # call reopens cleanly (mirrors builders.py / builders_home.py).
        _log.warning("_build_last_match: %s", exc)
        out["error"] = "internal error - see logs"
        _evict_conn(db_path)
    except Exception as exc:  # noqa: BLE001
        _log.warning("_build_last_match: %s", exc)
        # Raw exception text can carry file paths - log it, never render it.
        out["error"] = "internal error - see logs"
    # NOTE: no conn.close() here - _ro_conn returns the SHARED per-thread
    # cached connection (dashboard/_context.py); closing it poisoned the
    # cache for every later same-thread caller (audit cycle 8 slice E).
    return out
