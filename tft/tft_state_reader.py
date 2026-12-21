"""
tft/tft_state_reader.py - Riot Live Client API reader for TFT.
Variant detection via queue id / mode strings (map 22 is every TFT game, not
Double Up - S134). Stage/round from OCR (free),
else the round clock (observed round starts from the standalone per-round
file, S134), with the time table as the last fallback.
"""
import json
import math
import ssl
import logging
import urllib.request
import threading
import time
from typing import TYPE_CHECKING, NamedTuple, Optional

from core.game_host import GAME_HOST
from tft.hud.publish import HUD

if TYPE_CHECKING:
    from core.game_snapshot import TftSnapshot

logger = logging.getLogger("rc.tft.reader")
# lobby counts a standalone-client state may carry as None (unknown, S135 4b)
_NULLABLE_COUNTS = ("alive_others", "dead_others", "total_players")
TFT_API = f"https://{GAME_HOST}:2999/liveclientdata/allgamedata"
_TIME_TO_ROUND = [
    # Set 17 Space Gods Double Up - calibrated from 3 confirmed live data points:
    # t=32s->1-2, t=348s->2-5, t~1002s->4-6, t=1879s->7-4
    # Fit: ~51 seconds per round on average
    (0,   1, 1), (32,  1, 2), (82,  1, 3),
    (144, 2, 1), (195, 2, 2), (246, 2, 3), (297, 2, 4), (348, 2, 5), (399, 2, 6),
    (450, 3, 1), (501, 3, 2), (552, 3, 3), (603, 3, 4), (654, 3, 5), (705, 3, 6),
    (756, 4, 1), (807, 4, 2), (858, 4, 3), (909, 4, 4), (960, 4, 5), (1011, 4, 6), (1062, 4, 7),
    (1113, 5, 1), (1164, 5, 2), (1215, 5, 3), (1266, 5, 4), (1317, 5, 5), (1368, 5, 6),
    (1419, 6, 1), (1470, 6, 2), (1521, 6, 3), (1572, 6, 4), (1623, 6, 5), (1674, 6, 6),
    (1725, 7, 1), (1776, 7, 2), (1827, 7, 3), (1878, 7, 4),
]
# Set 18, the FALLBACK gameTime -> round table (re-fit S134 on two live Set 18
# normal games: ops/runtime/tft_qa/20261025-070350, QA_REPORT.md section 2,
# and 20261025-081234, section 3). Each game's round start = midpoint of the
# previous round's last frame and this round's first frame on the HUD stage
# label (frames 20-45 s apart); clock zero from the LCU EOG gameLength. The
# games ran at different paces (2-3..6-1: about 65 and 60.5 s per round; 6-1
# began at 2029 and 1849 s), so no fixed table tracks both: a row here is the
# MEAN of the two games' starts, which keeps the table within 2 rounds of
# every frame of either game (the game-1-only table was 3 rounds behind
# game 2 by 6-1). It is used only when no round start was OBSERVED (see
# RoundClock below). Stage 1 has 4 rounds and stages 2+ have 7
# (CommunityDragon StageRoundData agrees). Guards:
# tests/test_tft_round_clock_s134.py, tests/test_tft_set18_schedule_lt01.py.
_TIME_TO_ROUND_SET18 = [
    # 1-1 / 1-2 / 1-3: game-data phase durations (game 2 saw 1-3 by 74 s);
    # 1-4, 2-1, 2-2: game 2 only (game 1's recorder joined at 2-2).
    (0,    1, 1), (25,   1, 2), (65,   1, 3), (104,  1, 4),
    (151,  2, 1), (216,  2, 2),
    # MEASURED in both games: the mean start.
    (308,  2, 3), (371,  2, 4), (406,  2, 5), (474,  2, 6), (550,  2, 7),
    (584,  3, 1), (672,  3, 2), (758,  3, 3), (822,  3, 4), (865,  3, 5), (928,  3, 6), (1002, 3, 7),
    (1048, 4, 1), (1124, 4, 2), (1213, 4, 3), (1282, 4, 4), (1322, 4, 5), (1388, 4, 6), (1465, 4, 7),
    (1510, 5, 1), (1574, 5, 2), (1648, 5, 3), (1722, 5, 4), (1755, 5, 5), (1833, 5, 6), (1898, 5, 7),
    (1939, 6, 1),
    # EXTRAPOLATED (both games ended in 6-1): 6-1 lasts like the measured x-1
    # rounds (about 76 s), then 63 s per round, the two games' mean pace.
    (2015, 6, 2), (2078, 6, 3), (2141, 6, 4), (2204, 6, 5), (2267, 6, 6), (2330, 6, 7),
    (2393, 7, 1), (2456, 7, 2), (2519, 7, 3), (2582, 7, 4), (2645, 7, 5), (2708, 7, 6), (2771, 7, 7),
]


def _time_table(set_number=None):
    """The gameTime -> round table for a set: Set 18's measured table, else the
    legacy Set 17 calibration (the only table for any other set)."""
    return _TIME_TO_ROUND_SET18 if set_number == 18 else _TIME_TO_ROUND


def time_table(set_number=None):
    """The set-aware gameTime -> round table for other modules (S134): the
    resolved set's (tft/tft_set.py resolve_set) when set_number is None.
    _TIME_TO_ROUND keeps its name and meaning (the Set 17 calibration); the
    RM-615 stage-gate pace (tft_live_analysis _reader_pace) reads this."""
    if set_number is None:
        try:
            from tft import tft_set
            set_number = tft_set.resolve_set()
        except Exception:  # noqa: BLE001
            set_number = None
    return _time_table(set_number)


