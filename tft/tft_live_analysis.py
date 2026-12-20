"""
tft/tft_live_analysis.py - Vision-based comp coaching with smart round-phase timing.
Scans once at planning phase (~1.5s after round start, later if busy then).
Skips combat. Force scan via right-click overrides all timing.
"""
import contextlib
import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import ClassVar, Optional

from core.polled_json import atomic_write_json

# RM-364: the name-plausibility layer (_is_valid_unit, _clean_units) covers the
# unit lists only; every other vision field is cleaned where it joins a prompt
# (S144-R-98: _fmt_names). At assembly, because moon_proxy.get_coaching is the
# PRIMARY egress here and messages.create only the fallback, so a guard at the
# SDK call would be dead code on the live path.
from core.prompt_sanitize import clean as _psan_clean
from core.prompt_sanitize import clean_iter as _psan_clean_iter

logger = logging.getLogger("rc.tft.live")

# LANE 8 CYCLE 43. The panel must never show a raw upstream error string
# (CLAUDE.md "Error Handling"), and it must not COLLAPSE either
# (feedback_no_reflow_on_data_absence) - so a failed cycle republishes the
# last known advice with a degraded marker beside it, and the raw error goes
# to logs/ only.
_DEGRADED_TEXT = "coaching paused - retrying"

# RM-302. Per-request bound for the two LOCAL-FALLBACK model calls below.
# Both are direct calls to api.anthropic.com, and the SDK default read
# timeout is 600 s (anthropic 0.96.0, DEFAULT_TIMEOUT read=600) inside a loop
# that ticks every 1.5 s. _run_cycle drops ticks rather than queueing them
# (`self._lock.acquire(blocking=False)`), so the symptom of an unbounded call
# is SILENCE, not a thread storm - and the cycle-43 degraded marker cannot
# help, because a call that never returns never raises into the handler.
# The primary path needs no bound of its own: core/moon_proxy.py TIMEOUT_S=8.
#
# 20.0 is DERIVED, not guessed, and deliberately not moon_proxy's 8 s - that
# figure bounds a LAN hop to a local relay, this is a WAN call with a
# 500-token completion. The `Live analysis in %dms` line has never once been
# emitted on this box (0 hits across 46 days of logs/, because moon_proxy
# answers first and this fallback stays cold), so the nearest MEASURED
# population stood in: the 200 records in data/coach_trace.jsonl, which are
# direct `messages.create` calls on this same model id from this same host,
# wall-clock bracketed by coaches/_base_coach.py `_record_coach_call`.
#   n=200  p50 5972 ms  p90 7048 ms  p95 7610 ms  p99 10947 ms  max 26000 ms
# 20 s is 1.8x that p99 and clears 199 of the 200, so a healthy call is not
# truncated into a false degraded panel, while worst-case silence falls from
# 600 s to 20 s per attempt.
#
# CAVEAT before anyone tunes this: the SDK RETRIES a timeout, so the true
# wall-clock ceiling is _MODEL_TIMEOUT_S x (max_retries + 1), i.e. 60 s at
# the SDK default of 2. Bounding that means passing max_retries where the
# client is constructed, which is a different row.
_MODEL_TIMEOUT_S = 20.0

_SECRET_RE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}")


def _safe_err(exc: object) -> str:
    """Format an upstream exception for a log line with secrets removed.

    The key reaches this module from API-Key-Claude.txt
    (app/_game_lifecycle.py _try_read_api_key -> core/tft_worker.py) and is
    handed to the SDK, so any upstream that echoes a credential into its
    error text would land it in logs/YYYY-MM-DD.log verbatim. No upstream is
    known to do that today; this is the defence-in-depth half, and it costs
    one regex.
    """
    return _SECRET_RE.sub("sk-ant-<redacted>", str(exc))


def _first_text(resp: object) -> Optional[str]:
    """The first TEXT block of a model response, or None.

    `resp.content[0].text` assumed both that a block exists and that the
    first one is text.

    The LIVE half is the empty content list: a response can stop with no
    block at all, and `content[0]` then raises IndexError into the blanket
    handler, which logged at ERROR and published nothing.

    The non-text half is DEFENCE, not a live defect, and the distinction was
    forced by the refutation pass: neither `messages.create` call in this
    module passes a `thinking` parameter, so the SDK cannot emit a thinking
    block at these sites today. Kept because the same shape WAS live at the
    :8889 inference boundary (lane 8 cycle 20) and costs nothing here.
    """
    blocks = getattr(resp, "content", None) or []
    for b in blocks:
        if getattr(b, "type", None) == "text":
            t = getattr(b, "text", None)
            if isinstance(t, str) and t.strip():
                return t
    for b in blocks:
        t = getattr(b, "text", None)
        if isinstance(t, str) and t.strip():
            return t
    return None


def _psan_items_equipped(mapping: object) -> dict:
    """RM-364: sanitise the keys and leaf strings of `items_equipped` before
    it is json.dumps'd into the analysis prompt.

    MEASURED NUANCE, recorded so this is not later called redundant:
    `json.dumps` is a PARTIAL defense here. It already escapes a newline into
    a literal backslash-n, so the section-delimiter vector was closed - but it
    passes an instruction-override phrase through verbatim, and these values
    are vision-model output. This closes the half json does not.

    Returns a plain dict; a non-mapping input becomes {} so the caller's
    `or {}` contract is preserved.
    """
    if not isinstance(mapping, dict):
        return {}
    out = {}
    for k, v in mapping.items():
        key = _psan_clean(k, max_len=64)
        if isinstance(v, list):
            out[key] = [_psan_clean(x, max_len=64) for x in v]
        elif isinstance(v, dict):
            out[key] = _psan_items_equipped(v)
        else:
            out[key] = _psan_clean(v, max_len=64)
    return out


def _as_name_list(value: object) -> list:
    """Coerce an operator-authored JSON field to a list of clean strings.

    unit_presence.json is written by another surface and is not schema
    checked. A non-string entry used to reach `", ".join(...)`, which sits
    outside every handler in _run_analysis, so a TypeError escaped into
    _loop's blanket handler and killed EVERY scan while the bad file
    remained on disk.
    """
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for v in value:
        if v is None or isinstance(v, (dict, list, tuple)):
            continue
        s = str(v).strip()
        if s:
            out.append(s)
    return out
