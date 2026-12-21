r"""Capture end-of-game statistics for every player into a mode-separated database.

lcu/lcu_postgame_collector.py
-----------------------------
Captures end-of-game statistics for ALL players (both teams) and stores them
in a mode-separated SQLite database for later analysis.

KEY DESIGN RULES:
  - ISOLATED: not used by coaching, rune choices, or any live system
  - MODE-SEPARATED: each game mode has its own tables (no bleed)
  - IDEMPOTENT: duplicate game IDs are silently skipped
  - BEST-EFFORT: partial data is still saved; failures never crash the app
  - ASYNC: runs in background thread, never blocks the overlay

Database:  <repo>\data\postgame_stats.db
Tables:    {mode}_matches, {mode}_player_stats, {mode}_item_events,
           raw_documents (RM-611: gzipped eog / match / timeline documents)
Modes:     ARAM | SR | ARENA | BRAWL | TFT
"""

import asyncio
import json
import logging
import math
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

from core import raw_documents as _raw_docs
from core.archetype_picks import champion_name_by_key
from tft import tft_placement as _tft_placement

_log = logging.getLogger("rc.postgame")

# RM-413: _get_conn opens a connection per operation, so the non-wal warning
# fires once per db path per process, not on every call. A set.add race is a
# harmless duplicate line at worst.
_WAL_WARNED: set[str] = set()

# -- Paths ---------------------------------------------------------------------
_ROOT    = Path(__file__).parent.parent
_DB_PATH = _ROOT / "data" / "postgame_stats.db"
# s134 N8: the script root performance_tracker.rate_tft_game rates under
# (data/ratings/last_tft.json, data/match_history.db). Its own name so tests
# redirect it (tests/conftest.py _PROD_PATH_GLOBALS) without moving _ROOT's
# read-only meta lookups.
_RATING_ROOT = _ROOT

# RM-107: the canonical LCU post-game timeline route, keyed on gameId alone.
# Named so the pin-test asserts against a constant and a future path edit has
# to consciously break the test rather than silently rot.
_TIMELINE_PATH = "/lol-match-history/v1/game-timelines/{game_id}"
# D5 (s134 post-match QA, re-measured by a passive GET): the former
# "/lol-gameflow/v1/phase" answers 404 "Invalid URI format", so the EOG poll
# never saw EndOfGame and every capture fell through to the history fallback.
# The live route is gameflow-phase (a bare JSON string).
_GAMEFLOW_PHASE_PATH = "/lol-gameflow/v1/gameflow-phase"
_GAMEFLOW_SESSION_PATH = "/lol-gameflow/v1/session"
# Exact post-game phases (the TFT EOG document is served in both).
_POSTGAME_PHASES = ("PreEndOfGame", "EndOfGame")
# S144-R-21: League-client game phases, where the idle tick leaves the TFT
# per-round file alone (the LCU EOG path owns a League-launched game).
_LEAGUE_GAME_PHASES = ("GameStart", "InProgress", "Reconnect", "WaitingForStats")
_DDRAGON_ITEMS = _ROOT / "data" / "meta" / "ddragon_items.json"
_DDRAGON_RUNES = _ROOT / "data" / "meta" / "ddragon_runes.json"

# -- Game mode normalisation ----------------------------------------------------
_MODE_MAP = {
    "CLASSIC":    "SR",
    "ARAM":       "ARAM",
    "KIWI":       "ARAM",     # ARAM Mayhem
    "ARAM_5V5":   "ARAM",
    "ARAM_MAYHEM":"ARAM",
    "CHERRY":     "ARENA",
    "NEXUSBLITZ": "BRAWL",
    "URF":        "BRAWL",
    "ONEFORALL":  "BRAWL",
    "ULTBOOK":    "BRAWL",
    "TFT":        "TFT",
}
_VALID_MODES = {"SR", "ARAM", "ARENA", "BRAWL", "TFT"}

def _norm_mode(raw: str) -> str:
    return _MODE_MAP.get(raw.upper(), "SR")

# -- Summoner spell ID -> name (DDragon internal names) -------------------------
_SPELL_ID_MAP = {
    1: "Cleanse", 3: "Exhaust", 4: "Flash", 6: "Ghost",
    7: "Heal", 11: "Smite", 12: "Teleport", 13: "Clarity",
    14: "Ignite", 21: "Barrier", 32: "Snowball",
    39: "Mark (Snowball)", 54: "Placeholder",
}

# -- Schema - one set of 3 tables per mode -------------------------------------
_MODES_SQL = {}
for _m in _VALID_MODES:
    _tbl = _m.lower()
    _MODES_SQL[_m] = f"""
    -- -- {_m} ------------------------------------------------------------------
    CREATE TABLE IF NOT EXISTS {_tbl}_matches (
        match_id        TEXT PRIMARY KEY,
        game_mode       TEXT NOT NULL CHECK(game_mode = '{_m}'),
        map_id          INTEGER,
        game_duration_s INTEGER,
        patch           TEXT,
        captured_at     TEXT NOT NULL,
        raw_mode_string TEXT          -- original Riot gameMode string
    );

    CREATE TABLE IF NOT EXISTS {_tbl}_player_stats (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id        TEXT NOT NULL,
        game_mode       TEXT NOT NULL CHECK(game_mode = '{_m}'),

        -- Identity
        summoner_name   TEXT,
        game_name       TEXT,
        tag_line        TEXT,
        puuid           TEXT,
        champion_id     INTEGER,
        champion_name   TEXT,
        team_id         INTEGER,      -- 100=ORDER/BLUE, 200=CHAOS/RED
        team_result     TEXT,         -- WIN | LOSS
        is_local_player INTEGER,      -- 1 if this is the RC user
        position        TEXT,         -- BOTTOM, SUPPORT, etc. (may be empty in ARAM)

        -- Core KDA
        kills           INTEGER,
        deaths          INTEGER,
        assists         INTEGER,
        level           INTEGER,
        cs              INTEGER,      -- creep/minion score
        gold_earned     INTEGER,

        -- Damage output
        dmg_total       INTEGER,      -- total damage dealt to champions
        dmg_physical    INTEGER,
        dmg_magic       INTEGER,
        dmg_true        INTEGER,
        dmg_total_all   INTEGER,      -- includes minions/structures
        dmg_to_obj      INTEGER,      -- objectives
        dmg_to_turrets  INTEGER,

        -- Damage received / sustain
        dmg_taken       INTEGER,
        dmg_healed      INTEGER,      -- total healing done

        -- Vision
        vision_score    INTEGER,
        wards_placed    INTEGER,
        wards_killed    INTEGER,
        ctrl_wards_bought INTEGER,

        -- Objectives
        turrets_killed  INTEGER,
        inhibs_killed   INTEGER,

        -- Multikills / streaks
        double_kills    INTEGER,
        triple_kills    INTEGER,
        quadra_kills    INTEGER,
        penta_kills     INTEGER,
        largest_kill_spree INTEGER,
        longest_alive_s INTEGER,      -- longest time without dying

        -- CC
        time_cc_others_s INTEGER,

        -- Items (final loadout, item6 = trinket/ward slot)
        item0_id INTEGER, item0_name TEXT,
        item1_id INTEGER, item1_name TEXT,
        item2_id INTEGER, item2_name TEXT,
        item3_id INTEGER, item3_name TEXT,
        item4_id INTEGER, item4_name TEXT,
        item5_id INTEGER, item5_name TEXT,
        item6_id INTEGER, item6_name TEXT,

        -- Summoner spells
        spell1_id INTEGER, spell1_name TEXT,
        spell2_id INTEGER, spell2_name TEXT,

        -- Runes
        rune_keystone_id   INTEGER,
        rune_keystone_name TEXT,
        rune_primary_id    INTEGER,
        rune_primary_name  TEXT,
        rune_secondary_id  INTEGER,
        rune_secondary_name TEXT,
        rune_page_name     TEXT,
        rune_ids_json      TEXT,      -- JSON array of all rune IDs [perk0..perk8]
        rune_names_json    TEXT,      -- JSON array of all rune display names

        -- Stat shards
        stat_shard1 INTEGER,
        stat_shard2 INTEGER,
        stat_shard3 INTEGER,

        -- Team context (for later analysis)
        team_comp_json  TEXT,         -- JSON list of ALL champion names on player's team
        enemy_comp_json TEXT,         -- JSON list of ALL champion names on enemy team

        -- Raw stats blob (everything from Riot API, for future fields)
        raw_stats_json  TEXT,

        FOREIGN KEY (match_id) REFERENCES {_tbl}_matches(match_id)
    );

    CREATE INDEX IF NOT EXISTS idx_{_tbl}_ps_match
        ON {_tbl}_player_stats(match_id);
    CREATE INDEX IF NOT EXISTS idx_{_tbl}_ps_champion
        ON {_tbl}_player_stats(champion_name);
    CREATE INDEX IF NOT EXISTS idx_{_tbl}_ps_summoner
        ON {_tbl}_player_stats(summoner_name);

    CREATE TABLE IF NOT EXISTS {_tbl}_item_events (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id        TEXT NOT NULL,
        game_mode       TEXT NOT NULL CHECK(game_mode = '{_m}'),
        summoner_name   TEXT,
        champion_name   TEXT,
        event_type      TEXT,         -- ITEM_PURCHASED | ITEM_SOLD | ITEM_UNDO | ITEM_DESTROYED
        item_id         INTEGER,
        item_name       TEXT,
        timestamp_s     INTEGER,      -- seconds into the game
        FOREIGN KEY (match_id) REFERENCES {_tbl}_matches(match_id)
    );
    """