# TFT queues that are Double Up (lol-game-queues, measured 2026-10-25:
# 1160 "Double Up", assetMutator TFT_PAIRS). Not map 22: that is every TFT game.
DOUBLE_UP_QUEUES = frozenset({1160})


def _estimate_round(t, set_number=None):
    s, r = 1, 1
    for ms, st, rn in _time_table(set_number):
        if t >= ms: s, r = st, rn
        else: break
    return s, r


# -- round clock: an OBSERVED round start first, the time table last (S134) ---
# The standalone client rewrites its per-round stats file (tft/tft_standalone.py
# read_eog; statsBlock.gameLengthSeconds) at each planning phase, so every new
# gameLengthSeconds is the game-clock start of a round. Measured 2026-10-25 by
# watching the file passively through a third live Set 18 game: starts 582,
# 647, 741, 821, 932, 1010, 1073, 1138, 1239, 1311, 1420 s - one rewrite per
# round with a planning phase and NONE for a carousel (821 -> 932 and
# 1311 -> 1420 each span an x-3 plus the x-4 carousel). The first start
# seen in a game is placed by the time table (nearest table start); each later
# one is the next round that has a planning phase. So the round follows the
# game's own pace, which differed by ~5 s per round between the QA games.
# The file also carries every player's health: when NO player's health moved
# between two starts, the round that began at the first was PvE (a PvP round
# always has a loser), which pins it to the nearest PvE round of the schedule
# - an observed stage anchor that also corrects a late first placement (in the
# watched game 582 -> 647 kept all 8 healths: 2-7, while the table said 3-1).
# A gap longer than _MISSED_GAP_S means rewrites were missed (RC was down): the
# table's progression over that gap counts the rounds, never less than one.
# S136 T15: the game clock counts the LOADING screen (process start; the
# file's gameLengthSeconds agrees to 3 s) and loads vary (HUD 1-1 first seen
# at 46 s and 106 s in the two s136 games), so the table, whose zero is round
# 1-1, ran ahead by the load. Two observed anchors replace it in stage 1: the
# game's first write still carries the start-of-game placeholders and is
# placed on 1-1 (never the nearest row), and before any write a standalone
# game reads 1-1 until _MISSED_GAP_S of clock (then the table, as before).
# Measured in both games: writes land at COMBAT start, so between a round's
# HUD label change and its write the clock is one round behind, never ahead.
_MISSED_GAP_S = 180.0


def _row_index(table, t) -> int:
    """Index of the table row in force at game time t (0 before any row)."""
    i = 0
    for k, (ms, _, _) in enumerate(table):
        if t >= ms: i = k
        else: break
    return i


def _no_planning_rounds(schedule) -> frozenset:
    """Rounds of a schedule that have no planning phase (a carousel), so the
    per-round file is not rewritten at their start."""
    return frozenset(rk for rk, ev in schedule.events.items() if ev == "carousel")