# RM-301: serializes every read-modify-write of the live data file across the
# _loop thread (_write / _publish_degraded / _run_augment_select) and the
# hotkey thread (force_scan). Held ONLY across file I/O.
_DATA_FILE_LOCK = threading.Lock()
FORCE_SCAN_LOCK_TIMEOUT_S = 2.0
_TFT_CHAMPIONS = {
    # Set 17: Space Gods - confirmed from CommunityDragon PBE
    "Aatrox","Akali","Aurelion Sol","Aurora","Bard","Bel'Veth","Blitzcrank",
    "Briar","Caitlyn","Cho'Gath","Corki","Diana","Ezreal","Fiora","Fizz",
    "Gnar","Gragas","Graves","Gwen","Illaoi","Jax","Jhin","Jinx",
    "Kai'Sa","Karma","Kindred","LeBlanc","Leona","Lissandra","Lulu",
    "Maokai","Master Yi","Meepsie","Milio","Miss Fortune","Mordekaiser",
    "Morgana","Nami","Nasus","Nunu & Willump","Nunu","Ornn","Pantheon",
    "Poppy","Pyke","Rammus","Rek'Sai","Rhaast","Riven","Samira","Shen",
    "Sona","Tahm Kench","Talon","Teemo","The Mighty Mech","Twisted Fate",
    "Urgot","Veigar","Vex","Viktor","Xayah","Zed","Zoe",
    # Common display name variants
    "KaiSa","MissFortune","TahmKench","MasterYi","TwistedFate",
    "AurelionSol","TheMightyMech","BelVeth","NunuWillump",
    # Older set champions that may appear in ARAM/revival modes
    "Ashe","Braum","Anivia","Volibear","Sejuani","Udyr","Tryndamere",
    "Rumble","Ziggs","Smolder","Shyvana","Swain","Neeko",
    "Janna","Rakan","Annie","Katarina","Draven","Twitch","Kennen",
    "Sett","Ahri","Kayn","Nocturne","Xerath","Brand","Evelynn",
    "Nidalee","Shaco","Wukong","Jarvan IV","Rengar","Lucian","Taliyah","Qiyana","Kassadin","Malzahar","Yuumi",
    "Trundle","Dr. Mundo","Warwick","Silco","Sevika","Mel","Ambessa",
    "Heimerdinger","Jayce","Vi","Ekko","Powder",
    "Camille","Lux","Syndra","Soraka","Tristana","Zeri",
    "Sivir","Kog'Maw","Vayne","Aphelios","Orianna","Ryze","Vladimir",
    "Cassiopeia","Zyra","Vel'Koz","Seraphine","Zilean","Azir",
    "Renekton","Olaf","Sylas","Darius","Sion","Irelia",
    "Yone","Yasuo","Lee Sin","Galio","Malphite","Garen","Taric",
}


def _ingested_names():
    """RM-840: champion + trait names of EVERY ingested set (tft/tft_set.py).

    The literal roster above is Set 17 plus legacy names. Set 18 is live
    beside Set 17 and which one a game runs is live-game-gated, so the
    whitelist takes the union of all ingested rosters; without it every Set
    18 unit on the board read as "unknown". Fail-soft: no data, no change.
    """
    try:
        from tft import tft_set
        return tft_set.all_champion_names(), tft_set.all_trait_names()
    except Exception:  # noqa: BLE001
        return set(), set()


_INGESTED_CHAMPIONS, _INGESTED_TRAITS = _ingested_names()
_TFT_CHAMPIONS |= _INGESTED_CHAMPIONS
_TFT_CHAMP_LOWER={c.lower() for c in _TFT_CHAMPIONS}
_FAKE_AUGMENT_RE=re.compile(r"^augment\d*$",re.IGNORECASE)
_NOT_UNIT_LABELS={
    "reroll","buy xp","sell","level up","refresh","skip","lock","buy","xp","levelup",
    "longshot","quickstriker","vanquisher","disruptor","slayer","defender","demacia",
    "shurima","emperor","arcanist","freljord","vanguard","challenger","juggernaut",
    "invoker","bastion","brawler","commander","psionic","gunslinger","sniper",
    "anima","arbiter","dark","star","meeple","mecha","nova","primordian","stargazer",
    "space","groove","shepherd","voyager","replicator","conduit","fateweaver",
    "marauder","rogue","factory","timebreaker","astronaut","warden","darkin","dragonborn","blacksmith",
    "noxus","piltover","zaun","targon","bilgewater","void","shadow","isles","ixtal","ionia",
    # Set 16 traits that slip through from stale OCR reads
    "chemtech","enforcer","hextech","innovator","transformer","socialite","syndicate",
    "mercenary","scholar","scrap","bruiser","colossus","mutant","yordle","yordle-tech",
    # Set 17 trait names that OCR misreads as unit names
    "forgefire","n.o.v.a","eternal","harvester",
    "chronokeeper","automata","conqueror","divinity","celestial","divine","radiant",
    "contract","killer","god","boon","prismatic","silver","gold","stellar",
    # Generic trait/descriptor words not valid as unit names
    "2-star","3-star","1-star","tier","cost","unit","champion","unknown",
    "empty","front","back","mid","row","col","tank","carry","support","dps",
    "trait","origin","class","active","inactive","breakpoint",
}
# RM-303: trait names OCR reads as unit names (was a local of _write that
# guarded shop_units only).
_TRAIT_NAMES = frozenset({
    "timebreaker","space groove","dark star","anima","nova","n.o.v.a.","meeple","mecha",
    "conduit","redeemer","rogue","stargazer","psionic","shepherd","vanguard","primordian",
    "bastion","fateweaver","voyager","scholar","bruiser","defender","invoker","quickstriker",
    "slayer","vanquisher","arcanist","juggernaut","warden","gunslinger","replicator",
    "ixtal","yordle","shadow isles","zaun","bilgewater","noxus","freljord","demacia",
    "ionia","targon","shurima","marauder","eternal","harvester","chronokeeper",
    "challenger","gun goddess","longshot","sniper","arbiter","contract killer",
    "stellar","automata","conqueror","soul","void","arcane","channeler",
    "party crasher","divine","factory new","darkin","dragonborn",
    "astron","astronaut","primordial"})


def _collision_free(traits, champs_lower):
    """Ingested trait names that can never swallow a champion name.

    _is_trait_label runs BEFORE the roster check in _sanitize_units, so a
    trait equal to (or a "<trait> "/"<trait>/" prefix of) any champion would
    turn that champion into "unknown". Such a trait is left out.
    """
    out = set()
    for t in traits:
        tl = str(t).lower().strip()
        if not tl or any(c == tl or c.startswith((tl + " ", tl + "/"))
                         for c in champs_lower):
            continue
        out.add(tl)
    return out