# S144-T-3084 / 3085: repairs for rows stored before the champion name and the
# operator's own row were resolved. Per mode: blank names, fill a name, own row.
_BLANK_NAME = "COALESCE(champion_name, '') = ''"
_REPAIR_SQL = {}
for _m in _VALID_MODES:
    _tbl = f"{_m.lower()}_player_stats"
    _REPAIR_SQL[_m] = (
        f"SELECT DISTINCT champion_id FROM {_tbl} WHERE {_BLANK_NAME} AND champion_id > 0",
        f"UPDATE {_tbl} SET champion_name = ? WHERE {_BLANK_NAME} AND champion_id = ?",
        f"UPDATE {_tbl} SET is_local_player = 1 WHERE puuid = ? AND COALESCE(is_local_player, 0) = 0",
    )

# -- Lookup helpers ------------------------------------------------------------

def _load_item_map() -> dict:
    """Returns {item_id(int): item_name(str)} from DDragon items JSON."""
    try:
        raw = json.loads(_DDRAGON_ITEMS.read_text(encoding="utf-8"))
        data = raw.get("data", raw) if isinstance(raw, dict) else {}
        return {int(k): v.get("name", str(k)) for k, v in data.items() if k.isdigit()}
    except Exception as exc:  # noqa: BLE001
        _log.debug("item map load failed: %s", exc)
        return {}

def _load_rune_map() -> dict:
    """Returns {rune_id(int): rune_name(str)} from DDragon runes JSON."""
    out = {}
    try:
        trees = json.loads(_DDRAGON_RUNES.read_text(encoding="utf-8"))
        for tree in trees:
            out[int(tree.get("id", 0))] = tree.get("name", "")
            for slot in tree.get("slots", []):
                for rune in slot.get("runes", []):
                    out[int(rune.get("id", 0))] = rune.get("name", "")
    except Exception as exc:  # noqa: BLE001
        _log.debug("rune map load failed: %s", exc)
    return out

# Cached at module load
_ITEM_MAP = {}
_RUNE_MAP = {}


# -- Database ------------------------------------------------------------------

_db_lock = threading.Lock()

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
    # RM-413 (RM-233 shape): read the adopted mode; warn, never raise.
    jm_row = conn.execute("PRAGMA journal_mode=WAL").fetchone()
    journal_mode = str(jm_row[0]).lower() if jm_row else "unknown"
    if journal_mode != "wal" and str(_DB_PATH) not in _WAL_WARNED:
        _WAL_WARNED.add(str(_DB_PATH))
        _log.warning(
            "postgame journal_mode fell back to %r (wanted wal): %s - "
            "concurrent readers WILL block writers on this database",
            journal_mode, _DB_PATH)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn

def _ensure_schema() -> None:
    """Create all mode tables if they don't exist."""
    with _db_lock:
        conn = _get_conn()
        try:
            for sql in _MODES_SQL.values():
                for raw_stmt in sql.split(";"):
                    stmt = raw_stmt.strip()
                    if stmt:
                        conn.execute(stmt)
            _raw_docs.ensure_schema(conn)
            _fill_blank_champion_names(conn)
            conn.commit()
            _log.debug("postgame_stats DB schema OK (%s)", _DB_PATH)
        except Exception as exc:  # noqa: BLE001
            _log.error("postgame_stats schema error: %s", exc)
        finally:
            conn.close()


def _fill_blank_champion_names(conn: sqlite3.Connection) -> None:
    """Fill the blank champion names of stored rows from their champion id."""
    for blanks_sql, fill_sql, _own_sql in _REPAIR_SQL.values():
        for (champ_id,) in conn.execute(blanks_sql).fetchall():
            name = champion_name_by_key(champ_id)
            if name:
                cur = conn.execute(fill_sql, (name, champ_id))
                _log.info("postgame: named %d stored row(s) %s", cur.rowcount, name)


def _update_own_rows(puuid: str) -> None:
    """Set the local flag on every stored row that carries this puuid."""
    with _db_lock:
        conn = _get_conn()
        try:
            for _blanks_sql, _fill_sql, own_sql in _REPAIR_SQL.values():
                conn.execute(own_sql, (puuid,))
            conn.commit()
        finally:
            conn.close()


def _flag_stored_own_rows(puuid: str) -> None:
    """Flag the stored rows that carry the operator's own puuid (best effort)."""
    if not puuid:
        return
    try:
        _update_own_rows(puuid)
    except sqlite3.Error as exc:
        _log.warning("postgame: stored own rows not flagged: %s", exc)


def _save_raw_document(match_id, kind: str, doc) -> None:
    """RM-611: retain one raw document the collector already fetched.

    Best-effort and isolated: a failure here is logged and swallowed so it
    can never cost the parsed capture it rides on. No network call.
    """
    match_id = str(match_id or "").strip()
    if not match_id or not isinstance(doc, dict):
        return
    try:
        with _db_lock:
            conn = _get_conn()
            try:
                if _raw_docs.store(conn, match_id, kind, doc):
                    _log.info("postgame: retained raw %s for match %s",
                              kind, match_id)
                conn.commit()
            finally:
                conn.close()
    except Exception as exc:  # noqa: BLE001
        _log.warning("postgame: raw %s not retained for match %s: %s",
                     kind, match_id, exc)


def _rate_tft_game(game_id) -> None:
    """s134 N8: re-rate a TFT game from the store record that just landed.

    The lifecycle game-end rating can run before the EOG capture (match 3:
    rating 09:28:52, EOG record 09:29:44) and always runs before the
    match-history record, so the rating catches up here: the game's
    match_history.db row is corrected in place and last_tft.json is rewritten
    when this is the newest game (performance_tracker.rate_tft_game). Called
    only after a NEW record was persisted. Best-effort: never costs the
    capture. RM-904: "rated" is logged only when the match_history.db row
    landed (the report's "db_written"); a grade whose row did not land is a
    warning, beside performance_tracker's ERROR."""
    try:
        import performance_tracker as _pt
        rep: dict = {}
        grade, _notes = _pt.rate_tft_game(_RATING_ROOT, game_id, report=rep)
        if grade and rep.get("db_written"):
            _log.info("postgame: TFT game %s rated %s from the store", game_id, grade)
        elif grade:
            _log.warning("postgame: TFT game %s rating NOT saved: grade %s computed but "
                         "its match_history.db row did not land (see the ERROR above)",
                         game_id, grade)
    except Exception as exc:  # noqa: BLE001
        _log.warning("postgame: TFT game %s rating not refreshed: %s", game_id, exc)


# -- Stat extraction helpers ---------------------------------------------------

def _s(stats: dict, *keys, default=0):
    """Try multiple field name variants (CAPS + camelCase) and return first found."""
    for k in keys:
        v = stats.get(k)
        if v is None:
            v = stats.get(k.upper())
        if v is None:
            v = stats.get(k.lower())
        if v is not None:
            # Audit cycle 10 (P2-W1-app-B): NaN/inf from a malformed JSON
            # payload is treated as missing - int(NaN) raises ValueError
            # (returning the NaN itself pre-fix) and int(inf) raises an
            # UNCAUGHT OverflowError that sank the whole match save.
            if isinstance(v, float) and not math.isfinite(v):
                continue
            try:
                return int(v)
            except (ValueError, TypeError, OverflowError):
                # A container cannot be bound to a column: treat as missing.
                if isinstance(v, str):
                    return v
    return default


def _int(v, default: int = 0) -> int:
    """Safe int coercion for JSON-boundary numerics (LCU EOG / match
    history payloads). NaN, +/-inf, None, and non-numeric garbage all
    fall back to ``default`` instead of raising (audit cycle 10)."""
    try:
        f = float(v)
    except (ValueError, TypeError):
        return default
    if not math.isfinite(f):
        return default
    return int(f)


def _champion_name(player: dict) -> str:
    """Return the display name of a player's champion, or an empty string."""
    # S144-T-3084: the LCU sends championId alone, and a payload name can be the
    # DDragon id ("MonkeyKing"); every reader of the column keys on the display name.
    champ_id = _int(player.get("championId") or player.get("champion_id"))
    by_id = champion_name_by_key(champ_id) if champ_id > 0 else ""
    obj = player.get("champion")
    names = (by_id, player.get("championName"), player.get("champion_name"),
             obj.get("name") if isinstance(obj, dict) else "")
    return next((n for n in names if n and isinstance(n, str)), "")


def _ident(value: object) -> str:
    """Return an account id as text, or an empty string when it names nobody."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    text = str(value).strip()
    return "" if text == "0" else text


def _player_ids(obj: object) -> set[tuple[str, str]]:
    """Return the account ids an LCU player or summoner object carries."""
    if not isinstance(obj, dict):
        return set()
    return {(key, _ident(obj.get(key))) for key in ("puuid", "summonerId") if _ident(obj.get(key))}


def _local_player(eog: dict, teams: list) -> dict | None:
    """Return the operator's own player entry, or None when it is not certain."""
    # Account ids first: the TFT block flags all 8 players (S135 N13), so a
    # flag counts only when exactly one player carries it.
    players = [p for team in teams for p in _dict_players(team)]
    own = _player_ids(eog.get("localPlayer"))
    hits = [p for p in players if own & _player_ids(p)]
    if not hits:
        hits = [p for p in players if p.get("isLocalPlayer") or p.get("is_local_player")]
    return hits[0] if len(hits) == 1 else None