class RoundClock:
    """The current (stage, round) from observed round starts; the time table
    only before the first one (or for a game with no per-round file)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self, game=None, table=None) -> None:
        self._game, self._table, self._t, self._i = game, table, None, None
        self._hp = None

    def _skip(self, i: int, skip) -> int:
        while i < len(self._table) - 1 and tuple(self._table[i][1:]) in skip:
            i += 1
        return i

    def has_start(self, game) -> bool:
        """True once a round start of ``game`` has been observed."""
        return self._i is not None and self._game == game

    def note_start(self, game, t: float, table, skip=frozenset(), hp=None,
                   pve=frozenset(), opening=False) -> None:
        """Record an observed round start ``t`` (game-clock s) of ``game``.

        ``skip``: rounds with no planning phase (no rewrite). ``hp``: every
        player's health at this start, in file order. ``pve``: the
        schedule's PvE rounds. ``opening``: the write still carries the
        start-of-game placeholders (tft_standalone ``_round_state``).
        """
        t = _finite(t)  # S144-T-2926: one NaN start poisoned every later call
        if not table or t is None:
            return
        hp = tuple(hp) if hp else None
        if hp and not any(isinstance(h, (int, float)) and not isinstance(h, bool)
                          and h > 0 for h in hp):
            hp = None  # all missing / zero: not a health reading at all
        first = next((k for k, row in enumerate(table) if tuple(row[1:]) == (1, 1)), 0)
        if opening and (game != self._game or table is not self._table
                        or self._i is None or self._i == first):
            # S136 T15: a write with no round resolved yet IS round 1-1 (both
            # s136 games). Never the nearest table row: the game clock counts
            # the loading screen, so the 98 s first write of s136 game 2 sat
            # on the 1-4 row and the clock ran 2-3 rounds ahead. Only while
            # the clock is unplaced or still at 1-1 - a placeholder file
            # later on is junk, never a rewind.
            self.reset(game, table)
            self._i, self._t = first, t
            return
        if (game != self._game or table is not self._table
                or self._t is None or t < self._t - 1.0):
            self.reset(game, table)
            rows = [k for k, row in enumerate(table) if tuple(row[1:]) not in skip]
            self._i = min(rows or [0], key=lambda k: abs(table[k][0] - t))
            self._t, self._hp = t, hp
            return
        if t - self._t < 1.0:
            return  # the same rewrite read again
        if hp and self._hp and hp == self._hp and t - self._t <= _MISSED_GAP_S:
            rows = [k for k, row in enumerate(table) if tuple(row[1:]) in pve]
            if rows:  # nobody lost health: the round just played was PvE
                self._i = min(rows, key=lambda k: abs(k - self._i))
        step = 1
        if t - self._t > _MISSED_GAP_S:
            step = max(1, _row_index(table, t) - _row_index(table, self._t))
        self._i = self._skip(min(self._i + step, len(table) - 1), skip)
        self._t, self._hp = t, hp

    def round_at(self, t: float, table, skip=frozenset()) -> tuple:
        """(stage, round) at game time ``t``. A round with no planning phase
        (``skip``, a carousel) gets no rewrite of its own, so once the round
        that began at the last observed start has run its table length, the
        clock moves into the carousel that follows it."""
        if self._i is None or table is not self._table or t < self._t - 1.0:
            _, s, r = table[_row_index(table, t)] if table else (0, 1, 1)
            return s, r
        i = self._i
        if t - self._t > _MISSED_GAP_S:
            # no start seen for too long (the file went stale): carry the
            # last observed round forward by the table's progression
            i = min(len(table) - 1,
                    i + max(0, _row_index(table, t) - _row_index(table, self._t)))
        elif (i + 1 < len(table) and tuple(table[i + 1][1:]) in skip
                and t - self._t >= table[i + 1][0] - table[i][0]):
            i += 1
        _, s, r = table[i]
        return s, r

_last_logged_sr = None  # for calibration logging
def _log_round_calibration(t, stage, rnd):
    global _last_logged_sr
    sr = f"{stage}-{rnd}"
    if sr != _last_logged_sr:
        logger.debug("Round calibration: t=%.1fs -> %s", t, sr)
        _last_logged_sr = sr

class TftStateReader:
    _variant_logged = False  # reset each game in __init__
    def __init__(self) -> None:
        self._ssl=ssl.create_default_context();self._ssl.check_hostname=False;self._ssl.verify_mode=ssl.CERT_NONE
        self._my_name="";self._last_level=1;self._last_gold=0
        self._confirmed_stage=1;self._confirmed_round=1  # forward-only OCR guard
        self._round_clock = RoundClock()  # S134: observed round starts
        # OCR subsystem - runs in background, provides free stage/round/level/gold/hp
        self._ocr = None
        self._ocr_cache: dict = {}
        self._ocr_lock = threading.Lock()
        self._ocr_thread = None
        self._ocr_running = False
        self._hud_token = HUD.open_session()  # before the thread that publishes
        try:
            from tft.tft_ocr_reader import TftOcrReader
            self._ocr = TftOcrReader()
            if self._ocr.available:
                self._ocr_running = True
                self._ocr_thread = threading.Thread(
                    target=self._ocr_loop, daemon=True, name="TftOcr")
                self._ocr_thread.start()
                logger.info("OCR subsystem started (free round/HP/level/gold reads)")
            else:
                logger.warning("OCR subsystem unavailable - using time table for round")
        except Exception as e:  # noqa: BLE001
            logger.warning("OCR init failed: %s - falling back to time table", e)

    def _ocr_loop(self):
        """Background OCR thread - reads every 2s, caches results."""
        while self._ocr_running:
            try:
                data = self._ocr.read()
                if data:
                    with self._ocr_lock:
                        self._ocr_cache.update(data)
                    self._publish_ocr(data)
            except Exception as e:  # noqa: BLE001
                logger.debug("OCR loop error: %s", e)
            time.sleep(2.0)

    def _ocr_data(self) -> dict:
        """Thread-safe snapshot of latest OCR data."""
        with self._ocr_lock:
            return dict(self._ocr_cache)

    def shutdown(self) -> None:
        self._ocr_running = False
        HUD.close_session(getattr(self, "_hud_token", None))

    def _publish_ocr(self, data: dict) -> None:
        """Put one screen read on /api/state from the OCR thread (TFT-HUD-01)."""
        # Not through the 1.5 s worker poll or the coach file. The stage passes
        # the same gate the poll applies. hp is left out: its box covers the top
        # scoreboard row only (TFT-HUD-05).
        values = {k: data[k] for k in ("level", "gold") if k in data}
        label = _stage_label(data.get("stage_round"))
        if label and self._ocr_stage_reject(*label, *getattr(self, "_poll_clock", (None, None))) is None:
            values["stage"] = data["stage_round"]
        conf = dict(getattr(self._ocr, "conf", None) or {})
        if "stage_round" in conf:
            conf["stage"] = conf["stage_round"]
        HUD.publish(getattr(self, "_hud_token", None), "ocr", values,
                    captured_at=getattr(self._ocr, "captured_at", None), conf=conf)

    def _publish_round_file(self, raw: dict) -> None:
        """Put the local HP of the per-round file on /api/state."""
        # The file is rewritten about once a round; past _MISSED_GAP_S writes
        # were missed and its HP is no longer the current one.
        st = _standalone_state(raw) or {}
        local, age = st.get("local"), st.get("eog_age_s")
        if (st.get("eog") and isinstance(local, dict) and isinstance(age, (int, float))
                and age <= _MISSED_GAP_S):
            HUD.publish(getattr(self, "_hud_token", None), "eog", {"hp": local.get("health")},
                        captured_at=time.time() - age, holds_now=True,
                        game_s=st.get("as_of_game_s"))

    def _ocr_stage_reject(self, stage: int, rnd: int, clock_stage: "int | None",
                          gt: "float | None") -> "str | None":
        """Return why a screen-read stage cannot be this game's, else None."""
        # More than 2 stages off the round clock, or more than one stage back
        # from the last confirmed one. clock_stage / gt are None before the
        # first poll, when there is nothing to check against.
        if clock_stage is None or gt is None:
            return None
        prev = getattr(self, "_confirmed_stage", 1) * 10 + getattr(self, "_confirmed_round", 1)
        going_backward = stage * 10 + rnd < prev - 10 and gt > 60
        if going_backward:
            return "backward"
        delta = abs(stage - clock_stage)
        return None if gt < 30 or delta <= 2 else f"delta={delta}>2"

    # ------------------------------------------------------------------
    # arch: phase 1 step 3 - snapshot factory helper (only path that may produce TftSnapshot)
    # ------------------------------------------------------------------

    @staticmethod
    def to_tft_snapshot(state_dict: dict) -> "Optional[TftSnapshot]":
        """
        Convert a _parse() dict to a TftSnapshot.
        Called by app/_game_lifecycle.py after the TFT state reader returns a valid state.
        Returns None if state_dict is None.
        """
        if state_dict is None:
            return None
        try:
            from core.game_snapshot import TftSnapshot
            # S135 (verifier 4b): the lobby counts are None while unknowable;
            # the frozen factory int()s them, so drop a None and let its own
            # defaults stand rather than lose the whole envelope update.
            if isinstance(state_dict, dict) and any(
                    state_dict.get(k, 0) is None for k in _NULLABLE_COUNTS):
                state_dict = {k: v for k, v in state_dict.items()
                              if not (k in _NULLABLE_COUNTS and v is None)}
            return TftSnapshot.from_state_dict(state_dict)
        except Exception:  # noqa: BLE001
            return None
    def read(self) -> Optional[dict]:
        try: raw=self._fetch()
        except Exception as e: logger.debug("TFT API: %s",e); return None  # noqa: BLE001
        if not raw or not isinstance(raw,dict): return None
        raw = _clean_envelope(raw)  # S144-T-2924: a drifted field never raises
        gd=raw.get("gameData",{})
        if "TFT" not in gd.get("gameMode",""): return None
        # RM-840: a set id in the live game data (if :2999 carries one -
        # UNMEASURED, live-game-gated) overrides the newest-set default in
        # tft/tft_set.py. Fail-soft: never blocks the read.
        try:
            from tft import tft_set
            tft_set.note_live_set_from_game_data(gd)
        except Exception: pass  # noqa: BLE001
        self._publish_round_file(raw)
        return self._parse(raw,gd=gd)
    @staticmethod
    def detect_variant(gd: dict) -> str:
        terrain=(gd.get("mapTerrain") or "").lower();mode=(gd.get("gameMode") or "").lower()
        map_name=(gd.get("mapName") or "").lower();map_num=gd.get("mapNumber",0)
        if not TftStateReader._variant_logged:
            logger.info("TFT variant: terrain=%s mode=%s map=%s num=%s",terrain,mode,map_name,map_num)
            TftStateReader._variant_logged=True
        # S134: map 22 is the STANDARD TFT map (both QA games: queue 1090
        # NORMAL_TFT on map 22), so it says nothing about Double Up; the old
        # "mapNumber 22 = Double Up" rule put every normal game in Double Up
        # mode. Double Up is its own queue (DOUBLE_UP_QUEUES).
        qid = gd.get("queueId")
        if isinstance(qid, str) and qid.strip().isdigit(): qid = int(qid.strip())
        if isinstance(qid, int) and not isinstance(qid, bool) and qid in DOUBLE_UP_QUEUES: return "double_up"
        if "turbo" in terrain or "turbo" in mode: return "hyper_roll"
        if "double" in terrain or "duo" in terrain or "pairs" in mode or "double" in map_name or "doubleup" in mode: return "double_up"
        if "hyperroll" in terrain or "hyperroll" in mode: return "hyper_roll"
        return "standard"
    def _fetch(self):
        try:
            req=urllib.request.Request(TFT_API)
            with urllib.request.urlopen(req,context=self._ssl,timeout=3) as r: return json.loads(r.read().decode("utf-8"))
        except Exception:
            # S134 P0: the standalone Unreal TFT client has no :2999 listener;
            # fall back to the synthesized standalone source (process + LCU
            # phase + per-round stats file). None there re-raises the :2999
            # error so read() keeps its "no game" contract.
            raw = _standalone_raw()
            if raw is not None:
                return raw
            raise
    def _parse(self,raw,gd=None):
        ap=raw.get("activePlayer",{});gd=raw.get("gameData",{});all_p=raw.get("allPlayers",[])
        gt=float(gd.get("gameTime",0));lv=int(ap.get("level",self._last_level));gold=0
        gold_known=False  # S136 T9: the 0 above is a default until OCR reads gold
        # S136 T9: likewise the level is a placeholder (default 1) unless the
        # Live Client served one or OCR reads it (the standalone source has none)
        level_known="level" in ap
        mn=ap.get("summonerName") or ap.get("riotIdGameName") or self._my_name or ""
        if mn: self._my_name=mn
        try:  # LT-01: the round table and schedule follow the resolved set
            from tft import tft_set
            set_n = tft_set.resolve_set()
        except Exception: set_n = None  # noqa: BLE001
        # S134: an observed round start (standalone per-round file) places the
        # round; the set's time table is the fallback. OCR still overrides.
        sched = round_schedule(set_n); tbl = _time_table(set_n)
        clock = getattr(self, "_round_clock", None)
        if clock is None: clock = self._round_clock = RoundClock()
        obs = _observed_round_start(raw); skip = _no_planning_rounds(sched)
        sa = _standalone_state(raw)
        # The per-round cadence was measured on Set 18 only; the Set 17 table
        # lacks rows (1-4, x-7) and names no plain carousel, so counting
        # starts against it would drift: other sets keep the table.
        if obs is not None and tbl is _TIME_TO_ROUND_SET18:
            self._note_round_start(raw, obs, sched,
                                   opening=bool(sa) and sa.get("opening") is True)
        self._last_level=lv
        if (sa is not None and tbl is _TIME_TO_ROUND_SET18 and gt <= _MISSED_GAP_S
                and not clock.has_start(str(sa.get("game_id") or ""))):
            # S136 T15: the standalone game clock starts with the TFT process,
            # at the LOADING screen (s136 game 2: HUD 1-1 first at 106 s), and
            # the table's zero is round 1-1, so before this game's first
            # per-round write (written during 1-1) the table ran ahead by the
            # load time. No write within _MISSED_GAP_S = writes missed: the
            # table answers as before.
            stage, rnd = 1, 1
        else:
            stage, rnd = clock.round_at(gt, tbl, skip)
        _log_round_calibration(gt, stage, rnd)
        est_stage = stage
        self._poll_clock = (est_stage, gt)  # what _publish_ocr gates a stage on
        me={};others=[]
        for p in (all_p if isinstance(all_p,list) else []):
            if not isinstance(p,dict): continue
            pn=p.get("summonerName") or p.get("riotIdGameName") or ""
            if pn in (mn, self._my_name): me=p
            else: others.append(p)
        items=[]
        for it in (me.get("items",[]) or []):
            if isinstance(it,dict):
                n=it.get("displayName") or it.get("name") or ""
                if n: items.append(n)
            elif isinstance(it,str) and it: items.append(it)
        sc=me.get("scores",{}) or {};k=sc.get("kills",0);d=sc.get("deaths",0)
        alive=sum(1 for p in others if not p.get("isDead",False))
        dead=sum(1 for p in others if p.get("isDead",False))
        sr=f"{stage}-{rnd}"  # round labels: round_schedule() below (RM-855)
        variant=TftStateReader.detect_variant(gd or {})
        # -- OCR override: cross-validated against time-table ----------------
        ocr = self._ocr_data()
        label = _stage_label(ocr.get("stage_round"))
        if label:
            os, ornd = label
            reason = self._ocr_stage_reject(os, ornd, est_stage, gt)
            if reason is None:
                # Accept OCR reading
                stage, rnd, sr = os, ornd, ocr["stage_round"]
                # Update confirmed tracker
                if (os, ornd) >= (self._confirmed_stage, self._confirmed_round):
                    self._confirmed_stage = os
                    self._confirmed_round = ornd
                logger.debug("OCR round=%s (table=%s-*)", sr, est_stage)
            else:
                logger.debug("OCR round=%s rejected: %s (confirmed=%d-%d)",
                             ocr["stage_round"], reason,
                             self._confirmed_stage, self._confirmed_round)
        if ocr.get("level") and 1 <= ocr["level"] <= 10:
            lv = ocr["level"]
            level_known = True
        if ocr.get("gold") is not None and 0 <= ocr["gold"] <= 999:
            gold = ocr["gold"]
            gold_known = True
        # OCR HP stored in cache but merged at coach layer (vision HP preferred over OCR)
        # Store raw OCR hp in state for fallback
        ocr_hp = ocr.get("hp")
        # -----------------------------------------------------------------
        rf = sched.fields(stage, rnd)  # RM-855: the resolved set's schedule
        out = {"game_mode":gd.get("gameMode","TFT"),"game_time_s":gt,"level":lv,"gold":gold,
            "gold_known":gold_known,"level_known":level_known,
            "health":0 if me.get("isDead") else (
                int(float(me.get("health") or me.get("tftHP") or 0))
                if (me.get("health") or me.get("tftHP")) and 0 < float(me.get("health") or me.get("tftHP") or 0) <= 100
                else ocr_hp  # fallback to OCR hp if API has none
            ),"is_dead":me.get("isDead",False),
            "interest":0,"streak":0, "streak_known": False,"kills":k,"deaths":d,
            "stage":stage,"round":rnd,"stage_round":sr,
            "round_event":rf["round_event"],"is_pve":rf["is_pve"],"is_carousel":rf["is_carousel"],
            "is_god_round":rf["is_god_round"],"tempo_note":rf["tempo_note"],
            "round_schedule":rf["round_schedule"],"items":items,"items_str":", ".join(items) or "none",
            "alive_others":alive,"dead_others":dead,"total_players":1+len(others),
            "board":[],"bench":[],"shop":[],"traits":{},"augments":[],
            "board_size":0,"bench_count":0,"board_str":"unavailable","bench_str":"unavailable",
            "shop_str":"unavailable","traits_str":"unavailable","augments_str":"unavailable",
            "xp_current":0,"xp_needed":0,"xp_remaining":0,"variant":variant,
            "data_source":"live_client"}
        _apply_standalone(out, raw)  # S134 P0: standalone-client board/standing
        return self._apply_streak(out, sa)

    def _note_round_start(self, raw: dict, obs: tuple, sched: "RoundSchedule",
                          *, opening: bool) -> None:
        """Hand one observed per-round write to the round clock and the streak."""
        game, t, hp = obs
        streak = getattr(self, "_round_streak", None)
        if streak is None:
            streak = self._round_streak = RoundStreak()
        start = game, t, tuple(h if isinstance(h, (int, float)) else None for h in hp)
        if streak.is_extra_write(start):
            return
        table, skip = _TIME_TO_ROUND_SET18, _no_planning_rounds(sched)
        # the round that began at the last start, as the clock places it
        last = (None if streak.start is None
                else self._round_clock.round_at(streak.start, table))
        self._round_clock.note_start(game, t, table, skip, hp=hp, pve=sched.pve,
                                     opening=opening)
        if opening or not sched.pve:  # no round played yet / no schedule to read
            streak.reset()
        # a carousel has no start of its own, so ``last`` is never one
        streak.note_start(start, _local_health(raw), pvp=last not in sched.pve)

    def _apply_streak(self, out: dict, sa: "dict | None") -> dict:
        """Return ``out`` with the run and the rounds won / lost, when known."""
        streak = getattr(self, "_round_streak", None)
        if (streak is not None and sa is not None
                and streak.known_at(str(sa.get("game_id") or ""), out["game_time_s"])):
            out.update(streak=streak.run, streak_known=True,
                       kills=streak.won, deaths=streak.lost)
        return out