# RM-840: every ingested set's traits (Set 18 Elderwood, Fae, Coven, ...).
_TRAIT_NAMES = _TRAIT_NAMES | frozenset(_collision_free(_INGESTED_TRAITS, _TFT_CHAMP_LOWER))
_STAR_SUFFIX_RE = re.compile(r"\s*[1-3]\s*-?\s*(?:star|\*)\s*$", re.IGNORECASE)


def _is_trait_label(ul):
    """True when a lowercased unit string is a trait name (incl. "A/B" and
    the "unknown Trait/Trait" vision format)."""
    def _hit(s):
        if any(s == t or s.startswith((t + " ", t + "/")) for t in _TRAIT_NAMES):
            return True
        return "/" in s and all(p.strip() in _TRAIT_NAMES for p in s.split("/"))
    if _hit(ul):
        return True
    if ul.startswith("unknown "):
        rest = ul[8:].strip()
        return bool(rest) and _hit(rest)
    return False


def _unit_base(u):
    """Champion name with cost "(...)" and star ("2-star") annotations off."""
    s = str(u).strip().split("(")[0].strip()
    return _STAR_SUFFIX_RE.sub("", s).strip()


def _sanitize_units(units):
    """RM-303: the one sanitizer for board / bench / shop.

    Placeholders ("", "empty", "unknown", "SPECTATING") pass through. A
    trait label or a name off the Set 17 roster becomes "unknown"; a real
    champion keeps its original text (star / cost annotations intact).
    Roster measured 2026-10-03 against data/meta/tft_set17_champion_codes.json
    (64 names) and every comp unit in tft_set17_meta.json /
    tft_set17_pbe_meta.json (61 names): zero missing, so extending the
    whitelist to the BOARD rewrites no legitimate champion. RM-840 widened
    the roster to every ingested set (tft/tft_set.py), Set 18 included.
    """
    out = []
    for u in (units if isinstance(units, list) else []):
        if not u or u in ("empty", "unknown") or str(u).strip().upper() == "SPECTATING":
            out.append(u)
            continue
        ul = str(u).lower().strip()
        if _is_trait_label(ul):
            out.append("unknown")
            continue
        out.append(u if _unit_base(u).lower() in _TFT_CHAMP_LOWER else "unknown")
    return out


def _coerce_hp(v):
    """RM-303: hp to a number before the 0..100 clamp; non-numeric -> None.

    A vision read of the STRING "999" used to bypass the isinstance-gated
    clamp and reach ops/rc_state_validator.py as an out-of-range value.
    Out-of-range keeps the historical clamp target of 0.
    """
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(str(v).strip()) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or f in (float("inf"), float("-inf")):
        return None
    if f > 100 or f < 0:
        return 0
    return int(f) if f == int(f) else f


_NOT_AUGMENTS={"buy xp","reroll","sell","level up","refresh","skip","lock","bruiser","defense","attack"}
def _is_valid_unit(name):
    if not name or name=="empty": return False
    b=name.split()[0].lower()
    if b in _NOT_UNIT_LABELS: return False
    if len(b)>1 and b[0]=="x" and b[1].isupper(): return False
    return len(b)>=2 and not (b.isupper() and len(b)>4)

# NOT a cache_control candidate (item 286): static portion ~669 tok < the
# 2048-tok Haiku cache floor AND the primary path is the FROZEN single-string
# core.moon_proxy.get_coaching(), so a system/user split is unreachable here.
# Guard: tests/test_prompt_cache_floor_item286.py.
_ANALYSIS_PROMPT_TEMPLATE = """\
You are a Challenger TFT coach giving real-time advice.
IMPORTANT: Only analyse YOUR board (bench/shop visible at bottom). If spectating, output "SPECTATING" in Comp.

=== CURRENT GAME STATE ===
Stage/Round: {stage_round}
Level: {level}  HP: {hp}  Gold: {gold}
Board units: {board}
Bench units: {bench}
Shop units: {shop}
Items equipped: {items_equipped}
Items on bench: {items_bench}
Active traits: {traits}
Active augments: {augments}
{loss_context}
{augment_context}

COMP IDENTIFICATION: Name after TOP 2-3 traits by count. Traits list is ground truth. Maintain comp direction.
HP: Only flag if < 25. 30-50 at stage 5+ is normal.
GRID: A=row4(front), B=row3, C=row2, D=row1(back). Cols 1-7.

RULES:
- Shop: read the CHAMPION NAME (large bold text) on each card, NOT the trait/origin tags below it.
- These are ALL TRAIT NAMES, never champion names: Timebreaker, Space Groove, Dark Star, Anima, N.O.V.A., NOVA, Meeple, Mecha, Conduit, Redeemer, Rogue, Stargazer, Psionic, Shepherd, Vanguard, Primordian, Bastion, Fateweaver, Voyager, Scholar, Bruiser, Defender, Invoker, Quickstriker, Slayer, Vanquisher, Arcanist, Juggernaut, Warden, Gunslinger, Replicator, Ixtal, Yordle, Shadow Isles, Zaun, Bilgewater, Noxus, Freljord, Demacia, Ionia, Targon, Shurima.
- If you cannot read the champion name clearly, use "unknown" - NEVER output a trait name as a shop unit. If you cannot read the champion name, use "unknown".
- Use display names. SELL only bench units. BUY only shop units. No guessing.
- If Board units has entries but they are ALL "unknown", units ARE on board but unidentified - say "board active - units unidentified" in Loss. NEVER say "empty board", "no units", "completely empty", "zero board" when board_units has entries.
- If Board units is empty at stage 3+, this means the scan happened during COMBAT - do NOT say "no units on board" or "critical deficit". Say "combat scan - board not visible".
- UnitPlacement: ONLY units from "Board units" above. NEVER include shop, bench, or suggested units.
- If Board units shows "unknown", skip those - only position units you can NAME from the board list.
- The board canvas shows YOUR current units. Do NOT add units you want the player to buy.

OUTPUT - 9 fields, one line each. NO markdown.
Comp: <dominant traits + carry>
Build: <1-2 units to star-up>
Buy: <shop units or "hold gold">
Sell: <bench units or "none">
Keep: <bench units worth holding>
AugmentPlay: <how to use augment, or "N/A">
Loss: <weakness if lost, else "N/A">
UnitPlacement: <board units positioned - "Jinx D7, Vi A1">
UnitSwap: <"Swap X for Y" or "none">
"""

# NOT a cache_control candidate (item 286): static portion ~51 tok, far below
# the 2048-tok Haiku cache floor. Guard: tests/test_prompt_cache_floor_item286.py.
_AUGMENT_SELECT_PROMPT = """\
Challenger TFT augment selection.
Stage/Round: {stage_round}  Level: {level}
Board: {board}  Traits: {traits}  Augments: {augments}
Choices:
{choices}
OUTPUT (3 lines, NO markdown):
Take: <name>
Why: <one sentence>
Gameplan: <what changes>
"""

