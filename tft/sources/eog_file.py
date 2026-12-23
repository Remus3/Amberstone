"""tft/sources/eog_file.py - the per-round TFTEoGStats.json source (slice TFT-02).

docs/TFT_PROGRAM.md section 0 item 2: the standalone TFT client rewrites
`%LOCALAPPDATA%/TFT/Saved/Logs/TFTEoGStats.json` as each combat starts, and
again in that combat whenever a player is eliminated (RM-2241: measured on the
71 rewrites of two recorded games; the start rewrites carry the stamp of the
log's PlanningDeparture line within 0.2 s, the elimination ones follow 25-40 s
later). A carousel gets no rewrite of its own. Each rewrite carries, for all 8 players, `health`, `ffaStanding` and
`boardPieces` ({championName, starLevel, itemNames, price}) - the section 1.4 source for rows 2, 7, 8, 12 and the opponent boards
of row 16, src `eog_file`, conf 1.0 (section 1.1).

Reuse (slice row: "import tft/tft_standalone.py helpers rather than
re-implement them"): the path seam `eog_stats_path` (env `RC_TFT_EOG_PATH`),
the fresh / torn / non-TFT read `read_eog` and its window `EOG_MAX_AGE_S`
come from the P0 module; `tft.tft_set.parse_set_id` turns "TFTSet18" into 18.

Three layers, each fail-soft (a bad file reads as "nothing new", never an
exception into a poll loop; one bad field drops that field, never the
snapshot; the first failure of each kind and stage logs at WARNING, its
repeats at DEBUG):

  * `parse_eog(doc, salt=...)` - pure: one decoded file -> `EogSnapshot`. Keys
    are read by ALLOWLIST (DOC_FIELDS, STATS_FIELDS, PLAYER_FIELDS,
    PIECE_FIELDS). Identity fields (IDENTITY_KEYS) are read only to derive the
    section 1.2 `player_key` HMAC in memory (KEY_BASIS_FIELDS: the PUUID, or
    when it is absent or all zeros the Riot id, then the summoner name, then a
    per-game slot; an identity string that does not encode as UTF-8 - a lone
    surrogate json.loads let through - is skipped as absent), and are never
    copied. Unit and item ids must have the game api shape (DA_18_Yorick,
    DA_GiantSlayer, TFT_Item_...); anything else is dropped from that one
    unit or list. A number outside SQLite's signed 64-bit INTEGER reads as
    absent (the store's writer would raise OverflowError on it). Alive or dead
    is `tft.local_player.player_status`'s rule: the start-of-game placeholder
    (health -1 / ffaStanding -1 for everyone) is unknown (S144-T-3217).
  * LOCAL PLAYER: only from the injected `local_player_id` - the LCU summoner
    id (an int, int-valued float or ASCII digit string, read through
    `tft.local_player.real_id`, matched against a row's `playerId`) or a PUUID
    (matched against `PUUID`); a callable returning either is resolved on every
    poll. Exactly one matching row is the local player; no id, no match, two
    matches or a failing callable = unknown (`local_key` None, `is_local` None),
    never a guess and never carried from another rewrite. `isInteractable` is
    NOT read: it does not mark the local player in a human lobby (s135 verifier:
    8/8 in every end-of-game copy; mid-match the first interactable row was the
    8th-place player - bug N13). The id is compared in memory, never copied.
  * `EogFileSource` - stats the file each poll and emits a snapshot only for a
    NEW rewrite: identical content is skipped, a changed game length opens the
    next rewrite index, a changed game id restarts it.
  * `EogIngest` - writes snapshots into the TFT-01 round store: the match row
    (found by game_id, else created with a deterministic match_id; a file
    without a usable gameId is named by its lobby's player keys, so two such
    games never share a match and a restart resumes its own), player rows
    (slot 1 = local when known, eliminated_round_seq, and final_standing once
    the player is out or the only one left: before that the rank in the file is
    the live one, S144-R-83), per round all-8
    `player_round` (hp clamped at 0; overkill stays in the raw obs), the board
    `unit_obs` (phase planning_end, zone board), the local `hp_start`
    envelope, one `eog.player` obs per player (raw values), one `eog.round` obs
    and one `eog_rewrite` event. `round_seq` = the match's count of combat
    starts, so a restarted process resumes the same match without duplicating a
    round. An elimination rewrite is the end of the round already open: it
    marks who is out (its event carries at = "elimination") and leaves the
    round's opening HP and boards alone.
    NOT recorded: a lobby the known local id is not in (a spectated game), a
    finished game that has no stored match (its rounds were not seen), a
    rewrite older than the round already open, and one after the game is over.
    A rewrite the store refuses (S144-T-3218), or whose stored match cannot be
    looked up or read back (S144-T-3219, S144-T-3220), waits in `waiting` and
    is tried again on the next poll; it is given up once a newer game's
    rewrite arrives.
    `finish()` closes the match row once the game is over for the local player;
    a match left open is closed when the next game starts.
    `locate(ts)` maps a timestamp to (match_id, round_seq) for the TFT.log
    source, with the combat ends `note_event` was given.

Log lines name a rule or a count, never a value (section 1.2).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import re
import time
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass, replace
from typing import Callable, Optional

from tft import tft_set
from tft import tft_standalone as p0
from tft.local_player import ALIVE, player_status, real_id
from tft.rounds.capture import COMBAT_MAX_S, COMBAT_START, ENDED_BEFORE_S, ROUND_MAX_S
from tft.rounds.store import Env, RoundStore, StoreReadError, player_key

_log = logging.getLogger(__name__)
# (stage, exception type) pairs already logged at WARNING by this process
_WARNED: set = set()


def _fail(stage: str, exc: BaseException) -> None:
    """Log one fail-soft branch: the first (stage, type) pair at WARNING, its
    repeats at DEBUG. The type name only, never the message (it can carry a
    value from the file)."""
    key = (stage, type(exc).__name__)
    level = logging.DEBUG if key in _WARNED else logging.WARNING
    _WARNED.add(key)
    _log.log(level, "tft eog: %s failed (%s)", stage, key[1])

SRC = "eog_file"
CONF = 1.0  # section 1.1: 1.0 when the snapshot parsed and is for this round
PHASE = "planning_end"  # the board as its combat starts
PHASE_END = "combat"  # an elimination rewrite
AT_ELIMINATION = "elimination"  # eog_rewrite payload "at": the round's end
EXTRACTOR_VERSION = "tft02-eog/1"
MAX_EOG_BYTES = 1 << 20  # the live file is ~11 KB; a 1 MB cap bounds the read
MATCH_ID_PREFIX = "tft-"
OBS_PLAYER = "eog.player"
OBS_ROUND = "eog.round"
# A rewrite that first shows a player out is the elimination itself, or the next
# combat start when RC missed that one. Measured: an elimination lands 25-40 s
# into its combat and none ran past 51 s; the next start comes 38 s or more after
# the last one. Between the two bounds only the log tells them apart.
ROUND_MIN_S = 38
# The log names both: a start rewrite has a PlanningDeparture line within 0.2 s
# and comes 17 s or more after the combat end, an elimination within 0.5 s of it.
START_NEAR_S = 1.0
# locate(): the log line of a combat start is stamped up to this before the file
REWRITE_LAG_S = 0.4
# the log phases that end a round (DraftDeparture: the opening carousel)
_ROUND_END_PHASES = frozenset({"CombatDeparture", "CombatCeremony", "DraftDeparture"})
# locate(): a log stamp more than this after the latest rewrite is not this
# match's (a round is ~30-75 s, the carousel a little longer)
ROUND_GAP_MAX_S = 180.0
# locate(): stamps this long before the estimated game start are not this match's
MATCH_START_SLACK_S = 120.0
# rewrites kept for a store that refuses them; a match has about 40
MAX_WAITING = 64
MATCH_FLUSH_S = 2.0  # bound on the wait for a new match row to be stored
MAX_LOG_STAMPS = 512  # of one phase; one log can span several games
# SQLite INTEGER is signed 64-bit; a larger Python int passes the store's
# validators and then raises OverflowError in its writer thread
_I64_MAX = (1 << 63) - 1

# -- the key allowlist (the identity guard in tests/test_tft_sources_eog_file.py
# enumerates every key of the file against these sets) -------------------------
DOC_FIELDS = frozenset({"gameId", "gameMode", "queueId", "statsBlock"})
STATS_FIELDS = frozenset({"gameLengthSeconds", "setCoreName", "players"})
PLAYER_FIELDS = frozenset({"health", "ffaStanding", "boardPieces", "augments"})
PIECE_FIELDS = frozenset({"championName", "starLevel", "itemNames", "price"})
# identity: read in memory for the HMAC key at most (KEY_BASIS_FIELDS), never copied
KEY_BASIS_FIELDS = ("PUUID", "riotIdGameName", "riotIdTagLine", "summonerName")
# identity compared in memory with the injected local_player_id, never copied
LOCAL_MATCH_FIELDS = ("playerId", "PUUID")
IDENTITY_KEYS = frozenset({
    "PUUID", "puuid", "riotIdGameName", "riotIdTagLine", "gameName", "tagLine",
    "summonerName", "summonerId", "accountId", "playerId",
    "companionContentId", "companionName", "companionSkinId", "summonerIconID",
})
# never read: cosmetics, event-mode blobs, the Double Up team id
# isInteractable: NOT a local-player signal (bug N13), so it is never read
IGNORED_KEYS = frozenset({"isInteractable", "isRanked", "queueType", "customAugmentContainer",
                          "eventPVEData",
                          "eventSkillDeltas", "partnerGroupId", "playbookItemId",
                          "endOfGameAlias"})

_API = re.compile(r"(?:DA|TFT[0-9]*)_[A-Za-z0-9_]{1,60}")
_SET_CORE = re.compile(r"[A-Za-z0-9_]{1,64}")
_ZERO_ID = re.compile(r"[0\-]*")


@dataclass(frozen=True)
class EogUnit:
    champion_api: str
    star: Optional[int]
    items: tuple
    cost: Optional[int]


@dataclass(frozen=True)
class EogPlayer:
    player_key: str
    index: int  # position in the file's players list (stable within a match)
    hp_raw: Optional[int]  # as written: eliminated players carry negative overkill
    hp: Optional[int]  # hit points, clamped at 0; None while not known
    alive: Optional[bool]  # None while not known (the start-of-game placeholder)
    standing: Optional[int]  # ffaStanding 1-8: the live rank by HP, final once out
    board: tuple  # EogUnit
    augments: tuple  # api names; measured empty although augments were taken
    is_local: Optional[bool] = None  # None = the local player is not known


@dataclass(frozen=True)
class EogSnapshot:
    game_id: Optional[int]  # memory / match table only: never in an obs or event
    queue_id: Optional[int]
    set_core_name: Optional[str]
    set_id: Optional[int]
    game_length_s: Optional[int]
    mtime: Optional[float]
    players: tuple  # EogPlayer
    local_key: Optional[str] = None
    rewrite_index: Optional[int] = None  # set by EogFileSource (1-based per game)
    fingerprint: str = ""
    local_absent: bool = False  # the local id is known and is not in this lobby


@dataclass(frozen=True)
class Written:
    match_id: str
    round_seq: int
    snapshot: EogSnapshot


# ---------------------------------------------------------------- parse


def _as_int(v, lo=None, hi=None) -> Optional[int]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, float):
        if math.isnan(v) or v in (float("inf"), float("-inf")) or v != int(v):
            return None
        v = int(v)
    if not -_I64_MAX - 1 <= v <= _I64_MAX:
        return None
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        return None
    return v


def _api(v) -> Optional[str]:
    return v if isinstance(v, str) and len(v) <= 64 and _API.fullmatch(v) else None


def _api_list(v) -> tuple:
    return tuple(x for x in (v if isinstance(v, list) else ()) if _api(x))


def _text(v) -> Optional[str]:
    r"""A stripped, non-empty string that encodes as UTF-8, else None.
    json.loads lets a lone surrogate ("\ud800") through, and the HMAC key
    raises UnicodeEncodeError on it."""
    if not isinstance(v, str):
        return None
    s = v.strip()
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return s or None


def _identity(p: dict) -> Optional[str]:
    """The section 1.2 identity, bare (so a key derived here equals one derived
    from the same identity anywhere else): the PUUID, else the Riot id
    (name#tag), else the summoner name. An all-zero PUUID counts as absent,
    and so does a string that does not encode (see `_text`)."""
    puuid = _text(p.get("PUUID"))
    if puuid and not _ZERO_ID.fullmatch(puuid):
        return puuid
    name = _text(p.get("riotIdGameName"))
    if name:
        tag = _text(p.get("riotIdTagLine"))
        return f"{name}#{tag}" if tag else name
    return _text(p.get("summonerName"))


def _player_keys(rows, salt, game_id) -> list:
    out, used = [], set()
    for i, p in enumerate(rows):
        basis = _identity(p) or f"tft-eog-slot:{game_id or 0}:{i}"
        key = player_key(basis, salt)
        if key in used:  # two rows with one identity: keep both, distinctly
            key = player_key(f"{basis}:{i}", salt)
        used.add(key)
        out.append(key)
    return out


def _board(pieces) -> tuple:
    out = []
    for pc in pieces if isinstance(pieces, list) else ():
        if not isinstance(pc, dict):
            continue
        api = _api(pc.get("championName"))
        if api is None:
            continue
        out.append(EogUnit(api, _as_int(pc.get("starLevel"), 1, 4),
                           _api_list(pc.get("itemNames")), _as_int(pc.get("price"), 0, 10)))
    return tuple(out)


def _fingerprint(game_id, length, players) -> str:
    body = json.dumps([game_id, length, [
        [p.player_key, p.hp_raw, p.standing, list(p.augments),
         [[u.champion_api, u.star, list(u.items), u.cost] for u in p.board]]
        for p in players]], separators=(",", ":"))
    return hashlib.sha256(body.encode("ascii", "replace")).hexdigest()[:16]


def _with_local(snap: EogSnapshot, local: Optional[str]) -> EogSnapshot:
    players = tuple(replace(p, is_local=None if local is None else p.player_key == local)
                    for p in snap.players)
    return replace(snap, players=players, local_key=local)


def _local_id(v) -> Optional[tuple]:
    """("player_id", int) | ("puuid", str) | None for an injected local id.
    An id goes through `real_id` (positive int, int-valued float or ASCII
    digit string of at most 32 digits); any other digit string - a
    superscript, a non-ASCII digit, past int()'s 4300-digit limit - is no id,
    never a PUUID and never a raise."""
    if isinstance(v, str):
        s = v.strip()
        if not s or _ZERO_ID.fullmatch(s):
            return None
        if not s.isdigit():
            return ("puuid", s)
    n = real_id(v)
    return ("player_id", n) if n else None


def _local_index(rows, local_player_id) -> Optional[int]:
    """The index of the ONE row the injected id names, else None."""
    want = _local_id(local_player_id)
    if want is None:
        return None
    kind, val = want
    hits = []
    for i, p in enumerate(rows):
        if kind == "player_id":
            got = real_id(p.get("playerId"))  # junk = 0, never equal to a real id
        else:
            got = p.get("PUUID").strip() if isinstance(p.get("PUUID"), str) else None
        if got == val:
            hits.append(i)
    return hits[0] if len(hits) == 1 else None


def _local_absent(rows: list, local_player_id: object) -> bool:
    """Tell whether a known local id names nobody although the rows carry ids of its kind."""
    # zeroed ids cannot be compared, so they never say absent
    want = _local_id(local_player_id)
    if want is None:
        return False
    kind, val = want
    if kind == "player_id":
        ids = [real_id(p.get("playerId")) for p in rows]
    else:
        ids = [s for s in (_text(p.get("PUUID")) for p in rows) if s and not _ZERO_ID.fullmatch(s)]
    return any(ids) and val not in ids


def parse_eog(doc, *, salt: bytes, mtime: Optional[float] = None,
              local_player_id=None) -> Optional[EogSnapshot]:
    """One decoded TFTEoGStats.json -> EogSnapshot, or None when it is not a
    TFT stats document. `local_player_id` (summoner id / playerId or PUUID)
    names the local player; without a single matching row it stays unknown.
    Never raises."""
    try:
        return _parse(doc, salt, mtime, local_player_id)
    except Exception as exc:  # noqa: BLE001 - a malformed file never reaches a poll loop
        _fail("parse", exc)
        return None


def _parse(doc, salt, mtime, local_player_id) -> Optional[EogSnapshot]:
    if not isinstance(doc, dict) or "TFT" not in str(doc.get("gameMode") or ""):
        return None
    sb = doc.get("statsBlock")
    if not isinstance(sb, dict) or not isinstance(sb.get("players"), list):
        return None
    rows = [p for p in sb["players"] if isinstance(p, dict)]
    if not rows:
        return None
    game_id = _as_int(doc.get("gameId"), lo=1)
    keys = _player_keys(rows, salt, game_id)
    players = []
    for i, (p, key) in enumerate(zip(rows, keys)):
        hp_raw = _as_int(p.get("health"))
        status = None if hp_raw is None else player_status(p)
        players.append(EogPlayer(
            player_key=key, index=i, hp_raw=hp_raw,
            hp=None if status is None else max(hp_raw, 0),
            alive=None if status is None else status == ALIVE,
            standing=_as_int(p.get("ffaStanding"), 1, 8),
            board=_board(p.get("boardPieces")), augments=_api_list(p.get("augments"))))
    core = sb.get("setCoreName")
    core = core if isinstance(core, str) and _SET_CORE.fullmatch(core) else None
    length = _as_int(sb.get("gameLengthSeconds"), lo=0)
    li = _local_index(rows, local_player_id)
    snap = EogSnapshot(
        game_id=game_id, queue_id=_as_int(doc.get("queueId"), lo=0), set_core_name=core,
        set_id=tft_set.parse_set_id(core) if core else None, game_length_s=length,
        mtime=None if mtime is None else float(mtime), players=tuple(players),
        fingerprint=_fingerprint(game_id, length, players),
        local_absent=_local_absent(rows, local_player_id))
    return _with_local(snap, None if li is None else players[li].player_key)


# ---------------------------------------------------------------- the file source


class EogFileSource:
    """Polls the per-round file and emits each NEW rewrite once.

    Every poll is one stat; the file is read (through the P0 `read_eog`) only
    when its (mtime, size) changed and it is at most `max_bytes`."""

    def __init__(self, *, salt: bytes, local_player_id=None,
                 clock: Callable[[], float] = time.time,
                 max_age_s: float = p0.EOG_MAX_AGE_S, max_bytes: int = MAX_EOG_BYTES):
        self.salt = bytes(salt)
        # int | str | Callable[[], int | str | None] | None - see the module docstring
        self.local_player_id = local_player_id
        self.clock = clock
        self.max_age_s = max_age_s
        self.max_bytes = max_bytes
        self._sig = None
        self._game = None
        self._index = 0
        self._length = None
        self._fp = None
        self.stats = {"polls": 0, "snapshots": 0, "unchanged": 0, "stale_or_torn": 0,
                      "unparsed": 0, "oversize": 0, "errors": 0}

    def poll(self) -> Optional[EogSnapshot]:
        try:
            return self._poll()
        except Exception as exc:  # noqa: BLE001 - fail-soft: never into the poll loop
            self.stats["errors"] += 1
            _fail("poll", exc)
            return None

    def _poll(self) -> Optional[EogSnapshot]:
        self.stats["polls"] += 1
        try:
            st = p0.eog_stats_path().stat()
        except OSError:
            return None
        sig = (st.st_mtime_ns, st.st_size)
        if sig == self._sig:
            self.stats["unchanged"] += 1
            return None
        if st.st_size > self.max_bytes:
            self._sig = sig
            self.stats["oversize"] += 1
            _log.warning("tft eog: stats file above the %d byte cap; not read", self.max_bytes)
            return None
        doc = p0.read_eog(now=self.clock(), max_age_s=self.max_age_s)
        if doc is None:  # stale, torn mid-write, or not TFT: retried on the next poll
            self.stats["stale_or_torn"] += 1
            return None
        self._sig = sig
        snap = parse_eog(doc, salt=self.salt, mtime=doc.get("_mtime") or st.st_mtime,
                         local_player_id=self._resolve_local_id())
        if snap is None:
            self.stats["unparsed"] += 1
            return None
        return self._sequence(snap)

    def _resolve_local_id(self):
        v = self.local_player_id
        if not callable(v):
            return v
        try:
            return v()
        except Exception as exc:  # noqa: BLE001 - a failing helper = local unknown
            _fail("local id helper", exc)
            return None

    def _sequence(self, snap: EogSnapshot) -> Optional[EogSnapshot]:
        if snap.game_id != self._game or self._index == 0:
            self._game, self._index, self._length, self._fp = snap.game_id, 0, None, None
        if (snap.fingerprint, snap.local_key) == self._fp:
            self.stats["unchanged"] += 1
            return None
        if self._index == 0 or snap.game_length_s != self._length:
            self._index += 1
        self._length, self._fp = snap.game_length_s, (snap.fingerprint, snap.local_key)
        self.stats["snapshots"] += 1
        return replace(snap, rewrite_index=self._index)


# ---------------------------------------------------------------- into the round store


def match_id_for(game_id, salt: bytes) -> str:
    """The deterministic, non-reversible match_id of a game first seen by the
    EoG source (a restart reopens the same row)."""
    digest = hmac.new(bytes(salt), f"tft-eog-match:{int(game_id)}".encode("ascii"), hashlib.sha256)
    return MATCH_ID_PREFIX + digest.hexdigest()[:16]


def _match_id_without_game(keys, salt: bytes) -> str:
    digest = hmac.new(bytes(salt), ("tft-eog-match-keys:" + ",".join(sorted(keys))).encode("ascii"),
                      hashlib.sha256)
    return MATCH_ID_PREFIX + digest.hexdigest()[:16]


class _Match:
    def __init__(self, match_id, game_id, start):
        self.match_id = match_id
        self.game_id = game_id
        self.start = start
        self.by_length = {}  # game_length_s -> round_seq
        self.opened_at = {}  # round_seq -> game_length_s of its combat start
        self.end_lengths = set()  # game_length_s of the elimination rewrites
        self.first_ts = {}  # round_seq -> first rewrite mtime (combat start)
        self.fps = {}  # game_length_s -> fingerprint written by THIS process
        self.top = 0
        self.eliminated = set()  # player keys whose elimination is stored
        self.out_at = {}  # player_key -> the round it was first seen eliminated in
        self.last: EogSnapshot | None = None  # the last one written by THIS process

    def times(self):
        return sorted((t, s) for s, t in self.first_ts.items() if t is not None)

    def resume(self, doc: dict) -> None:
        """Seed a match a previous process opened: its rewrite rounds (from the
        eog_rewrite events) and the players already marked eliminated."""
        for r in doc.get("rounds") or []:
            for e in r.get("events") or []:
                if e.get("kind") == "eog_rewrite" and e.get("src") == SRC:
                    self._resume_rewrite(r["round_seq"], e)
        for p in doc.get("players") or []:
            if p.get("eliminated_round_seq") is not None:
                self.eliminated.add(p["player_key"])

    def _resume_rewrite(self, seq: int, event: dict) -> None:
        payload = event.get("payload") or {}
        length = payload.get("game_length_s")
        self.by_length.setdefault(length, seq)
        self.top = max(self.top, seq)
        if payload.get("at") == AT_ELIMINATION:
            self.end_lengths.add(length)
            return
        self.opened_at.setdefault(seq, length)
        ts = event.get("ts")
        if ts is not None and (self.first_ts.get(seq) is None or ts < self.first_ts[seq]):
            self.first_ts[seq] = ts

    def may_end_round(self, snap: EogSnapshot) -> bool:
        """Tell whether this unseen rewrite can be an elimination in the open round's combat."""
        # The client writes one at every elimination, so a combat start never
        # shows a player out for the first time - unless that one was missed.
        opened, length = self.opened_at.get(self.top), snap.game_length_s
        if opened is None or length is None or not 0 < length - opened <= COMBAT_MAX_S:
            return False
        return any(p.alive is False and p.player_key not in self.eliminated
                   and p.player_key not in self.out_at for p in snap.players)

    def out_round(self, seq: int, snap: EogSnapshot, *, ending: bool) -> int:
        """Name the round a player first seen out in this rewrite went out in."""
        # a combat start shows who fell in the combat before it
        before, length = self.opened_at.get(seq - 1), snap.game_length_s
        if ending or before is None or length is None or length - before > ROUND_MAX_S:
            return seq
        return seq - 1

    def is_past(self, snap: EogSnapshot) -> bool:
        """Tell whether an unseen rewrite cannot be this match's next round."""
        opened, length = self.opened_at.get(self.top), snap.game_length_s
        if opened is not None and length is not None and length < opened:
            return True
        out = len(self.eliminated | self.out_at.keys())
        return bool(self.top) and out >= len(snap.players) - 1 > 0


def _placed(snap: EogSnapshot) -> set:
    """Collect the players whose standing can no longer change."""
    # everyone eliminated, and the one left when all the others are
    out = {p.player_key for p in snap.players if p.alive is False}
    left = [p for p in snap.players if p.alive is not False]
    if out and len(left) == 1 and left[0].alive:
        out.add(left[0].player_key)
    return {p.player_key for p in snap.players if p.player_key in out and p.standing is not None}


def _is_stamp(ts: object) -> bool:
    return not isinstance(ts, bool) and isinstance(ts, (int, float)) and math.isfinite(ts)


def _is_over(snap: EogSnapshot) -> bool:
    """Tell whether the game is decided: at most one player is not known to be out."""
    return len(snap.players) > 1 and sum(p.alive is not False for p in snap.players) <= 1


def _over_for_local(snap: EogSnapshot) -> bool:
    return _is_over(snap) or any(p.is_local and p.alive is False for p in snap.players)


# the store did not take a rewrite, so nothing of it counts as written
class _RefusedError(Exception):
    pass


# why a rewrite is not recorded (stats keys)
NOT_LOCAL = "not_local"  # the known local player is not in this lobby
NOT_ACCEPTED = "not_accepted"  # the caller refused it
FINISHED_UNSEEN = "finished_unseen"  # over, and no match of it is stored
OUT_OF_ORDER = "out_of_order"  # older than the open round, or after the end


# whether a rewrite starts a round must wait for the log
class _WaitForLogError(Exception):
    pass


# a rewrite that is not to be recorded (one of the keys above is the argument)
class _NotOursError(Exception):
    pass


class EogIngest:
    """Writes EoG snapshots into the round store (see the module docstring)."""

    def __init__(self, store: RoundStore, *, salt: bytes, source: Optional[EogFileSource] = None,
                 local_player_id=None, extractor_version: str = EXTRACTOR_VERSION):
        """`local_player_id` configures the default source; a passed `source`
        carries its own."""
        self.store = store
        self.salt = bytes(salt)
        self.source = source if source is not None else EogFileSource(
            salt=self.salt, local_player_id=local_player_id)
        self.extractor_version = extractor_version
        # set by a caller that can refuse a rewrite before it is written
        self.accept: Callable[[EogSnapshot], bool] | None = None
        self._m: Optional[_Match] = None
        self._round_ends: deque = deque(maxlen=MAX_LOG_STAMPS)  # log stamps
        self._combat_starts: deque = deque(maxlen=MAX_LOG_STAMPS)
        # every log line up to this time was given to `note_event`; None = there
        # is no log to wait for (set by the caller that reads it)
        self.log_read_to: float | None = None
        self.waiting: deque = deque(maxlen=MAX_WAITING)  # oldest first
        self.stats = {"rounds": 0, "updates": 0, "match_dropped": 0, "refused": 0,
                      "errors": 0, "eliminations": 0, NOT_LOCAL: 0, NOT_ACCEPTED: 0,
                      FINISHED_UNSEEN: 0, OUT_OF_ORDER: 0}

    @property
    def match_id(self) -> Optional[str]:
        return self._m.match_id if self._m else None

    @property
    def newest(self) -> tuple[int, float | None]:
        """The newest round of the match and when its combat began; (0, None) before one."""
        return (self._m.top, self._m.first_ts.get(self._m.top)) if self._m else (0, None)

    def poll(self) -> Optional[Written]:
        # Writes what is waiting, then the new rewrite; returns the last one written.
        self.collect()
        return self.write_waiting()

    def collect(self) -> None:
        """Take a new rewrite off the file into `waiting`; touches no store."""
        snap = self.source.poll()
        if snap is not None:
            self.waiting.append(snap)

    def rewind(self, snaps: list) -> None:
        """Queue rewrites whose rows were lost inside the store again."""
        # the match is read back before they are written, so rows that landed stay
        self._m = None
        self.waiting = deque([*snaps, *self.waiting], maxlen=MAX_WAITING)

    def write_waiting(self) -> Written | None:
        """Write what is waiting, oldest first; returns the last one written."""
        # The source offers a rewrite once, so one the store refuses waits
        # here, in order, or every later round is numbered one too low.
        out = None
        while self.waiting:
            head = self.waiting[0]
            try:
                out = self._guarded(head) or out
            except _WaitForLogError:
                break
            except _RefusedError:
                if head.game_id == self.waiting[-1].game_id:
                    break
            self.waiting.popleft()
        return out

    def ingest(self, snap: EogSnapshot) -> Optional[Written]:
        """Write one snapshot; returns where it landed, or None (never raises)."""
        try:
            return self._guarded(snap)
        except (_RefusedError, _WaitForLogError):
            return None

    def _guarded(self, snap: EogSnapshot) -> Optional[Written]:
        # ingest(), except that a store refusal raises
        try:
            return self._ingest(snap)
        except _RefusedError:
            self.stats["refused"] += 1
            raise
        except _WaitForLogError:
            raise
        except _NotOursError as why:
            self.stats[why.args[0]] += 1
            return None
        except Exception as exc:  # noqa: BLE001 - fail-soft
            self.stats["errors"] += 1
            _fail("ingest", exc)
            return None

    # -- match / round bookkeeping

    def _match_for(self, snap: EogSnapshot) -> _Match:
        if snap.game_id is not None:
            mid = match_id_for(snap.game_id, self.salt)
        else:
            # no usable gameId: the lobby's player keys name the match, so two
            # such games never share one (None == None) and a restart finds it
            mid = _match_id_without_game([p.player_key for p in snap.players], self.salt)
        cur = self._m
        if cur is not None and cur.game_id == snap.game_id and (
                snap.game_id is not None or cur.match_id == mid):
            return cur
        start = snap.mtime
        if snap.mtime is not None and snap.game_length_s is not None:
            start = snap.mtime - snap.game_length_s
        existing = self._stored_match(snap, mid)
        if existing is None:
            m = self._begin(snap, mid, start)
        else:
            m = _Match(existing["match_id"], snap.game_id, existing.get("started_at") or start)
            doc = self.store.get_match(m.match_id)
            if doc is None:  # the row was just listed, so this read failed
                raise _RefusedError
            m.resume(doc)
        if not m.top:
            self._close_older(m.match_id, start)
        self._m = m
        return m

    def _stored_match(self, snap: EogSnapshot, mid: str) -> dict | None:
        # The game's match row, or None; a failed read refuses the rewrite.
        try:
            if snap.game_id is not None:
                return next((m for m in self.store.list_matches(strict=True)
                             if m.get("game_id") == snap.game_id), None)
            found = self.store.get_match(mid, rounds=False, strict=True)
        except StoreReadError:  # a failed lookup is not "a new match"
            raise _RefusedError from None
        return found.get("match") if isinstance(found, dict) else None

    def _begin(self, snap: EogSnapshot, mid: str, start: float | None) -> _Match:
        # Stores the row of a match first seen now, and waits until it is there.
        if _over_for_local(snap):  # none of its rounds were seen
            raise _NotOursError(FINISHED_UNSEEN)
        got = self.store.begin_match({
            "match_id": mid, "game_id": snap.game_id, "set_id": snap.set_id,
            "set_core_name": snap.set_core_name, "queue_id": snap.queue_id,
            "started_at": start, "extractor_version": self.extractor_version})
        if got is None:
            self.stats["match_dropped"] += 1
            raise _RefusedError
        # accepted is not stored: rounds written under a match row the database
        # refused would be found by no later lookup
        if not self.store.flush(MATCH_FLUSH_S) or self.store.get_match(got, rounds=False) is None:
            raise _RefusedError
        return _Match(got, snap.game_id, start)

    # -- the end of a match

    def finish(self) -> bool:
        """End the match row once the game is over for the local player; return whether it did."""
        # a game still running (RC is restarting) stays open
        m = self._m
        if m is None or m.last is None or not _over_for_local(m.last):
            return False
        lp = next((p for p in m.last.players if p.is_local), None)
        known = lp is not None and lp.player_key in _placed(m.last)
        return self.store.end_match(m.match_id, Env(lp.standing, CONF, SRC) if known else None,
                                    ended_at=m.last.mtime)

    def _close_older(self, match_id: str, start: float | None) -> None:
        """End every older match still open at its last rewrite: a new game began."""
        # it was abandoned, or its end fell in an RC restart
        self.finish()
        done = self._m.match_id if self._m is not None else None
        for row in self.store.list_matches():
            mid = row["match_id"]
            if (row.get("ended_at") is not None or mid == match_id or not mid.startswith(MATCH_ID_PREFIX)
                    or start is None or (row.get("started_at") or 0.0) >= start):
                continue
            if mid == done and self._m.last is not None:
                self.store.end_match(mid, ended_at=self._m.last.mtime)
                continue
            old = _Match(mid, None, None)
            old.resume(self.store.get_match(mid) or {})
            times = old.times()
            self.store.end_match(mid, ended_at=times[-1][0] if times else row.get("started_at"))

    # -- where a log line belongs

    def note_event(self, ev: object) -> None:
        """Remember the log's combat starts and round ends."""
        if getattr(ev, "kind", None) != "phase":
            return
        phase = ev.payload.get("phase")
        if phase in _ROUND_END_PHASES:
            self._round_ends.append(ev.ts)
        elif phase == COMBAT_START:
            self._combat_starts.append(ev.ts)

    def _log_says_ending(self, opened: float | None, ts: float | None) -> bool | None:
        # Whether the log puts the rewrite at `ts` in the combat begun at
        # `opened`; None = it does not say. Raises while the log is still behind.
        if opened is None or ts is None:
            return None
        if any(abs(t - ts) <= START_NEAR_S for t in self._combat_starts):
            return False
        if any(opened < t < ts - ENDED_BEFORE_S for t in self._round_ends):
            return False
        if self.log_read_to is not None and self.log_read_to < ts:
            raise _WaitForLogError
        # no sign of a new combat: proof only from a log that names this one
        if any(abs(t - opened) <= START_NEAR_S for t in self._combat_starts):
            return True
        if any(ts - ENDED_BEFORE_S <= t <= ts + START_NEAR_S for t in self._round_ends):
            return True
        return None

    def locate(self, ts) -> Optional[tuple]:
        """(match_id, round_seq) for a wall-clock stamp of the current match:
        round_seq = the last combat start at or before ts, or the round after
        it when the log has shown that combat over (its planning belongs to the
        next combat); None before the first one. None when there is no match,
        ts is outside it (a bool, a NaN or an infinity is no stamp), or the
        round it belongs to has not been written yet."""
        m = self._m
        if m is None or not _is_stamp(ts):
            return None
        if m.start is not None and ts < m.start - MATCH_START_SLACK_S:
            return None
        times = m.times()
        if times and ts > times[-1][0] + ROUND_GAP_MAX_S:
            return None
        i = bisect_right([t for t, _ in times], ts + REWRITE_LAG_S)
        if not i:
            return m.match_id, None
        opened, seq = times[i - 1]
        if any(opened < end < ts for end in self._round_ends):
            return (m.match_id, times[i][1]) if i < len(times) else None
        return m.match_id, seq

    # -- writes

    def _ingest(self, snap: EogSnapshot) -> Optional[Written]:
        if snap.local_absent:
            raise _NotOursError(NOT_LOCAL)
        if self.accept is not None and not self.accept(snap):
            raise _NotOursError(NOT_ACCEPTED)
        m = self._match_for(snap)
        length = snap.game_length_s
        seq = m.by_length.get(length)
        fresh = seq is None
        if fresh:
            seq = self._open_rewrite(m, snap)
        else:
            self.stats["updates"] += 1
        # raw evidence once per distinct content this process saw for the
        # rewrite; a resumed one (no fingerprint here) only refreshes the typed rows
        evidence = fresh or m.fps.get(length) not in (None, snap.fingerprint)
        m.fps[length] = snap.fingerprint
        ending = length in m.end_lengths
        self._write(m, seq, snap, ending=ending)
        if evidence:
            self._write_evidence(m.match_id, seq, snap, PHASE_END if ending else PHASE)
        m.last = snap
        if _is_over(snap):
            self.finish()
        return Written(m.match_id, seq, snap)

    def _open_rewrite(self, m: _Match, snap: EogSnapshot) -> int:
        # Stores the event of a rewrite not seen before and returns its round: a
        # new one, or the open one when a player was eliminated in its combat.
        length = snap.game_length_s
        ending, sure = self._is_ending(m, snap)
        if not ending and m.is_past(snap):
            raise _NotOursError(OUT_OF_ORDER)
        # the event first: a restart numbers the rounds from these events, so a
        # rewrite counts only once its own is accepted
        seq = m.top if ending else m.top + 1
        payload = {"rewrite_index": seq, "game_length_s": length}
        if ending:
            payload["at"] = AT_ELIMINATION
            if not sure:
                payload["sure"] = False
        if not self.store.put_event(m.match_id, "eog_rewrite", payload,
                                    ts=snap.mtime, round_seq=seq, src=SRC):
            raise _RefusedError
        m.by_length[length] = seq
        if ending:
            m.end_lengths.add(length)
            self.stats["eliminations"] += 1
        else:
            m.top = seq
            m.opened_at[seq] = length
            m.first_ts[seq] = snap.mtime
            self.stats["rounds"] += 1
        return seq

    def _is_ending(self, m: _Match, snap: EogSnapshot) -> tuple[bool, bool]:
        """Decide whether an unseen rewrite ends the open round; return (ending, sure)."""
        if not m.may_end_round(snap):
            return False, True
        if _is_over(snap):  # nobody is left to start a combat
            return True, True
        said = self._log_says_ending(m.first_ts.get(m.top), snap.mtime)
        if said is not None:
            return said, True
        # Without the log a late one stays open. It is filed as the end, marked
        # unsure: the round then reads as partial, and no round is invented.
        return True, snap.game_length_s - m.opened_at[m.top] < ROUND_MIN_S

    def _write(self, m: _Match, seq: int, snap: EogSnapshot, *, ending: bool) -> None:
        self._write_players(m, m.out_round(seq, snap, ending=ending), snap)
        # An elimination rewrite adds who is out; the survivors' HP is not final
        # yet (other combats still run) and the next combat start carries it.
        for p in snap.players:
            if (p.alive is False) if ending else (p.hp is not None or p.standing is not None):
                self.store.put_player_round(m.match_id, seq, p.player_key, hp=p.hp, alive=p.alive,
                                            standing=p.standing, conf=CONF, src=SRC)
        lp = next((p for p in snap.players if p.player_key == snap.local_key), None)
        if not ending:
            self._write_opening(m.match_id, seq, snap, lp)
        elif lp is not None and lp.alive is False:
            self.store.upsert_round(m.match_id, seq, hp_end=Env(0, CONF, SRC))

    def _write_players(self, m: _Match, out_seq: int, snap: EogSnapshot) -> None:
        """Write the match-level row of every player; `out_seq` marks who is newly out."""
        local = snap.local_key
        others = [p.player_key for p in snap.players if p.player_key != local]
        slots = {} if local is None else {local: 1, **{k: i for i, k in enumerate(others[:7], 2)}}
        placed = _placed(snap)
        for p in snap.players:
            kw = {}
            if local is not None:
                kw["is_local"] = p.player_key == local
                kw["slot"] = slots.get(p.player_key)
            if p.player_key in placed:
                kw["final_standing"] = Env(p.standing, CONF, SRC)
            marks = p.alive is False and p.player_key not in m.eliminated
            if marks:
                kw["eliminated_round_seq"] = m.out_at.setdefault(p.player_key, out_seq)
            if self.store.upsert_player(m.match_id, p.player_key, **kw) and marks:
                m.eliminated.add(p.player_key)

    def _write_opening(self, mid: str, seq: int, snap: EogSnapshot, lp: EogPlayer | None) -> None:
        """Write what a round opened with: the boards, its start and the local HP."""
        for p in snap.players:
            self.store.put_units(mid, seq, PHASE, p.player_key, [
                {"zone": "board", "champion_api": u.champion_api, "star": u.star,
                 "items": list(u.items), "cost": u.cost, "conf": CONF, "src": SRC}
                for u in p.board], zone="board")
        fields = {} if snap.mtime is None else {"combat_ts": snap.mtime}
        if lp is not None and lp.hp is not None:
            fields["hp_start"] = Env(lp.hp, CONF, SRC)
        self.store.upsert_round(mid, seq, **fields)

    def _write_evidence(self, mid: str, seq: int, snap: EogSnapshot, phase: str) -> None:
        """Append the raw obs of one rewrite: one per player and one for the round."""
        st, ts = self.store, snap.mtime
        known = all(p.alive is not None for p in snap.players)
        for p in snap.players:
            st.record_obs(mid, seq, phase, OBS_PLAYER, {
                "player_key": p.player_key, "is_local": p.is_local, "hp": p.hp_raw,
                "alive": p.alive, "standing": p.standing, "augments": list(p.augments),
                "board": [{"champion_api": u.champion_api, "star": u.star,
                           "items": list(u.items), "cost": u.cost} for u in p.board],
            }, CONF, SRC, ts=ts, extractor_version=self.extractor_version)
        st.record_obs(mid, seq, phase, OBS_ROUND, {
            "rewrite_index": seq, "game_length_s": snap.game_length_s,
            "players": len(snap.players),
            "players_alive": sum(p.alive for p in snap.players) if known else None,
            "local_known": snap.local_key is not None,
        }, CONF, SRC, ts=ts, extractor_version=self.extractor_version)