def _stage_label(label: object) -> "tuple[int, int] | None":
    """Return (stage, round) of a read "3-2", or None when it is not one."""
    try:
        stage, rnd = (int(part) for part in label.split("-")[:2])
    except (AttributeError, TypeError, ValueError):
        return None
    # Sanity bounds, not a set schedule: stage 1-7, round <= 4 in stage 1, <= 7 after
    ok = 1 <= stage <= 7 and 1 <= rnd <= (4 if stage == 1 else 7)
    return (stage, rnd) if ok else None


# -- standalone Unreal TFT client (S134 P0) -------------------------------------
def _standalone_raw():
    """The synthesized standalone-client allgamedata dict, or None. Fail-soft."""
    try:
        from tft import tft_standalone
        return tft_standalone.synth_allgamedata()
    except Exception as e:  # noqa: BLE001
        logger.debug("standalone TFT source: %s", e)
        return None


def _standalone_state(raw):
    """The ``rc_standalone`` dict of a raw dict the standalone module
    synthesized, else None (a :2999 read). Fail-soft."""
    if not isinstance(raw, dict):
        return None
    try:
        from tft import tft_standalone
        if raw.get("rc_source") != tft_standalone.SOURCE_TAG:
            return None
    except Exception:  # noqa: BLE001
        return None
    st = raw.get("rc_standalone")
    return st if isinstance(st, dict) else None