class TftLiveAnalysis:
    # RM-858: a hard-coded _GOD_ROUNDS={(2,4),(3,4),(4,4)} (the Set 17 Realm
    # of the Gods table) sat here and _loop acted on it for every set. God
    # rounds now come from the resolved set's round schedule (_is_god_round,
    # RM-855 round_schedule), so Set 18 and unknown sets get none.
    # _AUGMENT_ROUNDS STAYS, for every set (RM-858 decision): it only sets
    # the scan cadence (every 20 s instead of one planning scan) and writes no
    # label to the state, a panel or a prompt; augment-select advice is driven
    # by the vision read (is_augment_select in _run_cycle), not by this set.
    # It is not part of the Set 17 god tables (tft/tft_pbe_data.py carries no
    # augment round) and RoundSchedule has no augment field to route through.
    # A wrong guess on a set with other augment rounds costs extra scans or
    # leaves the one planning scan plus the force scan, never a wrong label.
    # Set 18's augment rounds 2-1 / 3-2 / 4-2 were read off the live HUD round
    # strip (LT-01, tft/tft_state_reader.py _SET18_EVENTS); this set is the
    # same three rounds.
    _AUGMENT_ROUNDS: ClassVar[set] = {(2,1),(3,2),(4,2)}
    _CAROUSEL_EVENTS: ClassVar[set] = {"carousel","opening_carousel","realm_of_gods"}
    def __init__(self, api_key: str, data_file, model: str = "claude-haiku-4-5-20251001") -> None:
        import anthropic

        from tft.tft_vision_reader import TftVisionReader
        self._client=anthropic.Anthropic(api_key=api_key, base_url="https://api.anthropic.com"); self._model=model; self._data_file=data_file
        self._vision=TftVisionReader(api_key,model)
        self._lock=threading.Lock(); self._running=False; self._thread=None
        self._last_round=(0,0); self._last_vision=0.0; self._last_write={}; self._coach_state={}
        self._debug=False; self._known_augments=[]
        self._force_flag=False; self._round_start_time=0.0; self._scanned_planning=False
    def start(self) -> None:
        self._running=True; self._thread=threading.Thread(target=self._loop,daemon=True,name="TftLiveAnalysis")
        self._thread.start(); logger.info("TftLiveAnalysis started")
    def shutdown(self) -> None: self._close()
    def force_scan(self) -> None:
        # arch: phase 7 P2-C - clear stale choices on augment-select force scan
        # so the fresh vision read produces new advice
        # RM-301: this read-modify-write runs on the hotkey thread while the
        # _loop thread's writers RMW the same file; unserialized, the loser's
        # fields were lost. It now takes _DATA_FILE_LOCK - which is held ONLY
        # across file I/O, never across the vision read or the model call
        # (self._lock spans those) - with a BOUNDED wait. Give-up path: if
        # the lock is not free within FORCE_SCAN_LOCK_TIMEOUT_S the pre-clear
        # is skipped (logged) and the forced scan still runs; the next
        # augment-select publish overwrites the stale choices anyway.
        if not _DATA_FILE_LOCK.acquire(timeout=FORCE_SCAN_LOCK_TIMEOUT_S):
            logger.warning("force_scan: data file busy > %.1fs - pre-clear skipped",
                           FORCE_SCAN_LOCK_TIMEOUT_S)
        else:
            try:
                _f = Path(str(self._data_file))
                _d = json.loads(_f.read_text(encoding="utf-8"))
                if isinstance(_d, dict) and _d.get("augment_select"):
                    _d["augment_choices"] = []
                    _d["aug_take"] = ""
                    _d["aug_why"] = ""
                    _d["aug_plan"] = "Rescanning augment choices..."
                    atomic_write_json(_f, _d)
            except Exception as _exc:  # noqa: BLE001
                logger.debug("force_scan pre-clear failed: %s", _safe_err(_exc))
            finally:
                _DATA_FILE_LOCK.release()
        self._force_flag = True
        logger.info("Force vision scan triggered (augment reroll path)")
    # -- S144-T-3257: whose game a scan belongs to ----------------------------
    # A scan spans a vision read and a model call (many seconds), so it can
    # finish after its game did. shutdown() closes the instance for good (the
    # worker builds a new one per game) and the gate's NEW_GAME verdict moves
    # _game_no on; either makes the running scan _outdated, and an outdated
    # scan publishes nothing. Class-level defaults serve objects built without
    # __init__ (tests).
    _closed = False
    _published = False
    _game_no = 0
    _scan_game_no = 0

    def _outdated(self) -> bool:
        return self._closed or self._scan_game_no != self._game_no

    def _close(self) -> None:
        self._running = False
        self._closed = True
        self._blank_published()

    def _blank_published(self) -> None:
        """Empty every field of the data file when this instance wrote it.

        At game end app/_game_lifecycle.py blanks the file before it stops the
        worker, so a publish between the two would keep the finished game on
        the board. _published is read under the lock, so a write already under
        way counts. Not through _write(): that keeps early-stage augments.
        """
        if not _DATA_FILE_LOCK.acquire(timeout=FORCE_SCAN_LOCK_TIMEOUT_S):
            logger.warning("data file busy > %.1fs - last game's board not cleared",
                           FORCE_SCAN_LOCK_TIMEOUT_S)
            return
        try:
            if not self._published:
                return
            self._last_write = {}
            atomic_write_json(self._data_file, {
                k: v if k == "mode" else type(v)()
                for k, v in _load(self._data_file).items() if v is not None})
            self._published = False
        except OSError as exc:
            logger.warning("last game's board not cleared: %s", _safe_err(exc))
        finally:
            _DATA_FILE_LOCK.release()

    def _publish_locked(self, data: dict) -> bool:
        """Write data unless its scan is outdated. Call with _DATA_FILE_LOCK held."""
        if self._outdated():
            logger.debug("scan outlived its game - not published")
            return False
        landed = _write(self._data_file, data)
        self._published = self._published or landed
        return landed

    # -- RM-615: stage-round plausibility gate --------------------------------
    # Pre-RM-615 notify_round trusted every read: any stage > 2 -> stage <= 2
    # read was a NEW GAME (augments + placement cleared), so one OCR misread
    # mid game wiped them; any change reset the round timer and re-armed the
    # planning scan (a paid vision call); the misread label reached the
    # prompt via _coach_state; and a game left at stage 2 was never seen to
    # end. Every read now goes through core/tft_stage_gate.py. A genuine new
    # game BYPASSES the gate: the gate itself reports it when the game clock
    # restarts (or, with no clock, by the old stage rule), and the reset
    # below runs on that verdict.
    # The gate is created and imported lazily, here and not in __init__ or at
    # module top: one gate per instance, objects built without __init__
    # (tests) get one too, and the lines above the phase-7 P2-C arch marker
    # in force_scan stay put (tools/gen_archmap.py cites it by line in
    # docs/ARCHITECTURE.md). The queue comes from each state's "variant".
    def _gate(self):
        g = getattr(self, "_stage_gate", None)
        if g is None:
            from core.tft_stage_gate import StageGate
            g = self._stage_gate = StageGate(min_round_s=self._reader_pace(),
                                             table=self._reader_table())
        return g
    @staticmethod
    def _reader_pace():
        """The measured pace floor, computed at runtime from the reader's round
        table for the resolved set (time_table(), never copied), so the Set 18
        or a re-measured table flows in; None (no rate) when it is unreadable."""
        pace = None
        try:
            from core.tft_stage_gate import pace_floor_from_table
            from tft import tft_state_reader
            pace = pace_floor_from_table(tft_state_reader.time_table())
        except Exception:  # noqa: BLE001
            pace = None
        if pace is None:
            logger.info("Stage gate: no measured pace from the reader's round table - running unrated")
        return pace

    @staticmethod
    def _reader_table() -> object:
        """Return the same round table for the gate's clock screen (S144-R-93)."""
        # None when the reader cannot give one: _reader_pace logs that case.
        with contextlib.suppress(Exception):
            from tft import tft_state_reader
            return tft_state_reader.time_table()
        return None
    def _note_clock_source(self, state: dict) -> None:
        """Rebase the gate's clock when its source changes inside one game."""
        # S144-R-100: the standalone clock falls by the load time when the
        # first per-round file takes over from the process age, and the gate
        # read that as a restarted game. Only a read that names its game, and
        # no other game than the last one named, rebases: a new game changes
        # the source too, and its restarted clock must still be seen.
        basis, game = state.get("clock_basis"), state.get("game_id") or ""
        before = getattr(self, "_clock_basis", None)
        known = getattr(self, "_clock_game", "")
        self._clock_basis, self._clock_game = basis, game or known
        if before and basis != before and game and (not known or known == game):
            self._gate().rebase_clock()
            logger.debug("Game clock source changed (%s -> %s)", before, basis)

    def _gated(self, state):
        """Judge one read (once per state object: the worker hands the SAME
        dict to notify_coach_state and notify_round) and return the state to
        act on - the read itself, or a copy holding the accepted round."""
        from core.tft_stage_gate import NEW_GAME, REVERT
        if not isinstance(state, dict): return state
        if state is getattr(self, "_gate_seen", None): return self._gate_view
        gate = self._gate(); gate.set_queue(state.get("variant"))
        self._note_clock_source(state)
        v = gate.observe(state.get("stage"), state.get("round"), state.get("game_time_s"))
        if v.kind == NEW_GAME:
            self._known_augments=[]
            self._game_no += 1
            self._blank_published()
            self._clock_game = ""   # the old game's id must not name the new one
            gate.set_pace(self._reader_pace())   # the new game may run another set's table
            gate.set_table(self._reader_table())
            logger.info("New game detected (%s, read %s) - augments cleared", v.reason, state.get("stage_round"))
        view = state
        if gate.accepted is None or tuple(gate.accepted) != (state.get("stage"), state.get("round")):
            # The read is not the round to act on (held, or a majority move
            # decided by earlier reads, or a non-int spelling of it): act on
            # the gate's accepted round instead.
            view = self._held_view(state, gate.accepted)
            logger.debug("Stage read %s held (%s); acting on %s", state.get("stage_round"), v.reason,
                         view.get("stage_round") or "none")
        self._gate_seen = state; self._gate_view = view
        # The round bookkeeping moves HERE, on the first sight of each state:
        # the TftWorker poll loop in core/tft_worker.py calls
        # notify_round only when the RAW read changed, so a round the gate
        # accepts on a poll with no raw change (a confirmation) reaches only
        # notify_coach_state.
        self._apply_round(view, v.kind == REVERT)
        return view
    def _apply_round(self, view, revert):
        """Start the gated round's timer when it changes. A REVERT (the last
        advance was a misread) restores the round bookkeeping it replaced, so
        a flicker re-arms no planning scan for the round that never began."""
        sr = (view.get("stage",0), view.get("round",0))
        if sr == self._last_round: return
        before = getattr(self, "_round_before", None)
        if revert and before and before[0] == sr:
            self._last_round, self._round_start_time, self._scanned_planning = before
            self._round_before = None
            return
        self._round_before = (self._last_round, self._round_start_time, self._scanned_planning)
        self._last_round=sr; self._round_start_time=time.time()
        self._scanned_planning=False
    @staticmethod
    def _held_view(state, accepted):
        """A copy of state carrying the accepted round (none yet = 0-0 / "")
        and that round's schedule fields, so a held read leaves no label of
        its own (a misread onto a carousel round would park _loop)."""
        st, rn = accepted or (0, 0)
        view = dict(state)
        view.update({"stage": st, "round": rn, "stage_round": f"{st}-{rn}" if accepted else ""})
        try:
            from tft import tft_state_reader
            view.update(tft_state_reader.round_schedule().fields(st, rn))
        except Exception:  # noqa: BLE001
            pass
        return view
    # Both entry points gate the read; the round change is applied in _gated.
    def notify_round(self, state: dict) -> None: self._coach_state=self._gated(state)
    def notify_coach_state(self, state: dict) -> None: self._coach_state=self._gated(state)
    def _is_carousel_or_spectate(self):
        cs=self._coach_state; return cs.get("round_event","") in self._CAROUSEL_EVENTS or cs.get("is_carousel",False)
    @staticmethod
    def _is_god_round(sr) -> bool:
        """RM-858: True only when the resolved set's round schedule
        (tft/tft_state_reader.py round_schedule, RM-855) marks sr a god round:
        the Set 17 Realm of the Gods table for Set 17 with that mechanic, no
        round for any other set. Never raises."""
        try:
            from tft import tft_state_reader
            return bool(tft_state_reader.round_schedule().fields(*sr)["is_god_round"])
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _tft_gate_off() -> bool:
        # RM-1159: True when the tft spend switch is off. Fail-open: any
        # error reading the gate reads as 'on' (False).
        with contextlib.suppress(Exception):
            from core.cost_tracker import get_tracker as _gt0
            return bool(_gt0().gate_disabled("tft"))
        return False
    # S144-T-3263: when, in seconds into the round, a planning scan may still
    # start if a scan from before the round held _loop past the 1.5-3.5 s
    # window. The shortest planning phase in three live TFT.log files is 18 s
    # (63 phases); the 6 s left over cover a round the worker saw late.
    _LATE_PLANNING_SCAN_S = (3.5, 12.0)
    def _loop(self):
        while self._running:
            try:
                now=time.time(); sr=self._last_round
                if self._force_flag:
                    self._force_flag=False; self._last_vision=now; self._run_cycle(); time.sleep(1.5); continue
                if self._is_carousel_or_spectate(): time.sleep(2.0); continue
                if sr in self._AUGMENT_ROUNDS or self._is_god_round(sr):
                    # Augment/God rounds: scan once when it starts, then every 20s max
                    # (was every 5s - too expensive with sonnet)
                    if (now-self._last_vision)>=20.0: self._last_vision=now; self._run_cycle()
                    time.sleep(2.0); continue
                ra=now-self._round_start_time if self._round_start_time>0 else 999
                scan=False
                # Late only when no scan has started since the round did.
                lo, hi = self._LATE_PLANNING_SCAN_S
                late = lo <= ra < hi and self._last_vision < self._round_start_time
                if (1.5<=ra<3.5 or late) and not self._scanned_planning:
                    scan=True; self._scanned_planning=True; logger.debug("Vision: planning scan (%.1fs)",ra)
                # Mid-round scan removed - 1 scan/round is sufficient and halves sonnet cost
                if scan: self._last_vision=now; self._run_cycle()
            except Exception as e:  # noqa: BLE001
                logger.error("LiveAnalysis loop: %s", _safe_err(e))
            time.sleep(1.5)
    def _run_cycle(self):
        if not self._lock.acquire(blocking=False): return
        # RM-1308: the AI status bar chain (set_ai_bar and the _notify_*
        # helpers) was removed - TftAiStatusBar is defined nowhere in the repo
        # and nothing ever wired one. The lock is still released on every exit.
        try:
            # RM-1159: the paid vision scan is gated on the tft spend switch
            # BEFORE the call (the check in _run_analysis ran after it). An
            # unreadable gate stays open, matching every other gate caller.
            if self._tft_gate_off():
                return
            self._scan_game_no = self._game_no
            vs=self._vision.read()
            if not vs or self._outdated(): return
            if vs.get("augments"): vs["augments"]=[a for a in vs["augments"] if a and not _FAKE_AUGMENT_RE.match(str(a))]
            na=[a for a in (vs.get("augments") or []) if a and a not in self._known_augments]
            if na: self._known_augments.extend(na)
            # Always inject full accumulated augments back into vs so _write sees them
            if self._known_augments:
                vs["augments"] = list(self._known_augments)
            if vs.get("is_augment_select"):
                ch=[c for c in (vs.get("augment_choices") or []) if c and (isinstance(c,dict) or str(c).lower() not in _NOT_AUGMENTS)]
                vl=[c if isinstance(c,str) else c.get("name","") for c in ch if (isinstance(c,dict) and c.get("description")) or (isinstance(c,str) and len(c.split())>=2)]
                if len(vl)>=2: self._run_augment_select(vs); return
                vs["is_augment_select"]=False
            bu=vs.get("board_units") or []
            if bu and any(str(u).upper()=="SPECTATING" for u in bu):
                logger.debug("SPECTATING detected - skipping"); return
            self._run_analysis(vs)
        finally:
            self._lock.release()
    @staticmethod
    def _clean_units(units,trait_names):
        r=[]
        for u in (units or []):
            if not u or u in ("empty","unknown"): continue
            s=str(u)
            if not _is_valid_unit(s): continue
            b=s.split(maxsplit=1)[0].lower()
            if b in _NOT_UNIT_LABELS or b in trait_names: continue
            r.append(s)
        return r
    def _run_analysis(self,vs):
        try:
            from core.cost_tracker import get_tracker as _gt
            if _gt().gate_disabled("tft"): return
        except Exception: pass  # noqa: BLE001
        cs=self._coach_state; rt=vs.get("traits_active") or []
        tn={t.split()[0].lower() for t in rt if t}
        bc=self._clean_units(_sanitize_units(vs.get("board_units")),tn); bn=self._clean_units(_sanitize_units(vs.get("bench_units")),tn); sc=self._clean_units(_sanitize_units(vs.get("shop_units")),tn)  # RM-303: same sanitizer the payload gets
        lc=f"LAST ROUND LOST - took {vs.get('round_damage','?')} damage." if vs.get("last_round_result")=="loss" else ""
        ac=f"ACTIVE AUGMENTS: {_fmt_names(vs.get('augments',[]))}" if vs.get("augments") else ""
        # Unit presence from board/roster clicks
        # LANE 8 CYCLE 43: one read, one handler, and every field coerced.
        # This block used to read the file TWICE and bind _pd inside the try,
        # so the trailing `_pd.get(...)` was only safe by accident - the
        # conditional expression short-circuits on the same failure that
        # leaves _pd unbound. It also passed the raw JSON straight to
        # ", ".join(), outside any handler. See _as_name_list.
        _pf=Path(str(self._data_file)).parent/"unit_presence.json"
        _bc,_ep,_ml=[],[],None
        try:
            _pd=json.loads(_pf.read_text(encoding="utf-8")) if _pf.exists() else {}
            if isinstance(_pd,dict):
                _bc=_as_name_list(_pd.get("board_confirmed"))
                _ep=_as_name_list(_pd.get("extra_present"))
                _lv=_pd.get("manual_level")
                if isinstance(_lv,(int,float,str)) and str(_lv).strip():
                    _ml=str(_lv).strip()
        except Exception as _exc:  # noqa: BLE001
            logger.debug("unit_presence.json unreadable: %s", _safe_err(_exc))
        if _bc: ac=(ac+"\nCONFIRMED ON BOARD: "+", ".join(_bc)+".").strip()
        if _ep: ac=(ac+"\nALSO PRESENT (not in comp): "+", ".join(_ep)+".").strip()
        if _ml: ac=(ac+f"\nCURRENT LEVEL: {_ml} (player-confirmed).").strip()
        p=_ANALYSIS_PROMPT_TEMPLATE.format(stage_round=cs.get("stage_round","?"),level=vs.get("level") or cs.get("level","?"),
            hp=vs.get("hp") or "?",gold=vs.get("gold") or "?",board=_fmt(bc),bench=_fmt(bn),shop=_fmt(sc),
            items_equipped=json.dumps(_psan_items_equipped(vs.get("items_equipped")),indent=None),items_bench=_fmt_names(vs.get("items_on_bench")),
            traits=_fmt_names(vs.get("traits_active")),augments=_fmt_names(vs.get("augments")),loss_context=lc,augment_context=ac)
        try:
            t0=time.time()
            raw=None
            try:
                from core.moon_proxy import moon_proxy
                raw=moon_proxy.get_coaching(p,model=self._model)
            except Exception as _exc:  # noqa: BLE001
                logger.debug("moon_proxy.get_coaching primary path failed: %s", _safe_err(_exc))
            if raw is None:
                resp=self._client.messages.create(model=self._model,max_tokens=500,messages=[{"role":"user","content":p}],timeout=_MODEL_TIMEOUT_S)
                # AUDIT 2026-05-23 (cost-trace gap C): feed cost_tracker on
                # local-fallback path. moon_proxy primary records via vision_server.
                try:
                    from core.cost_tracker import record_anthropic_response
                    record_anthropic_response(resp, model=self._model, purpose="tft_live_analysis")
                except Exception as _exc:  # noqa: BLE001
                    logger.debug("cost_tracker record: %s", _safe_err(_exc))
                raw=_first_text(resp); logger.info("Live analysis in %dms",int((time.time()-t0)*1000))
            if not isinstance(raw,str) or not raw.strip():
                logger.warning("Live analysis: no usable text block in response")
                self._publish_degraded(vs,cs); return
            f=_parse_analysis(raw)
            if f.get("comp","").upper().startswith("SPECTATING"): logger.debug("Spectating - skip"); return
            if self._debug or not f: logger.debug("Raw:\n%s",raw[:600])
            if not any(f.values()):
                # S144-T-3259: prose or empty fields used to publish nine
                # blank fields as healthy advice.
                logger.warning("Live analysis: no advice field in the reply")
                self._publish_degraded(vs,cs)
                return
            self._write(vs,f,cs)
        except Exception as e:  # noqa: BLE001
            # CLAUDE.md "Error Handling": the raw string goes to logs/ ONLY.
            # Pre-fix this branch was the whole handler, so an exhausted
            # balance or a 400 published NOTHING and the panel held the
            # previous round's advice indefinitely with no indication.
            logger.error("Live analysis API: %s", _safe_err(e))
            self._publish_degraded(vs,cs)
    def _publish_degraded(self,vs,cs):
        """Republish live state with a friendly degraded marker.

        Keeps the last known advice so the panel still RENDERS
        (feedback_no_reflow_on_data_absence) and adds `degraded` /
        `degraded_message` beside it. Never carries the upstream error text.
        """
        try:
            with _DATA_FILE_LOCK:  # RM-301: serialize the read-modify-write
                out=_load(self._data_file)
                out.update({"mode":"tft_live","stage_round":cs.get("stage_round",""),
                            "level":vs.get("level") or cs.get("level"),"hp":_coerce_hp(vs.get("hp")),
                            "augment_select":False,"augment_choices":[],"degraded":True,"degraded_message":_DEGRADED_TEXT})
                self._publish_locked(out)
            # Invalidate the write gate. Without this, a recovery cycle whose
            # advice is byte-identical to the last good one compares equal to
            # _last_write, is suppressed, and leaves degraded=True on disk
            # after the outage has already cleared.
            self._last_write={}
        except Exception as _exc:  # noqa: BLE001
            logger.error("degraded publish failed: %s", _safe_err(_exc))

    def _run_augment_select(self,vs):
        try:
            from core.cost_tracker import get_tracker as _gt
            if _gt().gate_disabled("tft"): return
        except Exception: pass  # noqa: BLE001
        cs=self._coach_state; ch=vs.get("augment_choices") or []
        if not ch: return
        def _fc(c): return f"{c.get('name','?')}: {c.get('description','')}" if isinstance(c,dict) else str(c)
        p=_AUGMENT_SELECT_PROMPT.format(stage_round=cs.get("stage_round","?"),level=vs.get("level") or cs.get("level","?"),
            board=_fmt(self._clean_units(_sanitize_units(vs.get("board_units")),set())),traits=_fmt_names(vs.get("traits_active")),
            # RM-364: sanitise the RENDERED choice at the join, NOT inside
            # _fc - _fc also feeds the `augment_choices` list written to the
            # coaching data file below (:527), which the dashboard panel
            # renders, and cleaning there would rewrite panel text this row
            # does not authorise. max_len 300: augment descriptions are
            # genuinely long and the 200 default would truncate real content.
            augments=_fmt_names(vs.get("augments")),choices="\n".join(f"- {_psan_clean(_fc(c), max_len=300)}" for c in ch))
        try:
            _araw=None
            try:
                from core.moon_proxy import moon_proxy
                _araw=moon_proxy.get_coaching(p,model=self._model)
            except Exception as _exc:  # noqa: BLE001
                logger.debug("moon_proxy.get_coaching augment-select path failed: %s", _safe_err(_exc))
            if _araw is None:
                _aresp=self._client.messages.create(model=self._model,max_tokens=300,messages=[{"role":"user","content":p}],timeout=_MODEL_TIMEOUT_S)
                # AUDIT 2026-05-23 (cost-trace gap C): feed cost_tracker on
                # local-fallback path. moon_proxy primary records via vision_server.
                try:
                    from core.cost_tracker import record_anthropic_response
                    record_anthropic_response(_aresp, model=self._model, purpose="tft_live_aug_select")
                except Exception as _exc:  # noqa: BLE001
                    logger.debug("cost_tracker record: %s", _safe_err(_exc))
                _araw=_first_text(_aresp)
            if not isinstance(_araw,str) or not _araw.strip():
                logger.warning("Augment select: no usable text block in response")
                self._publish_augments(vs,cs,[_fc(c) for c in ch])
                return
            raw=re.sub(r"\*{1,3}(.*?)\*{1,3}",r"\1",_araw)
            tk=_xf(raw,"Take"); why=_xf(raw,"Why"); plan=_xf(raw,"Gameplan")
            if not tk:
                # S144-T-3261: the first card used to be shown as the pick.
                logger.warning("Augment select: no Take line in the reply")
            self._publish_augments(vs,cs,[_fc(c) for c in ch],(tk,why,plan) if tk else ())
        except Exception as e:  # noqa: BLE001
            logger.error("Augment select: %s", _safe_err(e))
            self._publish_augments(vs,cs,[_fc(c) for c in ch])

    def _publish_augments(self, vs: dict, cs: dict, choices: list,
                          advice: tuple = ()) -> None:
        """Publish the augment screen: (take, why, plan), or () for a failed call.

        S144-T-3260: carries the round it belongs to and empties _last_write,
        so the next analysis always replaces it, even with repeated advice.
        """
        take, why, plan = advice or ("", "", "")
        with _DATA_FILE_LOCK:  # RM-301: serialize the read-modify-write
            out = _load(self._data_file)
            out.update({"stage_round": cs.get("stage_round", ""),
                        "level": vs.get("level") or cs.get("level"),
                        "hp": _coerce_hp(vs.get("hp")),
                        "augment_select": True, "augment_choices": choices,
                        "aug_take": take, "aug_why": why, "aug_plan": plan,
                        "degraded": not advice,
                        "degraded_message": "" if advice else _DEGRADED_TEXT})
            landed = self._publish_locked(out)
        self._last_write = {}
        if landed:
            logger.info("Augment select written")

    def _write(self,vs,f,cs):
        out={"mode":"tft_live","stage_round":cs.get("stage_round",""),"level":vs.get("level") or cs.get("level"),"hp":vs.get("hp"),
            "board_units":vs.get("board_units") or [],"bench_units":vs.get("bench_units") or [],
            "shop_units":vs.get("shop_units") or [],"traits_active":vs.get("traits_active") or [],
            "augments":vs.get("augments") or [],"last_round_result":vs.get("last_round_result"),"augment_select":False,
            "comp":f.get("comp",""),"build":f.get("build",""),"buy":f.get("buy",""),"sell":f.get("sell",""),
            "keep":f.get("keep",""),"augment_play":f.get("augmentplay",""),"loss":f.get("loss",""),
            "unit_placement":f.get("unitplacement",""),"unit_swap":f.get("unitswap","")}
        # Pre-write: RM-303 - ONE sanitizer over all three unit lists (it used
        # to run on shop_units only, so a trait read as a champion was scrubbed
        # from the shop and published on the board / bench), and hp is
        # coerced to a number BEFORE the clamp (a string "999" bypassed it).
        for _k in ("board_units", "bench_units", "shop_units"):
            out[_k] = _sanitize_units(out.get(_k))
        out["hp"] = _coerce_hp(out.get("hp"))
        # Fix false "empty board" in loss when board_units has entries
        _bu = out.get("board_units", [])
        _loss = out.get("loss", "") or ""
        if _bu and len(_bu) > 0 and any(_loss.lower().count(w) for w in ["zero board","no units","empty board","no board","critical deficit"]):
            if all(str(u) == "unknown" for u in _bu):
                out["loss"] = "board active - units unidentified"
            else:
                out["loss"] = "N/A"
        # LANE 8 CYCLE 43: this gate compared only the six ADVICE keys, so a
        # round whose advice happened to repeat published NOTHING - and
        # stage_round / hp / level / board_units stayed frozen at the previous
        # round's values for all seven polling readers, including
        # ops/rc_state_validator.py which range-checks exactly those fields.
        # Comparing the whole payload fixes that. Be honest about the cost:
        # suppression now fires only on a byte-identical payload, which is
        # rare because shop_units turns over on every reroll - so this writes
        # more often than the old gate did. That is the correct trade for a
        # file seven readers treat as current state, and the write is atomic
        # and small, but it is a real change in write frequency, not a
        # like-for-like preservation of the old behaviour.
        out["degraded"]=False; out["degraded_message"]=""
        if out!=self._last_write:
            sent=dict(out)
            # RM-301: module _write is itself a read-modify-write (augment
            # persistence), so it runs under the file lock too.
            with _DATA_FILE_LOCK:
                landed=self._publish_locked(out)
            # S144-T-3258: only a write that landed may suppress the next one.
            self._last_write=sent if landed else {}
            if landed: logger.debug("Live analysis written")