def _with_local_player(eog: dict, summoner: object) -> dict:
    """Return a copy of the block that names the LCU summoner as its local player."""
    ids = dict(_player_ids(summoner))
    return {**eog, "localPlayer": ids} if ids else eog


def _verdict(value: object) -> str:
    """Return WIN or LOSS for a payload win flag, or an empty string for neither."""
    word = str(value).strip().lower()
    if word in {"win", "1", "true"}:
        return "WIN"
    return "LOSS" if word in {"fail", "loss", "0", "false"} else ""


def _team_result(team: dict, player: dict) -> str:
    """Return a player's WIN / LOSS, or an empty string when the payload has none."""
    # S144-T-3086: the LCU block says isWinningTeam and match history says win;
    # reading "win" alone stored every end-of-game player as a LOSS. A stats
    # WIN of 0 alone is not a loss: the LCU marks a loser with LOSE.
    raw = player.get("stats")
    stats = raw if isinstance(raw, dict) else {}
    own = stats.get("win")
    if isinstance(own, bool):
        return _verdict(own)
    if _verdict(stats.get("WIN")) == "WIN":
        return "WIN"
    if _verdict(stats.get("LOSE")) == "WIN":
        return "LOSS"
    return _verdict(team.get("isWinningTeam")) or _verdict(team.get("win"))


def _parse_player(player: dict, team_result: str,
                  team_comp: list, enemy_comp: list,
                  item_map: dict, rune_map: dict,
                  game_mode: str) -> dict:
    """
    Parse one player entry from the EOG stats block into a flat dict
    ready for database insertion.
    """
    stats = player.get("stats", {})
    if not isinstance(stats, dict):
        stats = {}

    # Identity
    summoner_name = (player.get("summonerName") or
                     player.get("riotIdGameName") or
                     player.get("displayName") or "")
    game_name  = player.get("riotIdGameName") or player.get("gameName") or summoner_name
    tag_line   = player.get("tagLine") or player.get("riotIdTagline") or ""
    puuid      = player.get("puuid") or ""
    champ_id   = _s(player, "championId", "champion_id", default=0)
    champ_name = _champion_name(player)
    position   = (player.get("selectedPosition") or player.get("teamPosition") or
                  player.get("detectedTeamPosition") or "")
    is_local   = int(bool(player.get("isLocalPlayer") or player.get("is_local_player")))

    # Items (stat keys: ITEM0..ITEM6  or  item0..item6, else the player's list)
    item_ids = [_s(stats, f"ITEM{i}", f"item{i}", default=0) for i in range(7)]
    if not any(item_ids):
        listed = [_int(v) for v in _as_list(player.get("items"))[:7]]
        item_ids = listed + [0] * (7 - len(listed))
    items = [(iid, item_map.get(iid, "") if iid else "") for iid in item_ids]

    # Summoner spells (player-level, not stats)
    sp1_id = _s(player, "spell1Id", "SPELL1", "summoner1Id", default=0)
    sp2_id = _s(player, "spell2Id", "SPELL2", "summoner2Id", default=0)
    if sp1_id == 0:
        sp1_id = _s(stats, "SPELL1", "spell1", default=0)
    if sp2_id == 0:
        sp2_id = _s(stats, "SPELL2", "spell2", default=0)

    # Runes - try player.perks first (cleaner), then stats.PERK*
    perks = player.get("perks") or {}
    if isinstance(perks, dict):
        perk_ids  = _as_list(perks.get("perkIds") or perks.get("perk_ids"))
        perk_pri  = _int(perks.get("perkStyle") or perks.get("perkPrimaryStyle") or 0)
        perk_sub  = _int(perks.get("perkSubStyle") or perks.get("perkSecondaryStyle") or 0)
    else:
        perk_ids = []
        perk_pri = perk_sub = 0

    # Fallback: read PERK0..PERK8 from stats
    if not perk_ids:
        for i in range(9):
            v = _s(stats, f"PERK{i}", f"perk{i}", default=None)
            if v:
                perk_ids.append(v)
    if not perk_pri:
        perk_pri = _s(stats, "PERK_PRIMARY_STYLE", "perkPrimaryStyle", default=0)
    if not perk_sub:
        perk_sub = _s(stats, "PERK_SUB_STYLE", "perkSubStyle", "PERK_SECONDARY_STYLE", default=0)

    keystone_id   = perk_ids[0] if perk_ids else 0
    stat_shards   = perk_ids[6:9] if len(perk_ids) >= 9 else [0, 0, 0]
    rune_names    = [rune_map.get(rid, "") for rid in perk_ids]

    return {
        "summoner_name":      summoner_name,
        "game_name":          game_name,
        "tag_line":           tag_line,
        "puuid":              puuid,
        "champion_id":        champ_id,
        "champion_name":      champ_name,
        "team_result":        team_result,
        "is_local_player":    is_local,
        "position":           position,
        # KDA
        "kills":              _s(stats, "CHAMPIONS_KILLED", "KILLS", "kills"),
        "deaths":             _s(stats, "NUM_DEATHS", "DEATHS", "deaths"),
        "assists":            _s(stats, "ASSISTS", "assists"),
        "level":              _s(stats, "CHAMPION_LEVEL", "champLevel", "level"),
        "cs":                 _s(stats, "MINIONS_KILLED", "minionsKilled", "cs"),
        "gold_earned":        _s(stats, "GOLD_EARNED", "goldEarned"),
        # Damage
        "dmg_total":          _s(stats, "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS", "totalDamageDealtToChampions"),
        "dmg_physical":       _s(stats, "PHYSICAL_DAMAGE_DEALT_TO_CHAMPIONS", "physicalDamageDealtToChampions"),
        "dmg_magic":          _s(stats, "MAGIC_DAMAGE_DEALT_TO_CHAMPIONS", "magicDamageDealtToChampions"),
        "dmg_true":           _s(stats, "TRUE_DAMAGE_DEALT_TO_CHAMPIONS", "trueDamageDealtToChampions"),
        "dmg_total_all":      _s(stats, "TOTAL_DAMAGE_DEALT", "totalDamageDealt"),
        "dmg_to_obj":         _s(stats, "TOTAL_DAMAGE_DEALT_TO_OBJECTIVES", "DAMAGE_DEALT_TO_OBJECTIVES",
                                 "damageDealtToObjectives"),
        "dmg_to_turrets":     _s(stats, "TOTAL_DAMAGE_DEALT_TO_TURRETS", "DAMAGE_DEALT_TO_TURRETS",
                                 "damageDealtToTurrets"),
        "dmg_taken":          _s(stats, "TOTAL_DAMAGE_TAKEN", "totalDamageTaken"),
        "dmg_healed":         _s(stats, "TOTAL_HEAL", "totalHeal", "totalHealsOnTeammates"),
        # Vision
        "vision_score":       _s(stats, "VISION_SCORE", "visionScore"),
        "wards_placed":       _s(stats, "WARD_PLACED", "WARDS_PLACED", "wardsPlaced"),
        "wards_killed":       _s(stats, "WARD_KILLED", "WARDS_KILLED", "wardsKilled"),
        "ctrl_wards_bought":  _s(stats, "VISION_WARDS_BOUGHT_IN_GAME", "controlWardsPlaced", "visionWardsBoughtInGame"),
        # Objectives
        "turrets_killed":     _s(stats, "TURRETS_KILLED", "turretKills"),
        "inhibs_killed":      _s(stats, "INHIBITOR_KILLS", "inhibitorKills"),
        # Multikills
        "double_kills":       _s(stats, "DOUBLE_KILLS", "doubleKills"),
        "triple_kills":       _s(stats, "TRIPLE_KILLS", "tripleKills"),
        "quadra_kills":       _s(stats, "QUADRA_KILLS", "quadraKills"),
        "penta_kills":        _s(stats, "PENTA_KILLS", "pentaKills"),
        "largest_kill_spree": _s(stats, "LARGEST_KILLING_SPREE", "largestKillingSpree"),
        "longest_alive_s":    _s(stats, "LONGEST_TIME_SPENT_LIVING", "longestTimeSpentLiving"),
        "time_cc_others_s":   _s(stats, "TOTAL_CC_TIME", "totalTimeCCingOthers"),
        # Items
        "item0_id": items[0][0], "item0_name": items[0][1],
        "item1_id": items[1][0], "item1_name": items[1][1],
        "item2_id": items[2][0], "item2_name": items[2][1],
        "item3_id": items[3][0], "item3_name": items[3][1],
        "item4_id": items[4][0], "item4_name": items[4][1],
        "item5_id": items[5][0], "item5_name": items[5][1],
        "item6_id": items[6][0], "item6_name": items[6][1],
        # Spells
        "spell1_id": sp1_id, "spell1_name": _SPELL_ID_MAP.get(sp1_id, ""),
        "spell2_id": sp2_id, "spell2_name": _SPELL_ID_MAP.get(sp2_id, ""),
        # Runes
        "rune_keystone_id":    keystone_id,
        "rune_keystone_name":  rune_map.get(keystone_id, ""),
        "rune_primary_id":     perk_pri,
        "rune_primary_name":   rune_map.get(perk_pri, ""),
        "rune_secondary_id":   perk_sub,
        "rune_secondary_name": rune_map.get(perk_sub, ""),
        "rune_page_name":      player.get("runes", {}).get("name", "") if isinstance(player.get("runes"), dict) else "",
        "rune_ids_json":       json.dumps(perk_ids),
        "rune_names_json":     json.dumps(rune_names),
        "stat_shard1":         stat_shards[0] if stat_shards else 0,
        "stat_shard2":         stat_shards[1] if len(stat_shards) > 1 else 0,
        "stat_shard3":         stat_shards[2] if len(stat_shards) > 2 else 0,
        # Context
        "team_comp_json":  json.dumps(team_comp),
        "enemy_comp_json": json.dumps(enemy_comp),
        "raw_stats_json":  json.dumps(stats),
    }