def _observed_round_start(raw):
    """(game id, round start s, every player's health) from the standalone
    per-round file carried in a synthesized raw dict, or None (a :2999 read,
    no fresh file). Fail-soft."""
    st = _standalone_state(raw)
    if st is None or not st.get("eog"):
        return None
    t = st.get("game_length_s")
    if isinstance(t, bool) or not isinstance(t, (int, float)) or t < 0:
        return None
    if not math.isfinite(t):
        return None  # S144-T-2926: NaN / Infinity is no round start
    players = raw.get("allPlayers") if isinstance(raw.get("allPlayers"), list) else []
    hp = tuple(p.get("health") for p in players if isinstance(p, dict))
    return str(st.get("game_id") or ""), float(t), hp


def _apply_standalone(out: dict, raw) -> None:
    """Overlay the per-round board / standing from the standalone source.

    Only for a raw dict the standalone module produced; a :2999 read is left
    byte-identical except for its ``data_source`` provenance tag. HP already
    arrives through allPlayers (the local player's ``health``).
    """
    if not isinstance(raw, dict):
        return
    try:
        from tft import tft_standalone
        if raw.get("rc_source") != tft_standalone.SOURCE_TAG:
            return
        out["data_source"] = tft_standalone.SOURCE_TAG
        st = raw.get("rc_standalone") if isinstance(raw.get("rc_standalone"), dict) else {}
        # S136 T9: True only when the per-round file is POSITIVELY this game's
        # (tft_standalone.eog_matches_game); the coach prompt gates on it.
        out["eog_match"] = st.get("eog_match") is True
        # S144-R-100: which clock game_time_s came from, and in which game, so
        # a change of source inside one game is not read as a restarted game.
        out["clock_basis"] = st.get("clock_basis")
        out["game_id"] = str(st.get("game_id") or "")
        local = st.get("local") if isinstance(st.get("local"), dict) else {}
        board = [u for u in (local.get("board") or []) if isinstance(u, dict)]
        if board:
            out["board"] = board
            out["board_size"] = len(board)
            out["board_str"] = ", ".join(
                f"{u.get('name')}*{u.get('star', 1)}" for u in board)
        if local.get("standing"):
            out["standing"] = local.get("standing")
        # S135 N13 + verifier 4b: the lobby counts come from the ONE alive
        # rule (tft/local_player.lobby_counts, computed by tft_standalone):
        # the local player is counted once even when its entry is unknown,
        # and alive / dead are None (unknown - the prompt says so) while the
        # start-of-game placeholders stand, never "1 alive (8 eliminated)".
        if st.get("eog") and st.get("players_total"):
            out["total_players"] = st["players_total"]
            out["players_alive"] = st.get("players_alive")  # lobby-wide
            out["alive_others"] = st.get("alive_others")
            out["dead_others"] = st.get("dead_others")
        else:
            # verifier round 2: no per-round file yet (or another game's) -
            # the source sent no player rows, so _parse's own count ("1
            # alive, 0 eliminated") counts nobody. Unknown, not a number.
            out["total_players"] = out["players_alive"] = None
            out["alive_others"] = out["dead_others"] = None
    except Exception as e:  # noqa: BLE001
        logger.debug("standalone TFT overlay: %s", e)