def _fmt(lst):
    if not lst: return "none"
    return ", ".join(str(x) for x in lst if x and x!="empty") or "none"


# S144-R-98. Prompt joins only: the same lists are published to the data file the
# panel renders, which keeps the raw names. clean_iter, not clean, because the
# entries are joined, so a phrase split across two of them would pass. Empty
# slots go first: dropped after the check, they would bring two halves closer.
def _fmt_names(names: object) -> str:
    held = (n for n in names or [] if n and n != "empty")
    return _fmt(_psan_clean_iter(held, max_len=64))
def _parse_analysis(text):
    f={}; text=re.sub(r"\*{1,3}(.*?)\*{1,3}",r"\1",text); text=re.sub(r"^#+\s*","",text,flags=re.MULTILINE)
    for line in text.strip().splitlines():
        s=line.strip()
        if not s: continue
        for k in ["Comp","Build","Buy","Sell","Keep","AugmentPlay","Loss","UnitPlacement","UnitSwap"]:
            if s.lower().startswith(k.lower()+":"):
                v=re.sub(r"\*{1,3}(.*?)\*{1,3}",r"\1",s[len(k)+1:].strip())
                f[k.lower().replace(" ","")]=v[:200]; break
    return f
def _xf(text,key):
    for line in text.strip().splitlines():
        s=line.strip()
        if s.lower().startswith(key.lower()+":"): return s[len(key)+1:].strip()
    return ""