def _as_list(v) -> list:
    """``v`` when it is a list, else an empty list.

    A dict where a list was expected iterates to its string KEYS, which is how
    a wrong-shape payload field reaches ``.get`` on a ``str``.
    """
    return v if isinstance(v, list) else []


def _dict_players(team: dict) -> list:
    """The dict-shaped entries of a team's ``players``, and nothing else.

    ``players`` is payload data. A non-list value (a dict iterates to its
    string KEYS) and non-dict members both used to reach ``p.get(...)`` and
    raise ``AttributeError`` - see the note in ``_save_eog``.
    """
    raw = team.get("players")
    if not isinstance(raw, list):
        return []
    return [p for p in raw if isinstance(p, dict)]


def _lol_eog_has_players(eog) -> bool:
    """True when a LoL EOG block carries a non-empty teams / players /
    allPlayers list - the shapes _save_eog normalises."""
    if not isinstance(eog, dict):
        return False
    return any(isinstance(eog.get(k), list) and eog.get(k)
               for k in ("teams", "players", "allPlayers"))


def _save_eog(eog: dict, game_mode: str, item_map: dict, rune_map: dict) -> None:
    """Parse and save a full EOG stats block to the appropriate mode tables."""
    mode      = _norm_mode(game_mode)
    tbl       = mode.lower()
    match_id  = str(eog.get("gameId") or eog.get("game_id") or "")
    if not match_id:
        _log.warning("postgame: no gameId in EOG data - skip")
        return

    captured_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    game_len    = _int(eog.get("gameLength") or eog.get("gameDuration") or 0)
    map_id      = _int(eog.get("mapId") or 0)
    patch       = str(eog.get("gameVersion") or eog.get("patch") or "")

    # Normalise teams structure - LCU EOG uses {"teams": [...]} or flat player list
    teams = eog.get("teams") or []
    if not teams:
        # Some versions have players directly under the EOG block
        players_raw = eog.get("players") or eog.get("allPlayers") or []
        if players_raw:
            # No team entry, so no team verdict: each player's own stats decide.
            teams = [{"teamId": 100, "players": players_raw}]

    if not teams:
        _log.warning("postgame: no teams data in EOG block for match %s", match_id)
        return

    # A wrong-shape entry must cost that ENTRY, never the whole match (lane 8
    # deep audit, 2026-08-03). This block sits OUTSIDE the try that guards the
    # database work below, and LCU payloads are not RC-authored, so a single
    # non-dict entry in `teams` - or in any team's `players` - raised
    # AttributeError out of _save_eog entirely and, on the sync collector
    # path, killed the collector thread with it. Measured pre-fix:
    # teams=["x"], teams=[{"players": ["x"]}] and teams=[{"players": {}}] all
    # raised. Same root cause as LEDGER 1176 (core/rofl_archive.py crashed its
    # whole extract loop on ONE wrong-shape statsJson): a per-entry shape
    # assumption inside a loop over payload data.
    malformed = len(teams) - len([t for t in teams if isinstance(t, dict)])
    teams = [t for t in teams if isinstance(t, dict)]
    if malformed:
        _log.warning("postgame: skipped %d non-dict team entries for match %s",
                     malformed, match_id)
    if not teams:
        _log.warning("postgame: no well-formed team entries for match %s", match_id)
        return

    # Build team comps
    team_champs = {}  # teamId -> [champion names]
    for team in teams:
        tid = _int(team.get("teamId", 100), 100)
        team_champs[tid] = [_champion_name(p) or "?" for p in _dict_players(team)]

    all_team_ids = list(team_champs.keys())
    local_player = _local_player(eog, teams)

    with _db_lock:
        conn = _get_conn()
        try:
            # 2026-04-27 audit: collapse SELECT-then-INSERT into one
            # INSERT OR IGNORE so a same-process race on _db_lock release
            # (or a parallel external writer of the same DB) can't sneak
            # a second insert between the existence check and the write.
            cur = conn.execute(
                f"""INSERT OR IGNORE INTO {tbl}_matches
                    (match_id, game_mode, map_id, game_duration_s, patch, captured_at, raw_mode_string)
                    VALUES (?,?,?,?,?,?,?)""",
                (match_id, mode, map_id, game_len, patch, captured_at, game_mode)
            )
            if cur.rowcount == 0:
                _log.info("postgame: match %s already stored - skip", match_id)
                return

            # Insert player rows
            for team in teams:
                tid     = _int(team.get("teamId", 100), 100)
                players = _dict_players(team)

                enemy_ids = [t for t in all_team_ids if t != tid]
                enemy_comp = []
                for eid in enemy_ids:
                    enemy_comp.extend(team_champs.get(eid, []))
                team_comp = team_champs.get(tid, [])

                for player in players:
                    row = _parse_player(
                        player, _team_result(team, player), team_comp, enemy_comp,
                        item_map, rune_map, mode
                    )
                    row["is_local_player"] = int(player is local_player)
                    row["match_id"]  = match_id
                    row["game_mode"] = mode
                    row["team_id"]   = tid

                    cols   = ", ".join(row.keys())
                    ph     = ", ".join("?" * len(row))
                    vals   = list(row.values())
                    conn.execute(
                        f"INSERT INTO {tbl}_player_stats ({cols}) VALUES ({ph})", vals
                    )

            conn.commit()
            player_count = sum(len(_dict_players(t)) for t in teams)
            _log.info(
                "postgame: saved match %s  mode=%s  players=%d  duration=%ds",
                match_id, mode, player_count, game_len
            )
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            _log.error("postgame: save failed for match %s: %s", match_id, exc)
        finally:
            conn.close()


def _save_item_events(match_id: str, mode: str,
                      events: list, item_map: dict) -> None:
    """Save item purchase timeline events (best-effort)."""
    if not events:
        return
    tbl = _norm_mode(mode).lower()
    rows = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        ev_type = ev.get("type") or ev.get("eventType") or ""
        if ev_type not in ("ITEM_PURCHASED", "ITEM_SOLD", "ITEM_UNDO", "ITEM_DESTROYED"):
            continue
        item_id = _int(ev.get("itemId") or 0)
        rows.append((
            match_id,
            tbl.upper(),
            ev.get("participantId") or ev.get("summonerName") or "",
            ev.get("championName") or "",
            ev_type,
            item_id,
            item_map.get(item_id, ""),
            _int(ev.get("timestamp") or 0) // 1000,
        ))
    if not rows:
        return
    with _db_lock:
        conn = _get_conn()
        try:
            conn.executemany(
                f"""INSERT INTO {tbl}_item_events
                    (match_id, game_mode, summoner_name, champion_name,
                     event_type, item_id, item_name, timestamp_s)
                    VALUES (?,?,?,?,?,?,?,?)""",
                rows
            )
            conn.commit()
            _log.info("postgame: saved %d item events for match %s", len(rows), match_id)
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            _log.debug("postgame: item events save failed: %s", exc)
        finally:
            conn.close()


# -- LCU HTTP helper -----------------------------------------------------------