# -- the local player's win / loss run (S144-R-90) -------------------------------
# The standalone source carries no round record (its ``scores`` are zeros), and a
# :2999 kills - deaths is a running difference, not a streak. The health at each
# observed round start does tell: a drop since the last start is a lost round, no
# drop a won one. The outcome of a round is read at the NEXT start, so the run is
# one round behind the screen.
#
# The per-round file is also rewritten when a player is eliminated. Over two
# recorded s136 games that extra write landed 25-40 s after the round start, with
# a player newly dead and the local fight not always settled (36, 33, 26 HP: one
# loss), and the next start came 47-72 s after the round start. It is no start.
_ROUND_MIN_S = 45.0


def _dead_rows(lobby: tuple) -> frozenset:
    """Return the positions whose health is known and gone."""
    return frozenset(i for i, h in enumerate(lobby) if h is not None and h <= 0)


class RoundStreak:
    """The local player's win / loss run in one game; ``run`` 0 = unknown."""

    def __init__(self) -> None:
        """Start with nothing known."""
        self.reset()

    def reset(self, game: "str | None" = None) -> None:
        """Forget the run and the last start; ``game`` is the one now played."""
        self._game, self.start = game, None
        self._local, self._lobby = None, ()
        self.run = self.won = self.lost = 0

    def is_extra_write(self, start: tuple) -> bool:
        """Tell an elimination write from a round start (game, t, healths)."""
        game, t, lobby = start
        return (self.start is not None and game == self._game
                and 1.0 <= t - self.start < _ROUND_MIN_S
                and not _dead_rows(lobby) <= _dead_rows(self._lobby))

    def note_start(self, start: tuple, local: "float | None", *, pvp: bool) -> None:
        """Score the round that ended here; ``pvp`` is what the schedule calls it."""
        game, t, lobby = start
        gap = None if self.start is None or game != self._game else t - self.start
        if gap is not None and abs(gap) < 1.0:
            return  # the same write read again
        if gap is None or not 0 < gap <= _MISSED_GAP_S:
            self.reset(game)
        elif pvp and not self._nobody_lost(lobby) and not (
                self._local is not None and self._local <= 0):  # already out
            if local is None or self._local is None or gap < _ROUND_MIN_S:
                self.reset(game)  # an outcome that cannot be read breaks the run
            else:
                self._score(won=local >= self._local)
        self.start, self._local, self._lobby = t, local, lobby

    def _nobody_lost(self, lobby: tuple) -> bool:
        """Return True when no health fell: a PvP round always has a loser."""
        return (len(lobby) == len(self._lobby)
                and None not in lobby and None not in self._lobby
                and all(now >= was
                        for now, was in zip(lobby, self._lobby, strict=True)))

    def _score(self, *, won: bool) -> None:
        """Extend the run, or start a new one of length 1."""
        if won:
            self.won, self.run = self.won + 1, max(self.run, 0) + 1
        else:
            self.lost, self.run = self.lost + 1, min(self.run, 0) - 1

    def known_at(self, game: str, t: float) -> bool:
        """Return True while the run is this game's and no start was missed."""
        return (self.run != 0 and game == self._game
                and t - self.start <= _MISSED_GAP_S)