def _load(path):
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict): return data
    except Exception: pass  # noqa: BLE001
    return {"mode":"tft_live"}
def _write(path, data):
    """Write data to path; True when it landed."""
    try:
        # Augment persistence: if current scan has no augments but file already has
        # accumulated augments from this game, preserve them.
        # Reset when stage drops (new game detected).
        if not data.get("augments") and path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
                prev_augs = existing.get("augments") or []
                if prev_augs:
                    # Detect new game by stage comparison - reset if stage regressed to <=2
                    prev_sr = str(existing.get("stage_round", ""))
                    curr_sr = str(data.get("stage_round", ""))
                    prev_stage = int(prev_sr.split("-", 1)[0]) if "-" in prev_sr else 0
                    curr_stage = int(curr_sr.split("-", 1)[0]) if "-" in curr_sr else 0
                    if curr_stage >= prev_stage or prev_stage <= 2:
                        data["augments"] = prev_augs
            except Exception:  # noqa: BLE001
                pass
        # LANE 8 CYCLE 43 - RM-261 enumerated site. This derived the scratch
        # name from the DESTINATION, and core/feature_policy.py:_write_json
        # writes the SAME file the SAME way, so both writers opened
        # data/tft_live_data.tmp: the torn-destination defect lane 8 cycle 24
        # measured and fixed in core/polled_json.py. atomic_write_json gives a
        # per-writer <name>.<pid>.<token>.tmp, retries WinError 5 against a
        # polling reader, and never orphans the scratch file.
        atomic_write_json(path, data)
    except Exception as e:  # noqa: BLE001
        logger.error("Write failed: %s", _safe_err(e))
        return False
    return True