class PostgameCollector:
    """
    Background worker that monitors the LCU gameflow phase and captures
    end-of-game statistics when the client enters the post-game lobby.

    Usage:
        collector = PostgameCollector(lcu_client)
        collector.start()                   # starts monitoring thread
        collector.trigger(game_mode)        # called by game lifecycle on game end
        collector.stop()
    """

    # How long to poll for EOG phase after game_end signal (seconds)
    _EOG_TIMEOUT_S  = 120
    # Y-01: a history-fallback game is pinned for the rewind live writer only
    # if it ended no earlier than (trigger time - this slack). gameCreation is
    # stamped before the loading screen, so creation + duration UNDER-states
    # the real end by the load time; 300 s covers that. A previous game ended
    # at least one champ select + load + 3 min remake ago, so it stays out.
    _HISTORY_PIN_SLACK_S = 300.0
    # S144-Q-259: at the trigger deadline a per-round file names the ended
    # game only when it was written no earlier than (trigger time - this
    # slack). read_eog alone still serves a file up to EOG_MAX_AGE_S 300 s
    # old at the 120 s deadline, so a TFT match finished up to ~180 s before
    # a short League game's trigger claimed that game's end and skipped its
    # LoL history fallback. 90 s covers the end-screen dwell plus the feed's
    # game-end debounce of a real Riot-Client TFT exit; an SR game ending
    # inside it would need the TFT exit, a League launch, a load and the
    # whole game in 90 s. Reverses if: a live Riot-Client TFT exit is
    # measured with its final file written more than 90 s before the
    # trigger (raise it), or an SR game is measured ending within 90 s of a
    # TFT final write (lower it or add a second discriminator).
    _PER_ROUND_TRIGGER_SLACK_S = 90.0
    # Poll interval while waiting for EOG phase
    _POLL_INTERVAL  = 3.0
    # Short delay after EOG phase detected before fetching (client needs moment to populate)
    _FETCH_DELAY    = 4.0
    # RM-616: the trigger wait doubles as the idle tick that watches the LCU
    # for a TFT post-game on its own. The standalone TFT client gives RC no
    # Live Client feed (s134 QA D1), so the lifecycle game-end trigger may
    # never fire for TFT, and tft-eog-stats 404s once the client is back in
    # Lobby. One tiny gameflow-phase GET per tick outside post-game.
    _IDLE_WAIT_S    = 5.0
    # TFT match-history backfill: games per read, retry cadence while an
    # EOG-captured game still lacks its history record, and how long to try.
    _TFT_HISTORY_COUNT    = 5
    _TFT_HISTORY_MAX = 20   # the most games one read asks for
    _TFT_HISTORY_RETRY_S  = 60.0
    _TFT_HISTORY_WINDOW_S = 900.0

    def __init__(self, lcu_client):
        self._lcu   = lcu_client
        self._ssl   = ssl.create_default_context()
        self._ssl.check_hostname = False
        self._ssl.verify_mode   = ssl.CERT_NONE
        self._stop  = threading.Event()
        self._trigger = threading.Event()
        self._game_mode_hint = "CLASSIC"
        self._trigger_at: Optional[float] = None
        self._thread: Optional[threading.Thread] = None
        self._task: Optional[Any] = None

        # Pre-load lookup maps (warm cache)
        global _ITEM_MAP, _RUNE_MAP
        if not _ITEM_MAP:
            _ITEM_MAP = _load_item_map()
        if not _RUNE_MAP:
            _RUNE_MAP = _load_rune_map()

        _ensure_schema()

    # -- Public API ----------------------------------------------------------

    def start(self) -> None:
        """Start the background monitoring thread."""
        if self._thread and self._thread.is_alive():
            return
        if self._task is not None:
            return
        self._stop.clear()
        try:
            from app._loop import get_loop as _get_loop
            _sched = _get_loop()
        except Exception:  # noqa: BLE001
            _sched = None
        if _sched is not None:
            self._task = _sched.spawn_task(self._run_async())
            _log.info("PostgameCollector started (async)")
        else:
            self._thread = threading.Thread(
                target=self._run, daemon=True, name="rc.postgame"
            )
            self._thread.start()
            _log.info("PostgameCollector started (thread)")

    def stop(self) -> None:
        """Signal the monitoring thread to stop."""
        self._stop.set()
        self._trigger.set()
        if self._task is not None:
            try: self._task.cancel()
            except Exception: pass  # noqa: BLE001
            self._task = None

    def trigger(self, game_mode: str = "CLASSIC") -> None:
        """
        Called by game lifecycle when a game ends.
        Arms the EOG collection for the next post-game lobby detection.
        """
        self._game_mode_hint = game_mode
        self._trigger_at = time.time()
        self._trigger.set()
        _log.info("PostgameCollector: triggered for mode=%s", game_mode)

    # -- Internal ------------------------------------------------------------

    def _run(self) -> None:
        """Background loop - waits for trigger, then captures EOG data."""
        while not self._stop.is_set():
            # Wait for a game-end trigger; a timeout is the RM-616 idle tick.
            triggered = self._trigger.wait(timeout=self._IDLE_WAIT_S)
            if self._stop.is_set():
                break
            if not triggered:
                self._idle_tick_guarded()
                continue
            self._trigger.clear()
            # Lane 8 deep audit 2026-08-03: this call was UNGUARDED while the
            # async twin below wrapped the identical one. Measured: one raising
            # capture killed this thread outright and a second trigger() never
            # reached _capture_after_trigger, so every later game in the
            # process recorded nothing, silently. Nothing revives it: start()
            # WOULD build a fresh thread (its guard is .is_alive(), not mere
            # existence - measured), but nothing calls it a second time.
            # init_collector is one-shot behind `if _collector is None`, and
            # the per-game path in app/_game_lifecycle.py (the `_pgc.trigger` call) only calls
            # trigger(). One bad payload must cost one game, not the collector.
            try:
                self._capture_after_trigger(self._game_mode_hint)
            except Exception as exc:  # noqa: BLE001
                _log.error("PostgameCollector tick failed: %s", exc, exc_info=True)

    async def _run_async(self) -> None:
        """Async equivalent of _run - wraps the blocking trigger.wait + the
        EOG-poll/HTTP burst in asyncio.to_thread so the AppLoop never
        blocks on the embedded time.sleep + synchronous LCU calls."""
        while not self._stop.is_set():
            triggered = await asyncio.to_thread(self._trigger.wait, self._IDLE_WAIT_S)
            if self._stop.is_set():
                break
            if not triggered:
                try:
                    await asyncio.to_thread(self._idle_tick_guarded)
                except asyncio.CancelledError:
                    return
                continue
            self._trigger.clear()
            try:
                await asyncio.to_thread(self._capture_after_trigger, self._game_mode_hint)
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001
                _log.error("PostgameCollector async tick failed: %s", exc, exc_info=True)

    def _capture_after_trigger(self, game_mode: str) -> None:
        """One trigger cycle: poll for EOG phase, capture when seen, fall
        back to match history if timeout. Shared by sync + async paths."""
        _log.info("PostgameCollector: waiting for EndOfGame phase (mode=%s)", game_mode)
        # S144-Q-259: wall clock, as the per-round file's mtime is. A cycle
        # with no trigger time (a collector built without trigger()) is
        # bounded by its own start, a few ms after any trigger() would be.
        trigger_at = getattr(self, "_trigger_at", None) or time.time()
        deadline = time.monotonic() + self._EOG_TIMEOUT_S
        captured = False
        seen_postgame = False
        while time.monotonic() < deadline and not self._stop.is_set():
            phase = self._get_gameflow_phase()
            # Substring on purpose: PreEndOfGame counts (the TFT document is
            # served there, measured s134). Until D5 this never matched at all.
            if phase and "EndOfGame" in phase:
                if not seen_postgame:
                    seen_postgame = True
                    _log.info("PostgameCollector: %s phase detected, waiting %ss then fetching",
                              phase, self._FETCH_DELAY)
                    time.sleep(self._FETCH_DELAY)
                # EOG only, retried while post-game: a document that is not
                # ready on the first read must not hand the game to a history
                # fallback that may still list the PREVIOUS game first.
                captured = self._capture_from_eog(game_mode)
                if captured:
                    break
            time.sleep(self._POLL_INTERVAL)
        if not captured:
            # S144-R-21: in the Riot-Client launch of TFT the League phase
            # stays "None", so no EOG phase is ever seen, and on_game_end's
            # hint defaults to "CLASSIC" - whose fallback reads LoL history.
            # A FINISHED per-round file that is positively the game TFT.log
            # names says the ended game is that TFT game: store it (or find
            # it stored) and take no LoL route. Read only at the deadline,
            # never mid-poll, and only a file written no earlier than
            # trigger - _PER_ROUND_TRIGGER_SLACK_S (S144-Q-259): a TFT file
            # of a match that ended before a short League game is still
            # fresh to read_eog here, but it is not this end.
            if self._capture_tft_per_round(
                    skip_stored=False,
                    not_before=trigger_at - self._PER_ROUND_TRIGGER_SLACK_S):
                _log.info("PostgameCollector: no EOG document by the deadline; the TFT "
                          "client's per-round file records the ended game (hint %s), "
                          "no match history fallback", game_mode)
                return
            _log.info("PostgameCollector: no EOG document by the deadline (post-game seen: %s), "
                      "trying match history fallback", seen_postgame)
            self._capture_history_fallback(game_mode)

    def _capture(self, game_mode: str) -> bool:
        """Try all EOG endpoints in order. Returns True if something was saved."""
        if self._capture_from_eog(game_mode):
            return True
        # Fallback: try match history
        return self._capture_history_fallback(game_mode)

    def _capture_from_eog(self, game_mode: str) -> bool:
        """The EOG half of _capture: True when an EOG document was saved."""
        if _norm_mode(str(game_mode or "")) == "TFT":
            return self._capture_tft_eog()
        eog = self._fetch_eog_stats_block()
        if not eog:
            return False
        if _tft_placement.is_tft_doc(eog):
            # N4: the hint can say CLASSIC for a standalone-client TFT game (no
            # Live Client state). A TFT block is never saved as an SR match
            # and never pins the LoL rewind writer.
            return self._capture_tft_eog(doc_hint=eog)
        summoner = self._publish_game_end_pin(eog, mode_hint=game_mode)
        self._attach_moment_marks(eog)
        block = _with_local_player(eog, summoner)
        _save_eog(block, game_mode, _ITEM_MAP, _RUNE_MAP)
        _flag_stored_own_rows(dict(_player_ids(summoner)).get("puuid", ""))
        _save_raw_document(eog.get("gameId"), "eog", eog)
        # Best-effort: try to get item timeline from match history
        self._try_fetch_timeline(str(eog.get("gameId") or ""), game_mode)
        return True

    def _capture_history_fallback(self, game_mode: str) -> bool:
        """The match-history half of _capture, product-aware (RM-616): the
        LoL product route for LoL modes, the TFT product route for TFT."""
        if _norm_mode(str(game_mode or "")) == "TFT":
            return bool(self._tft_history_backfill())
        return self._capture_via_history(game_mode)

    # -- RM-616: TFT post-game ------------------------------------------------

    def _tft_state(self) -> dict:
        """Per-collector TFT bookkeeping, created lazily so a collector built
        without __init__ (the test idiom) works too."""
        st = self.__dict__.get("_tft")
        if st is None:
            st = {"backfilled": False, "awaiting": {}, "history_next_at": 0.0,
                  "idle_error_logged": False}
            self.__dict__["_tft"] = st
        return st

    def _capture_tft_eog(self, session=None, require_session: bool = False,
                         doc_hint=None) -> bool:
        """Fast path: read /lol-end-of-game/v1/tft-eog-stats (else the game
        client's gameclient-eog-stats-block, N4 - `doc_hint` when the caller
        already holds it), check it belongs to the gameflow session's game,
        store the sanitised record. True when the game's EOG record is (now)
        stored."""
        doc = self._lcu_get(_tft_placement.EOG_PATH)
        rec = _tft_placement.parse_eog(doc)
        if rec is None:
            doc = (doc_hint if doc_hint is not None
                   else self._lcu_get(_tft_placement.GAMECLIENT_EOG_PATH))
            # S135 N13: this block flags all 8 players isInteractable in a
            # human lobby; the local entry is the one carrying OUR summoner
            # id / puuid (one GET, only on this fallback).
            me = (self._lcu_get("/lol-summoner/v1/current-summoner")
                  if isinstance(doc, dict) else None)
            me = me if isinstance(me, dict) else {}
            rec = _tft_placement.parse_gameclient_eog(
                doc, local_summoner_id=me.get("summonerId"),
                local_puuid=me.get("puuid"))
        if rec is None:
            _log.debug("postgame: TFT EOG document unavailable")
            return False
        gid = rec["game_id"]
        if session is None:
            session = self._lcu_get(_GAMEFLOW_SESSION_PATH)
        sid = _tft_placement.session_game_id(session)
        if sid and sid != gid:
            _log.debug("postgame: TFT EOG document is game %s, session is %s - "
                       "not ready yet", gid, sid)
            return False
        if not sid and require_session:
            return False
        return self._store_tft_eog(rec, doc, "EOG")

    def _store_tft_eog(self, rec: dict, doc, origin: str) -> bool:
        """Persist one sanitised TFT eog record (append-only), retain its raw
        document scrubbed, re-rate the game, and open its history window
        while history lacks it. Shared by the LCU EOG path and the per-round
        file path (S144-R-21). True when the game's EOG record is (now)
        stored."""
        gid = rec["game_id"]
        st = self._tft_state()
        try:
            if _tft_placement.persist(rec):
                # RM-611 retention, scrubbed: no riot id / puuid reaches the db.
                _save_raw_document(gid, "eog", _tft_placement.scrub_raw(doc))
                _log.info("postgame: TFT game %s placement %s stored from %s",
                          gid, rec.get("local_placement"), origin)
                _rate_tft_game(gid)
        except Exception as exc:  # noqa: BLE001 - one bad write costs one record
            # The idle tick retries every few seconds on the post-game screen:
            # warn once per game, then debug.
            warned = st.setdefault("write_warned", set())
            log = _log.debug if gid in warned else _log.warning
            warned.add(gid)
            log("postgame: TFT EOG record for game %s not stored: %s", gid, exc)
            return False
        if not _tft_placement.has_record(gid, _tft_placement.SOURCE_HISTORY):
            st["awaiting"][gid] = time.time() + self._TFT_HISTORY_WINDOW_S
            st["history_next_at"] = 0.0
        return True

    # S144-R-21: the source_route of a record read from the TFT client's own
    # per-round file - never an LCU route, so its provenance stays honest.
    _PER_ROUND_ROUTE = "tft-client:TFTEoGStats.json"

    def _capture_tft_per_round(self, *, skip_stored: bool = True,
                               not_before: Optional[float] = None) -> bool:
        """S144-R-21: the Riot-Client launch of TFT (measured live 2026-11-08,
        S7). The League client idles in phase "None" with no session for the
        whole match, so neither LCU EOG path ever runs and, without an eog
        record, no history window opens. The game's own record is the TFT
        client's per-round file (TFTEoGStats.json).

        The game is the one TFT.log names (tft_standalone.client_log_state,
        the one tail S7 already reads - never a second reader), and only from
        a log read to its end. The file counts only when it is POSITIVELY that
        game's (tft_standalone.eog_for_game, S136 T10) and records a FINISHED
        game for the local player (tft_final_board.per_round_is_final): a
        mid-game standing never becomes a placement. The local entry is
        matched by the log's player id, else the LCU summoner (S135 N13).

        True when such a file names the game and its eog record is (now)
        stored. With `skip_stored` (the idle tick) a game whose eog record is
        already held returns False before the file is read; the trigger path
        passes False to learn whether the ended game is that stored TFT game.
        With `not_before` (the trigger path, S144-Q-259) a file whose write
        time (read_eog's `_mtime`) is earlier, missing or not finite is not
        that game's end: False, nothing stored (the idle tick, which passes
        no bound, still stores a finished file). Never raises."""
        st = self._tft_state()
        try:
            from tft import tft_final_board as _fb
            from tft import tft_standalone as _ts
            client = _ts.client_log_state()
            if not client.get("caught_up"):
                return False
            gid = str(client.get("game_id") or "")
            if not gid:
                return False
            stored = _tft_placement.has_record(gid, _tft_placement.SOURCE_EOG)
            if stored and skip_stored:
                return False
            doc = _ts.eog_for_game(_ts.read_eog(), gid)
            if doc is None:
                return False
            if not_before is not None and not self._written_since(doc, not_before):
                _log.debug("postgame: TFT per-round file of game %s predates this "
                           "trigger - not this game end", gid)
                return False
            sid, puuid = client.get("summoner_id"), None
            if not sid:
                me = self._lcu_get("/lol-summoner/v1/current-summoner")
                me = me if isinstance(me, dict) else {}
                sid, puuid = me.get("summonerId"), me.get("puuid")
            if not _fb.per_round_is_final(doc, summoner_id=sid):
                return False
            if stored:
                return True
            raw = {k: v for k, v in doc.items() if k != "_mtime"}
            rec = _tft_placement.parse_gameclient_eog(
                raw, local_summoner_id=sid, local_puuid=puuid)
            if rec is None or str(rec["game_id"]) != gid:
                return False
            rec["source_route"] = self._PER_ROUND_ROUTE
        except Exception as exc:  # noqa: BLE001 - a bad file is "no file"
            log = _log.debug if st.get("per_round_error_logged") else _log.warning
            st["per_round_error_logged"] = True
            log("postgame: TFT per-round file not usable: %s: %s",
                type(exc).__name__, exc)
            return False
        return self._store_tft_eog(rec, raw, "the TFT client's per-round file")

    @staticmethod
    def _written_since(doc: dict, not_before: float) -> bool:
        """S144-Q-259: True only when the per-round document's write time
        (read_eog stamps `_mtime`) is a finite number >= `not_before`. Fails
        CLOSED: a missing, boolean, non-numeric or non-finite stamp (or a
        non-finite bound) is False."""
        mt = doc.get("_mtime")
        if isinstance(mt, bool) or not isinstance(mt, (int, float)):
            return False
        try:
            mt, bound = float(mt), float(not_before)
        except (TypeError, ValueError, OverflowError):
            return False
        return math.isfinite(mt) and math.isfinite(bound) and mt >= bound

    def _tft_history_backfill(self, count: Optional[int] = None) -> Optional[int]:
        """Durable path: read the TFT match-history route (served in any
        phase) and store every game not yet held. Returns how many new
        history records landed, or None when the route could not be read
        (no summoner / no client), so a caller can retry."""
        st = self._tft_state()
        summoner = self._lcu_get("/lol-summoner/v1/current-summoner")
        puuid = summoner.get("puuid") if isinstance(summoner, dict) else None
        if not isinstance(puuid, str) or not puuid.strip():
            return None
        # S144-R-89: every game awaited, not only the newest few.
        count = count or min(self._TFT_HISTORY_MAX,
                             max(self._TFT_HISTORY_COUNT, len(st["awaiting"])))
        doc = self._lcu_get(_tft_placement.history_path(puuid, count))
        if not isinstance(doc, dict):
            return None
        raw_by_id = {}
        games = doc.get("games") if isinstance(doc, dict) else None
        for g in games if isinstance(games, list) else []:
            j = g.get("json") if isinstance(g, dict) else None
            if isinstance(j, dict) and j.get("game_id"):
                raw_by_id[str(j.get("game_id"))] = g
        new = 0
        # s134 N8: the first history read of a process re-rates EVERY game it
        # returns that the store holds, not only new records - a record that
        # landed while an older build ran (no re-rate hook) or while the
        # rating write failed is caught up here once; later reads re-rate
        # only what they add. rate_tft_game is idempotent (upsert by game id).
        rate_all = not st.get("history_rated_once")
        for rec in _tft_placement.parse_history(doc, puuid):
            gid = rec["game_id"]
            try:
                stored = _tft_placement.persist(rec)
                if stored:
                    new += 1
                    raw = raw_by_id.get(str(gid))
                    if raw is not None:
                        _save_raw_document(gid, "match", _tft_placement.scrub_raw(raw))
            except Exception as exc:  # noqa: BLE001
                _log.warning("postgame: TFT history record for game %s not stored: %s",
                             gid, exc)
                continue
            if stored or rate_all:
                _rate_tft_game(gid)
            st["awaiting"].pop(gid, None)
        st["history_rated_once"] = True
        if new:
            _log.info("postgame: TFT match history stored %d new game(s)", new)
        return new

    def _idle_tick(self) -> None:
        """One RM-616 idle check. Post-game TFT: the EOG fast path, matched
        on the gameflow session. Elsewhere: one history backfill per process,
        then only while an EOG-captured game still lacks its history record.
        With the League client fully closed, only the TFT per-round path."""
        phase = self._get_gameflow_phase()
        if not phase:
            # S144-Q-260: the Riot Client launches TFT as its own product, so
            # a match can run with the League client closed. The per-round
            # record needs no LCU when TFT.log carries the player id; history
            # waits for the League client. An unreadable phase while League
            # runs (credentials held) is a failed read: the LCU EOG path
            # owns that game, so nothing runs.
            if self._league_client_closed():
                self._capture_tft_per_round()
                self._hold_tft_windows()
            return
        st = self._tft_state()
        if phase in _POSTGAME_PHASES:
            # One decision per post-game screen: once the game is known to be
            # non-TFT or its EOG record is stored, stop re-reading the session.
            if st.get("postgame_done"):
                return
            session = self._lcu_get(_GAMEFLOW_SESSION_PATH)
            if not isinstance(session, dict):
                return
            if not _tft_placement.session_is_tft(session):
                st["postgame_done"] = True
                return
            sid = _tft_placement.session_game_id(session)
            if not sid:
                return
            if (_tft_placement.has_record(sid, _tft_placement.SOURCE_EOG)
                    or self._capture_tft_eog(session=session, require_session=True)):
                st["postgame_done"] = True
            return
        st["postgame_done"] = False
        # S144-R-21: outside a League game and post-game (the Riot-Client
        # launch keeps the phase at "None"), a finished per-round file of the
        # game TFT.log names stores its eog record and arms the history window
        # below. Never during a League-client game: there the LCU EOG path
        # above stores the richer record at post-game, and a knocked-out
        # player's per-round record must not pre-empt it (append-only store).
        if phase not in _LEAGUE_GAME_PHASES:
            self._capture_tft_per_round()
        now = time.time()
        for gid, until in list(st["awaiting"].items()):
            if now > until:
                st["awaiting"].pop(gid, None)
                _log.info("postgame: TFT game %s never reached match history in %ds",
                          gid, int(self._TFT_HISTORY_WINDOW_S))
        due = now >= st["history_next_at"] and (not st["backfilled"] or st["awaiting"])
        if due:
            # Throttled either way; the one-per-process backfill only counts
            # as done once the route was actually read.
            st["history_next_at"] = now + self._TFT_HISTORY_RETRY_S
            if self._tft_history_backfill() is not None:
                st["backfilled"] = True

    def _hold_tft_windows(self) -> None:
        # S144-R-89: no window runs down while League is closed, so every game
        # captured meanwhile is still awaited when it opens.
        awaiting = self._tft_state()["awaiting"]
        earliest = time.time() + self._TFT_HISTORY_WINDOW_S
        awaiting.update({gid: max(until, earliest) for gid, until in awaiting.items()})

    def _league_client_closed(self) -> bool:
        """S144-Q-260: True when RC's LCU client holds no credentials - the
        League client is closed (lcu/lcu_client.py clears `_port` / `_auth`
        when its lockfile goes) or was never seen. A failed GET while League
        runs keeps both, so it is not "closed". A collector built without
        __init__ (no `_lcu`) reads as closed."""
        lcu = self.__dict__.get("_lcu")
        return not (getattr(lcu, "_port", None) and getattr(lcu, "_auth", None))

    def _idle_tick_guarded(self) -> None:
        """The idle tick must never kill the collector loop. The first failure
        logs at warning, later ones at debug (the tick runs every few seconds)."""
        try:
            self._idle_tick()
        except Exception as exc:  # noqa: BLE001
            st = self._tft_state()
            if not st.get("idle_error_logged"):
                st["idle_error_logged"] = True
                _log.warning("postgame: TFT idle tick failed: %s", exc)
            else:
                _log.debug("postgame: TFT idle tick failed: %s", exc)

    def _publish_game_end_pin(self, eog: dict, summoner=None,
                              mode_hint: str = "") -> dict | None:
        """Y-01 (external reference M): hand the just-ended gameId to the
        rewind live writer through its pin file - the NON-frozen seam, since
        app/_game_lifecycle.py is frozen and does not know the gameId when it
        schedules the writer. Also carries the live Riot ID (LEDGER 357
        FUTURE). Best-effort: a failure here must never cost the capture.
        Returns the summoner it read, so the capture needs no second GET."""
        try:
            if summoner is None:
                summoner = self._lcu_get("/lol-summoner/v1/current-summoner")
            riot_id = None
            if isinstance(summoner, dict):
                name = str(summoner.get("gameName") or "").strip()
                tag = str(summoner.get("tagLine") or "").strip()
                if name and tag:
                    riot_id = (name, tag)
            from lib.rewind_live_writer import write_game_end_pin
            write_game_end_pin(
                eog.get("gameId") or eog.get("game_id"),
                queue_id=eog.get("queueId"),
                # The trigger hint is the Live Client gameMode (KIWI for
                # ARAM Mayhem) - the fallback when the EOG block has none.
                game_mode=eog.get("gameMode") or mode_hint or "",
                riot_id=riot_id)
        except Exception as exc:  # noqa: BLE001
            _log.debug("postgame: game-end pin not written: %s", exc)
        # RM-607: persist the live item tape under this proven-fresh gameId
        # (RC_ITEM_TAPE, default OFF). Hooked here, not in _save_eog, because
        # _save_eog also runs for a STALE history game; this method only runs
        # for the just-ended one. The store schedules a daemon Timer, so the
        # collector thread never waits. Own try: never costs the capture.
        try:
            from core.live_item_tape_store import on_game_end_if_enabled
            on_game_end_if_enabled(eog.get("gameId") or eog.get("game_id"))
        except Exception as exc:  # noqa: BLE001
            _log.debug("postgame: item-tape persist not scheduled: %s", exc)
        return summoner if isinstance(summoner, dict) else None

    def _attach_moment_marks(self, eog: dict, game_length_s=None) -> None:
        """RM-638 (X-38, external reference C): attach the in-game "mark this
        moment" presses for the just-ended game (core/moment_marks.py). Its OWN
        try-block, deliberately outside _publish_game_end_pin, so neither seam
        can cost the other or the capture."""
        try:
            from core import moment_marks
            if game_length_s is None:
                game_length_s = eog.get("gameLength") or eog.get("gameDuration")
            moment_marks.attach_for_game(
                eog.get("gameId") or eog.get("game_id"), game_length_s,
                getattr(self, "_trigger_at", None) or time.time())
        except Exception as exc:  # noqa: BLE001
            _log.debug("postgame: moment marks not attached: %s", exc)

    def _history_game_is_fresh(self, game: dict) -> bool:
        """True only when ``gameCreation`` (ms) + ``gameDuration`` (s) of a
        history game is >= trigger time - slack. Fails CLOSED: no trigger
        time, missing / non-finite timing -> False (no pin)."""
        trigger_at = getattr(self, "_trigger_at", None)
        try:
            created_ms = float(game.get("gameCreation"))
            duration_s = float(game.get("gameDuration"))
            trigger_at = float(trigger_at)
        except (TypeError, ValueError):
            return False
        if not all(math.isfinite(v) for v in (created_ms, duration_s,
                                              trigger_at)):
            return False
        if created_ms <= 0 or duration_s <= 0:
            return False
        ended_at = created_ms / 1000.0 + duration_s
        return ended_at >= trigger_at - self._HISTORY_PIN_SLACK_S

    def _capture_via_history(self, game_mode: str) -> bool:
        """
        Fallback: get the most recent match from LCU match history and save it.
        The match history JSON has a different (but richer) structure.
        """
        try:
            summoner = self._lcu_get("/lol-summoner/v1/current-summoner")
            if not isinstance(summoner, dict):
                return False
            puuid = summoner.get("puuid") or summoner.get("accountId") or ""
            if not puuid:
                return False

            # Get last 1 match
            # begIndex/endIndex, NOT begin/end - the latter measured HTTP 400
            # against the live LCU on 2026-07-19, and _lcu_get collapses a 400
            # into None, so this fallback silently returned False for its whole
            # life (same silent-no-op family as RM-107, same file).
            hist = self._lcu_get(
                f"/lol-match-history/v1/products/lol/{puuid}/matches"
                f"?begIndex=0&endIndex=1")
            if not isinstance(hist, dict):
                return False

            games = hist.get("games", {})
            if isinstance(games, dict):
                game_list = games.get("games", [])
            elif isinstance(games, list):
                game_list = games
            else:
                return False

            if not game_list:
                return False

            game = game_list[0]
            # Adapt match history format to EOG format
            adapted = self._adapt_match_history(game)
            if adapted:
                # Unlike the EOG block, history may not list the just-ended
                # game yet; then its first entry is the PREVIOUS game, and a
                # fresh pin on it would recreate the Y-01 defect. Pin only a
                # game provably ended at/after this trigger; otherwise skip
                # and the writer chain falls back as documented.
                if self._history_game_is_fresh(game):
                    self._publish_game_end_pin(adapted, summoner,
                                               mode_hint=game_mode)
                    self._attach_moment_marks(
                        adapted, game_length_s=game.get("gameDuration"))
                else:
                    _log.info("postgame: history game %s predates the "
                              "trigger - no live-writer pin",
                              adapted.get("gameId"))
                raw_mode = adapted.get("gameMode") or game.get("gameMode") or game_mode
                block = _with_local_player(adapted, summoner)
                _save_eog(block, raw_mode, _ITEM_MAP, _RUNE_MAP)
                _flag_stored_own_rows(dict(_player_ids(summoner)).get("puuid", ""))
                _save_raw_document(game.get("gameId"), "match", game)
                return True
        except Exception as exc:  # noqa: BLE001
            _log.debug("postgame history fallback failed: %s", exc)
        return False

    def _try_fetch_timeline(self, game_id: str, game_mode: str) -> None:
        """Fetch the post-game timeline from the canonical LCU route.

        RM-107: the previous path
        ``/lol-match-history/v1/products/lol/{puuid}/matches/{game_id}/timeline``
        measured HTTP 404 live, and ``_lcu_get`` collapses a 404 into ``None``
        inside the helper - so the outer bare ``except`` never fired and the
        failure produced no log line at all for the whole life of the feature.
        The canonical route is keyed on gameId alone; no summoner lookup.

        MEASURED 2026-07-19 (RM-106a): this route carries only CHAMPION_KILL /
        BUILDING_KILL, and that holds for PRACTICETOOL as well as KIWI - so the
        reduced event set is a property of the LCU TIMELINE, not of event mode.
        Zero ITEM_* events is therefore the PERMANENT expected outcome, stated
        at INFO so the gap stays visible without warning after every game.
        """
        if not game_id:
            return
        path = _TIMELINE_PATH.format(game_id=game_id)
        status, timeline = self._lcu_get_status(path)
        if status != 200 or not isinstance(timeline, dict):
            _log.warning("postgame timeline fetch failed: HTTP %s for %s",
                         status, path)
            return
        # RM-611: retain the whole document BEFORE the ITEM_* filter below,
        # which discards it whenever it holds no item events (the permanent
        # case per RM-106a) - the kill/building events are still re-derivable.
        _save_raw_document(game_id, "timeline", timeline)

        frames = timeline.get("frames")
        if not isinstance(frames, list):
            frames = []
        events = []
        for frame in frames:
            if isinstance(frame, dict):
                events.extend(_as_list(frame.get("events")))

        item_events = [
            ev for ev in events
            if isinstance(ev, dict)
            and str(ev.get("type") or ev.get("eventType") or "").startswith("ITEM_")
        ]
        if not item_events:
            _log.info(
                "postgame timeline %s: HTTP 200, %d frames, %d events, zero "
                "ITEM_* events (RM-106a: LCU timelines carry CHAMPION_KILL / "
                "BUILDING_KILL only, all modes) - no item rows written",
                game_id, len(frames), len(events))
            return
        _save_item_events(game_id, game_mode, item_events, _ITEM_MAP)

    def _adapt_match_history(self, game: dict) -> Optional[dict]:
        """
        Convert LCU match history entry format to the same structure
        as the EOG stats block so _save_eog can process either.
        """
        if not isinstance(game, dict):
            return None

        game_id   = game.get("gameId")
        game_mode = game.get("gameMode") or "CLASSIC"
        game_len  = game.get("gameDuration") or 0
        map_id    = game.get("mapId") or 0
        version   = game.get("gameVersion") or ""

        # Same root cause as the _save_eog note: these three are loops over
        # payload lists whose members were assumed dict-shaped. Here the
        # AttributeError was CONTAINED (the caller _capture_via_history wraps
        # the call) but it aborted the entire history fallback for one bad
        # member and logged only at DEBUG. Filter per entry instead.
        participants = [p for p in _as_list(game.get("participants")) if isinstance(p, dict)]
        identities   = [i for i in _as_list(game.get("participantIdentities")) if isinstance(i, dict)]
        teams_raw    = [t for t in _as_list(game.get("teams")) if isinstance(t, dict)]

        # Build puuid/name map from identities
        id_map = {}
        for ident in identities:
            pid   = ident.get("participantId") or 0
            pinfo = ident.get("player")
            if not isinstance(pinfo, dict):
                pinfo = {}
            id_map[pid] = {
                "summonerName": pinfo.get("summonerName") or pinfo.get("riotIdGameName") or "",
                "gameName":     pinfo.get("gameName") or "",
                "tagLine":      pinfo.get("tagLine") or "",
                "puuid":        pinfo.get("puuid") or "",
                "summonerId":   pinfo.get("summonerId") or 0,
            }

        # Build team win map
        team_wins = {}
        for t in teams_raw:
            tid = _int(t.get("teamId") or 100, 100)
            team_wins[tid] = t.get("win")

        # Group participants by team
        by_team = {}
        for p in participants:
            tid  = _int(p.get("teamId") or 100, 100)
            pid  = p.get("participantId") or 0
            ident = id_map.get(pid, {})

            raw_stats = p.get("stats")
            stats = raw_stats if isinstance(raw_stats, dict) else {}
            # LCU match history uses camelCase stats
            player_entry = {
                "summonerName": ident.get("summonerName") or "",
                "gameName":     ident.get("gameName") or "",
                "tagLine":      ident.get("tagLine") or "",
                "puuid":        ident.get("puuid") or "",
                "summonerId":   ident.get("summonerId") or 0,
                "championId":   p.get("championId") or 0,
                "championName": p.get("championName") or "",
                "teamId":       tid,
                "spell1Id":     p.get("spell1Id") or 0,
                "spell2Id":     p.get("spell2Id") or 0,
                "stats":        stats,
                "perks": {
                    "perkStyle":    stats.get("perkPrimaryStyle") or 0,
                    "perkSubStyle": stats.get("perkSubStyle") or 0,
                    "perkIds": [
                        stats.get(f"perk{i}") or 0 for i in range(6)
                    ] + [
                        stats.get(f"statPerk{i}") or 0 for i in range(3)
                    ],
                },
            }
            by_team.setdefault(tid, []).append(player_entry)

        teams_out = []
        for tid, players in by_team.items():
            teams_out.append({
                "teamId":  tid,
                "win":     team_wins.get(tid),
                "players": players,
            })

        return {
            "gameId":      game_id,
            "queueId":     game.get("queueId"),
            "gameMode":    game_mode,
            "gameLength":  game_len,
            "mapId":       map_id,
            "gameVersion": version,
            "teams":       teams_out,
        }

    # -- LCU helpers ---------------------------------------------------------

    def _lcu_get(self, path: str):
        port = getattr(self._lcu, "_port", None)
        auth = getattr(self._lcu, "_auth", None)
        if not port or not auth:
            return None
        from core.game_host import GAME_HOST
        url = f"https://{GAME_HOST}:{port}{path}"
        req = urllib.request.Request(url, headers={
            "Authorization": f"Basic {auth}",
            "Accept":        "application/json,*/*",
        })
        try:
            with urllib.request.urlopen(req, context=self._ssl, timeout=5) as r:
                return json.loads(r.read())
        except Exception:  # noqa: BLE001
            return None

    def _lcu_get_status(self, path: str):
        """``(status, parsed_json)``. 200 = OK; any other int = the server
        answered non-200; 0 = transport/auth failure.

        RM-107: unlike ``_lcu_get`` this does NOT collapse a 404 into an
        indistinguishable ``None``. ``_lcu_get`` keeps its None-on-failure
        contract deliberately - seven other call sites depend on it, and
        ``_get_gameflow_phase`` polls it where a non-200 is entirely normal.
        """
        port = getattr(self._lcu, "_port", None)
        auth = getattr(self._lcu, "_auth", None)
        if not port or not auth:
            return (0, None)
        from core.game_host import GAME_HOST
        url = f"https://{GAME_HOST}:{port}{path}"
        req = urllib.request.Request(url, headers={
            "Authorization": f"Basic {auth}",
            "Accept":        "application/json,*/*",
        })
        try:
            with urllib.request.urlopen(req, context=self._ssl, timeout=5) as r:
                return (r.status, json.loads(r.read()))
        except urllib.error.HTTPError as exc:
            return (exc.code, None)
        except Exception as exc:  # noqa: BLE001
            _log.warning("LCU GET %s transport failure: %s", path, exc)
            return (0, None)

    def _get_gameflow_phase(self) -> str:
        """The gameflow phase string, or "" when unreadable. D5: the route
        was "/lol-gameflow/v1/phase", which 404s on the live client."""
        result = self._lcu_get(_GAMEFLOW_PHASE_PATH)
        if isinstance(result, str):
            return result
        return ""

    def _fetch_eog_stats_block(self) -> Optional[dict]:
        """Try the several EOG endpoint variants Riot has used across versions."""
        # N4 (match-2 QA): the second route was spelled
        # "game-client-eog-stats-block", which 404s "Invalid URI format"; the
        # live client serves gameclient-eog-stats-block (it carries TFT too -
        # _capture_from_eog routes a TFT block to the TFT store).
        endpoints = [
            "/lol-end-of-game/v1/eog-stats-block",
            _tft_placement.GAMECLIENT_EOG_PATH,
            "/lol-end-of-game/v1/champion-mastery-updates",
        ]
        for ep in endpoints:
            data = self._lcu_get(ep)
            if not (isinstance(data, dict) and data.get("gameId")):
                continue
            # Only a document something can use: a TFT block (routed to the
            # TFT store) or a LoL block with the teams / players list
            # _save_eog reads. A LoL game-client block (statsBlock shape,
            # reachable since the N4 spelling fix) would save nothing yet
            # count as captured and claim the game's raw EOG slot - skip it.
            if not (_tft_placement.is_tft_doc(data) or _lol_eog_has_players(data)):
                _log.debug("postgame: %s answered without teams/players - skipped", ep)
                continue
            _log.info("postgame: got EOG stats from %s", ep)
            return data
        return None


# -- Module-level singleton -----------------------------------------------------

_collector: Optional[PostgameCollector] = None

def get_collector() -> Optional[PostgameCollector]:
    return _collector

def init_collector(lcu_client: object) -> PostgameCollector:
    """Create and start the singleton collector. Call once at app startup."""
    global _collector
    if _collector is None:
        _collector = PostgameCollector(lcu_client)
        _collector.start()
    return _collector