def _local_health(raw: dict) -> "float | None":
    """Return the local row's health in a synthesized raw dict, None if unread."""
    name = (raw.get("activePlayer") or {}).get("summonerName")
    for p in raw.get("allPlayers") or []:
        if name and isinstance(p, dict) and p.get("summonerName") == name:
            hp = p.get("health")
            return hp if isinstance(hp, (int, float)) else None
    return None


# -- round schedule per resolved set (RM-855) ----------------------------------
# Before RM-855 _parse read the Set 17 Realm of the Gods tables in
# tft/tft_pbe_data.py for every game, so once RM-840 made Set 18 the default a
# Set 18 game carried Set 17 god rounds, PvE rounds and tempo notes (a tempo
# note reaches the coach prompt as "Milestone: ...").
#
# Three schedules, chosen through tft/tft_set.py resolve_set:
#   set17_realm_of_gods  the tft_pbe_data tables, only when the resolved set
#                        is the set those tables declare (CONSTANTS_SET) AND
#                        its own meta records Realm of the Gods
#                        (tft/tft_prompt.py set_has_gods, the gate the coaches
#                        use for the god-round prompt and parse).
#   set18_measured       Set 18 (LT-01, session 134), read off the HUD round
#                        strip of a live Set 18 game (QA_REPORT.md section 2,
#                        ops/runtime/tft_qa/20261025-070350): carousel x-4,
#                        PvE x-7 (stages 2-6 seen in the strip), augment 2-1 /
#                        3-2 / 4-2 and none in stages 5-6. CommunityDragon
#                        StageRoundData agrees and adds what the game did not
#                        show: stage 1 = carousel + 3 minion PvE rounds, stage
#                        7 = stage 6's shape. No god round, no tempo note.
#   neutral_unverified   every other set: an unknown or un-ingested set, a set
#                        whose files cannot be read. No event, PvE, god or
#                        tempo label; round_event is the schema default "pvp"
#                        (core/game_snapshot.py TftSnapshot), which means "no
#                        event known", not a claim that the round is PvP.
# Another set's schedule or timings are never borrowed for a set.
SCHEDULE_GODS = "set17_realm_of_gods"
SCHEDULE_SET18 = "set18_measured"
SCHEDULE_NEUTRAL = "neutral_unverified"

# round_event "pve" (not a monster name) because the HUD shows only "PvE"; the
# game data names them (2-7 krugs, 3-7 wolves, 4-7 raptors, 5-7 drake, 6-7 /
# 7-7 herald; 1-2..1-4 minions).
_SET18_EVENTS = {
    (1, 1): "carousel", (1, 2): "pve", (1, 3): "pve", (1, 4): "pve",
    (2, 1): "augment", (3, 2): "augment", (4, 2): "augment",
    **{(s, 4): "carousel" for s in range(2, 8)},
    **{(s, 7): "pve" for s in range(2, 8)},
}
_SET18_PVE = frozenset(rk for rk, ev in _SET18_EVENTS.items() if ev == "pve")


class RoundSchedule(NamedTuple):
    set_number: Optional[int]
    label: str
    events: dict        # (stage, round) -> event name
    pve: frozenset      # {(stage, round)}
    gods: frozenset     # {(stage, round)}
    tempo: dict         # "stage-round" -> note

    def fields(self, stage: int, rnd: int) -> dict:
        rk = (stage, rnd)
        event = self.events.get(rk, "pvp")
        return {"round_event": event,
                "is_pve": rk in self.pve,
                "is_god_round": rk in self.gods,
                # a plain carousel only (Set 17's "opening_carousel" and god
                # rounds keep the pre-LT-01 False)
                "is_carousel": event == "carousel",
                "tempo_note": self.tempo.get(f"{stage}-{rnd}", ""),
                "round_schedule": self.label}


_last_schedule: Optional[tuple] = None  # (set, label) last logged


def round_schedule(set_number=None, *, root=None) -> RoundSchedule:
    """The round schedule for the resolved set (live set > RC_TFT_SET > newest).

    Never raises: a resolver or data failure yields the neutral schedule.
    """
    global _last_schedule
    n = None
    sched = None
    try:
        from tft import tft_set
        n = set_number if set_number is not None else tft_set.resolve_set(root=root)
        from tft import tft_pbe_data as d
        from tft import tft_prompt
        if n == d.CONSTANTS_SET and tft_prompt.set_has_gods(n, root=root):
            sched = RoundSchedule(n, SCHEDULE_GODS, dict(d.ROUND_EVENTS),
                                  frozenset(d.PVE_ROUNDS), frozenset(d.GOD_ROUNDS),
                                  dict(d.TEMPO_MILESTONES))
        elif n == 18:
            sched = RoundSchedule(n, SCHEDULE_SET18, dict(_SET18_EVENTS),
                                  _SET18_PVE, frozenset(), {})
    except Exception as e:  # noqa: BLE001
        logger.debug("TFT round schedule: set data unreadable, neutral: %s", e)
    if sched is None:
        sched = RoundSchedule(n, SCHEDULE_NEUTRAL, {}, frozenset(), frozenset(), {})
    if (sched.set_number, sched.label) != _last_schedule:
        _last_schedule = (sched.set_number, sched.label)
        logger.info("TFT round schedule: set %s -> %s", sched.set_number, sched.label)
    return sched


# -- envelope hygiene (S144-T-2924..2926) ---------------------------------------
# The :2999 allgamedata envelope is input RC does not author. Before this pass
# one field of the wrong shape (gameData or activePlayer null, scores a list,
# gameMode or gameTime null, level Infinity, kills a string, health "abc", an
# item name that is no string) raised out of TftStateReader.read();
# core/tft_worker.py logged "read error" and published NOTHING for that poll, so
# a drifted field silenced TFT coaching for as long as it stayed drifted.
# read() hands _parse a _clean_envelope COPY (the fetched dict is never mutated)
# in the shape it reads: an unreadable gameData is {} (read() then says "no
# game"), a non-string gameMode / mapTerrain / mapName is dropped, gameTime is
# a finite float >= 0 (else 0.0, the old missing-key default), a level outside
# the tactician range 1-11 (or a bool, or a fraction) is dropped so the reader
# keeps its last level with level_known False, kills / deaths are ints (else 0),
# an unreadable health / tftHP is None (the OCR fallback), an unreadable item is
# dropped, and a non-ASCII queueId string is dropped (isdigit() is True for a
# superscript two, which int() refuses).
_MAX_TFT_LEVEL = 11  # Set 18's roll odds run to 11 (tft_data.tier_odds_for_set)


def _finite(value: object) -> float | None:
    """Return ``value`` as a finite float (number or numeric string), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        f = float(value)
    except (ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None


def _clean_player(p: dict) -> dict:
    """Return a copy of one allPlayers row whose scores and health _parse can read."""
    q = dict(p)
    sc = p.get("scores")
    sc = dict(sc) if isinstance(sc, dict) else {}
    for key in ("kills", "deaths"):
        n = _finite(sc.get(key, 0))
        sc[key] = int(n) if n is not None else 0
    q["scores"] = sc
    for key in ("health", "tftHP"):
        if q.get(key) is not None and _finite(q[key]) is None:
            q[key] = None
    items = p.get("items")
    items = items if isinstance(items, list) else []
    q["items"] = [it for it in items if _readable_item(it)]
    return q


def _readable_item(it: object) -> bool:
    """Return True for an item _parse can name: a string or a dict holding one."""
    if isinstance(it, dict):
        it = it.get("displayName") or it.get("name")
    return isinstance(it, str)


def _clean_envelope(raw: object) -> dict:
    """Return a copy of a :2999 envelope with each field _parse reads in shape."""
    if not isinstance(raw, dict):
        return {}
    out = dict(raw)
    gd = raw.get("gameData")
    gd = dict(gd) if isinstance(gd, dict) else {}
    for key in ("gameMode", "mapTerrain", "mapName"):
        if key in gd and not isinstance(gd[key], str):
            del gd[key]
    qid = gd.get("queueId")
    if isinstance(qid, str) and not qid.isascii():
        del gd["queueId"]
    if "gameTime" in gd:  # a missing key stays missing (_parse reads 0)
        gt = _finite(gd["gameTime"])
        gd["gameTime"] = gt if gt is not None and gt >= 0 else 0.0
    out["gameData"] = gd
    ap = raw.get("activePlayer")
    ap = dict(ap) if isinstance(ap, dict) else {}
    lv = _finite(ap.get("level"))
    if lv is None or not lv.is_integer() or not 1 <= lv <= _MAX_TFT_LEVEL:
        ap.pop("level", None)
    else:
        ap["level"] = int(lv)
    out["activePlayer"] = ap
    players = raw.get("allPlayers")
    if isinstance(players, list):
        out["allPlayers"] = [_clean_player(p) if isinstance(p, dict) else p
                             for p in players]
    return out
