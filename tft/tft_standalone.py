# arch: standalone Unreal TFT client live source (no :2999) | section=tft | frozen=no
"""tft.tft_standalone - live source for the standalone Unreal TFT client.

Measured live 2026-10-25 (S134 P0; probe notes in the gitignored
ops/runtime/tft_qa/TFT_CLIENT_PROBE.md):

- TFT now runs as its own process ``TFTClient-Win64-Shipping.exe`` (Unreal,
  window class ``UnrealWindow``, title ``TFT``, borderless fullscreen), started
  by a ``TFTClient.exe`` launcher that the League client spawns.
- NOTHING listens on :2999. The game process owns no TCP listener at all (one
  UDP game socket), so the Riot Live Client API that every RC reader polls is
  simply absent for TFT. RC fell back to mode ``client`` and served Summoner's
  Rift callouts during the game.
- The LCU is still up: ``/lol-gameflow/v1/gameflow-phase`` reads
  ``InProgress`` and ``/lol-gameflow/v1/session`` carries the TFT queue.
- The client rewrites ``%LOCALAPPDATA%/TFT/Saved/Logs/TFTEoGStats.json`` once
  per round (observed at each planning phase: gameLengthSeconds 650 -> 828).
  It holds all 8 players: health, ffaStanding, boardPieces (unit, star level,
  items). That is a real, passive, per-round board feed - read-only, no
  injection, no network call. ``isInteractable`` marked the local player in
  the bot-like lobbies only: in a human lobby (S135 N13) all 8 carry it, so
  the local entry is the one whose ``playerId`` equals the LCU summoner id
  (``tft/local_player.py``); when that cannot be told the local player is
  UNKNOWN (no HP / standing / board served), never a guess.

Measured live 2026-11-08 (S156 S7): the Riot Client now launches the TFT
client directly (its own lobby, queue and parties); the League client stays
up but IDLE (gameflow phase ``None``, no session, nothing on :2999) for the
whole match. The client's own Unreal log ``TFT.log`` (beside the per-round
file) names the match state, the game id and the local player id, so
``client_log_state`` reads it (bounded offset tail, never the whole file per
poll) and ``lcu_tft_verdict`` defers to it wherever the LCU cannot speak for
TFT.

This module turns those signals into an allgamedata-SHAPED dict so the
existing TFT pipeline (game_reader -> mode_router.tft_minimal_state ->
mode_from_game_mode_string -> TftWorker -> TftStateReader) runs unchanged,
with no frozen file touched. Every function is fail-soft: a probe error reads
as "no standalone game", never an exception into a poll loop.

Privacy: no Riot id, summoner name, puuid or account id leaves this module;
the local player is carried under the fixed token ``LOCAL_NAME``.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path

from core.loopback_http import open_local
from tft import local_player as _lp
from tft import tft_set as _tft_set

_log = logging.getLogger("rc.tft.standalone")

GAME_IMAGE = "tftclient-win64-shipping.exe"   # owns the "TFT" UnrealWindow
LAUNCHER_IMAGE = "tftclient.exe"              # windowless launcher
STANDALONE_IMAGES = frozenset({GAME_IMAGE, LAUNCHER_IMAGE})

SOURCE_TAG = "tft_standalone"
LOCAL_NAME = "__rc_local__"

# LCU gameflow phases during which a TFT match is actually being played.
IN_GAME_PHASES = frozenset({"GameStart", "InProgress", "Reconnect"})

# A round (planning + combat) is ~30-60 s and the carousel a little longer;
# 300 s tolerates a slow round or two without treating a finished game's file
# as live.
EOG_MAX_AGE_S = 300.0
# The live file is ~11 KB. A file past this cap is not read at all (it is not
# the client's per-round file). Never below the poller's own cap
# (tft/sources/eog_file.MAX_EOG_BYTES), which reads through read_eog.
EOG_MAX_BYTES = 1 << 22
# A TFT game runs ~35-45 min; a game clock the file reports past this (or
# negative, or junk) is not one to serve or anchor a round on.
MAX_GAME_LENGTH_S = 3 * 3600
# What ``gameTime`` was read from (``rc_standalone["clock_basis"]``). The
# process age includes the load screen, so the served clock falls by about a
# minute when the first matching per-round file takes over (S144-R-100).
CLOCK_PROCESS_AGE = "process_age"
CLOCK_ROUND_FILE = "round_file"
_PROC_CACHE_TTL_S = 3.0
LCU_RELAY_URL = "http://127.0.0.1:8889/latest-lcu"
LCU_RELAY_MAX_AGE_S = 20.0

# S156 S7: the client's own Unreal log (TFT.log, beside the per-round file).
# A live match writes it continuously (~24 MB per match), so a log older than
# this cannot vouch for a live match and reads "unknown".
CLIENT_LOG_MAX_AGE_S = 300.0
# Bytes read per call; a fresh RC catching up on a long log reads it over a
# few calls and stays "unknown" until it reaches the end.
CLIENT_LOG_READ_CAP = 8 << 20
# The 2 Hz callers share one read per this interval.
CLIENT_LOG_MIN_INTERVAL_S = 0.5
# A log that exists but cannot be opened for a moment (a scanner holds it)
# keeps the last state this long; past it the log says nothing.
CLIENT_LOG_HOLD_S = 10.0
_CLIENT_LOG_HEADER = 64          # rotation fingerprint ("Log file open, <time>")
_CLIENT_LOG_MAX_CARRY = 1 << 16  # an unterminated line longer than this is dropped
_CLIENT_LOG_EVENTS = re.compile(
    rb"Entering LobbyState\[ETFTLobbyState::(?P<lobby>[A-Za-z]{1,40})\]"
    rb"|UEngine::Browse Started Browse: \"(?P<url>[^\"\r\n]{0,400})\""
    rb"|\\?\"id\\?\":(?P<gid>\d{1,20}),\\?\"gameState\\?\":\\?\"IN_PROGRESS\\?\""
    rb"(?P<creds>[^\r\n]{0,300})")
_CLIENT_LOG_PLAYER = re.compile(rb"\\?\"playerId\\?\":(\d{1,20})")
# a remote Browse ("<host>:<port>/...") is the client joining a game server
_REMOTE_URL = re.compile(rb"^[A-Za-z0-9.\-\[\]:]{1,80}:\d{2,5}/")

_cache_lock = threading.Lock()
_proc_cache: dict = {"ts": 0.0, "running": False, "create_time": None}
# Offset tail state of TFT.log (client_log_state). ``summoner_id`` is the local
# player id from the gsm credentials: matched against the per-round file only,
# never logged or served.
_CLIENT_LOG_EMPTY = {"header": None, "offset": 0, "carry": b"", "read_ts": None,
                     "verdict": None, "lobby_state": "", "game_id": "",
                     "summoner_id": None, "caught_up": False, "fresh": False,
                     "requeued": False, "ok_ts": None}
_client_log: dict = dict(_CLIENT_LOG_EMPTY)
# (game id, index, basis) already logged by _note_local: one line per game and
# outcome, not one per 2 Hz tick.
_local_logged: set = set()
# S136 T10: the LCU game id of the live standalone game this process last
# served (_round_state) and when (epoch s) - what current_game_id names once
# the LCU snapshot has left the game and carries no id.
_last_live: dict = {"game_id": "", "seen": 0.0}
# kind -> monotonic time of its last WARNING (_note_fault)
_FAULT_WARN_EVERY_S = 300.0
_fault_warned: dict = {}


def _reset_caches_for_tests() -> None:
    with _cache_lock:
        _proc_cache.update({"ts": 0.0, "running": False, "create_time": None})
        _local_logged.clear()
        _last_live.update({"game_id": "", "seen": 0.0})
        _fault_warned.clear()
        _client_log.clear()
        _client_log.update(_CLIENT_LOG_EMPTY)


def _note_fault(kind: str, exc: Exception) -> None:
    """Log a fault that costs the live match, as a WARNING once per window."""
    # DEBUG between warnings. Names the exception class only: its text can
    # carry a player's name or a path.
    now = time.monotonic()
    with _cache_lock:
        last = _fault_warned.get(kind)
        warn = last is None or now - last >= _FAULT_WARN_EVERY_S
        if warn:
            _fault_warned[kind] = now
    _log.log(logging.WARNING if warn else logging.DEBUG,
             "standalone TFT %s failed (%s): no live TFT data this tick",
             kind, type(exc).__name__)


# -- process detection ---------------------------------------------------------

def _process_snapshot() -> dict:
    """Seam: ONE process-table walk -> {lower-cased image name: create time}.

    The only place this module touches the live process table (tests/conftest
    patches it to {} so no test can see the operator's real client).
    """
    import psutil
    out: dict = {}
    for p in psutil.process_iter(["name", "create_time"]):
        try:
            n = (p.info.get("name") or "").lower()
            ct = p.info.get("create_time")
        except Exception:  # noqa: BLE001
            continue
        if n:
            out[n] = float(ct) if ct else None
    return out


def _refresh_proc_cache() -> None:
    """Walk the process table at most once per ``_PROC_CACHE_TTL_S``."""
    now = time.monotonic()
    with _cache_lock:
        if now - _proc_cache["ts"] < _PROC_CACHE_TTL_S:
            return
    try:
        snap = _process_snapshot()
        running = GAME_IMAGE in snap
        create_time = snap.get(GAME_IMAGE) if running else None
    except Exception as exc:  # noqa: BLE001
        _note_fault("process probe", exc)
        running, create_time = False, None
    with _cache_lock:
        _proc_cache.update({"ts": now, "running": running,
                            "create_time": create_time})


def _game_create_time() -> float | None:
    """Epoch create time of the TFT game process (from the cached walk)."""
    _refresh_proc_cache()
    with _cache_lock:
        return _proc_cache["create_time"]


def standalone_client_running(names=None) -> bool:
    """True when the standalone TFT game binary is running.

    Keys on the Unreal shipping binary only: the launcher alone owns no game
    window. ``names`` injects a process list (tests); otherwise one cached
    process walk serves ``_PROC_CACHE_TTL_S`` so the 2 Hz dashboard build does
    not walk the process table every tick. Callers gate on an in-game LCU
    phase (or a fresh per-round file) BEFORE asking, so idle and lobby ticks
    never walk it at all.
    """
    if names is not None:
        return any((n or "").lower() == GAME_IMAGE for n in names)
    _refresh_proc_cache()
    with _cache_lock:
        return bool(_proc_cache["running"])


# -- EoG per-round file ----------------------------------------------------------

def eog_stats_path() -> Path:
    """Seam: the per-round stats file the standalone client rewrites."""
    override = os.environ.get("RC_TFT_EOG_PATH", "").strip()
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA", "").strip()
    # A process started without a loaded profile has no LOCALAPPDATA, and
    # Path("") would make this a CWD-relative path; the profile default is
    # the client's own location. (Path.home() raising RuntimeError when no
    # home is known is read_eog's "unreadable".)
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / "TFT" / "Saved" / "Logs" / "TFTEoGStats.json"


def read_eog(now: float | None = None, max_age_s: float = EOG_MAX_AGE_S):
    """Return the parsed per-round file when it is FRESH and a TFT game,
    else None (missing, stale, unreadable, torn, oversize, non-TFT).

    Never raises: json raises RecursionError (a RuntimeError, not a
    ValueError) on a deep nest, and every caller reads None as "no file"."""
    now = time.time() if now is None else now
    try:
        p = eog_stats_path()
        st = p.stat()
        if abs(now - st.st_mtime) > max_age_s:
            # stale, or stamped as far in the future (the clock was set back)
            return None
        if st.st_size > EOG_MAX_BYTES:
            _log.debug("standalone TFT: per-round file above the %d byte cap; "
                       "not read", EOG_MAX_BYTES)
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError):
        # ValueError covers UnicodeDecodeError and JSONDecodeError (a torn
        # write); RuntimeError covers RecursionError and an unknown home.
        return None
    if not isinstance(d, dict) or "TFT" not in str(d.get("gameMode") or ""):
        return None
    d["_mtime"] = st.st_mtime
    return d


# -- the client's own log (S156 S7) ----------------------------------------------
#
# Measured live 2026-11-08: the Riot Client launches the TFT client directly
# (its own lobby and queue); the League client stays up but idle (gameflow
# phase "None", no session), so the LCU cannot speak for a TFT match at all.
# TFT.log names the match state itself (shapes measured on the s156 logs):
#   Entering LobbyState[ETFTLobbyState::<state>]  - Frontend / SoloMode /
#       Matchmaking / InGame / EndOfGameInterstitial / EndOfGameSummary
#   UEngine::Browse Started Browse: "<host>:<port>/..."  - joining the server
#   UEngine::Browse Started Browse: "/Mode_Bootstrap/Bootstrap?closed"  - left
#   UEngine::Browse Started Browse: "/Game/Maps/Empty?GameModeName=Frontend_.."
#   gsm game-update IN_PROGRESS payload {"id":<game id>,...,"playerId":<id>}
# The initial Frontend state is not logged as a LobbyState line; the Frontend
# Browse stands for it.

_client_log_lock = threading.Lock()


def client_log_path() -> Path:
    """TFT.log, beside the per-round file (the same seam: tests/conftest's
    never-existing per-round path makes this one never exist either)."""
    return eog_stats_path().with_name("TFT.log")


def _open_client_log(path: Path):
    """Seam: read-only binary open that never blocks the client renaming its
    own log at launch (FILE_SHARE_DELETE; tft.sources.tft_log owns it)."""
    from tft.sources.tft_log import _open_shared  # noqa: PLC0415 - imports this module
    return _open_shared(path)


def _client_log_scan(buf: bytes) -> None:
    """Fold the events in ``buf`` (whole lines) into ``_client_log``, in file
    order. Caller holds ``_client_log_lock``."""
    st = _client_log
    for m in _CLIENT_LOG_EVENTS.finditer(buf):
        if m["lobby"] is not None:
            name = m["lobby"].decode("ascii")
            st["lobby_state"] = name
            st["verdict"] = name == "InGame"
            if name == "Matchmaking":
                # the next match is another game: the id held is the last one's
                st["requeued"] = True
        elif m["url"] is not None:
            url = m["url"]
            if _REMOTE_URL.match(url):
                st["verdict"] = True
            elif b"?closed" in url or b"GameModeName=Frontend" in url:
                st["verdict"] = False
            else:  # the startup bootstrap: says nothing yet
                st["verdict"] = None
        else:
            st["game_id"] = m["gid"].decode("ascii")
            st["requeued"] = False
            pm = _CLIENT_LOG_PLAYER.search(m["creds"] or b"")
            st["summoner_id"] = (_lp.real_id(pm.group(1).decode("ascii")) or None
                                 if pm else None)


def _client_log_reset(header) -> None:
    read_ts = _client_log["read_ts"]
    _client_log.clear()
    _client_log.update(_CLIENT_LOG_EMPTY)
    _client_log.update({"header": header, "read_ts": read_ts})


def _client_log_read(now: float) -> None:
    """One bounded read of the bytes appended since the last one. A rotated
    log (shorter than the offset, or another header) restarts at 0. Raises
    OSError when the log cannot be opened. Caller holds the lock."""
    st = _client_log
    with _open_client_log(client_log_path()) as fh:
        fs = os.fstat(fh.fileno())
        size = fs.st_size
        head = fh.read(_CLIENT_LOG_HEADER)
        hdr = st["header"]
        n = min(len(head), len(hdr or b""))
        if hdr is None or size < st["offset"] or head[:n] != hdr[:n]:
            _client_log_reset(head)
        elif len(head) > len(hdr):
            st["header"] = head
        # a small skew ahead of the clock is fresh, a far-future stamp is not
        st["fresh"] = abs(now - fs.st_mtime) <= CLIENT_LOG_MAX_AGE_S
        # A log nobody writes cannot say "in a match": a closed client's
        # last log (up to ~24 MB) is not read at all until it moves again.
        if st["fresh"] and size > st["offset"]:
            fh.seek(st["offset"])
            data = fh.read(min(int(CLIENT_LOG_READ_CAP), size - st["offset"]))
            st["offset"] += len(data)
            buf = st["carry"] + data
            cut = buf.rfind(b"\n")
            if cut >= 0:
                _client_log_scan(buf[:cut])
                buf = buf[cut + 1:]
            st["carry"] = buf if len(buf) <= _CLIENT_LOG_MAX_CARRY else b""
    st["caught_up"] = st["offset"] >= size


def _client_log_view(mono: float) -> dict:
    """Return the public view of ``_client_log`` at monotonic time ``mono``."""
    st = _client_log
    # A verdict only from a log read to its end AND written recently: half a
    # file, or a crashed client's last line, cannot say "in a match". Nor can
    # a log that has refused to open for longer than the hold.
    held = st["ok_ts"] is not None and mono - st["ok_ts"] <= CLIENT_LOG_HOLD_S
    caught_up = st["caught_up"] and held
    verdict = st["verdict"] if caught_up and st["fresh"] else None
    # In a match joined after a new queue whose IN_PROGRESS push never reached
    # the log, the id held is the PREVIOUS game's: unknown, never that game's
    # file. Out of a match it still names the ended game (the post-game
    # capture in lcu/lcu_postgame_collector.py reads it there).
    known = not (verdict is True and st["requeued"])
    return {"verdict": verdict, "lobby_state": st["lobby_state"],
            "game_id": st["game_id"] if known else "",
            "summoner_id": st["summoner_id"] if known else None,
            "caught_up": caught_up, "fresh": st["fresh"]}


def client_log_state(now: float | None = None, force: bool = False) -> dict:
    """What the TFT client's own log says about a match:
    ``{"verdict": True | False | None, "lobby_state", "game_id",
    "summoner_id", "caught_up", "fresh"}``.

    ``verdict`` True = in a match (InGame, or joining a game server), False =
    a lobby / end-of-game screen, None = cannot say (no log, a log not yet
    read to its end, a log not written for ``CLIENT_LOG_MAX_AGE_S``, one that
    has refused to open for ``CLIENT_LOG_HOLD_S``, or one that names no state
    yet). ``game_id`` is "" in a match whose id the log has not named. The
    callers share one bounded read per ``CLIENT_LOG_MIN_INTERVAL_S``
    (``force`` reads now). Never raises; logs
    no identity (``summoner_id`` is for matching the per-round file only)."""
    now = time.time() if now is None else now
    mono = time.monotonic()
    with _client_log_lock:
        last = _client_log["read_ts"]
        if force or last is None or not 0 <= mono - last < CLIENT_LOG_MIN_INTERVAL_S:
            _client_log["read_ts"] = mono
            try:
                _client_log_read(now)
                _client_log["ok_ts"] = mono
            except Exception as exc:  # noqa: BLE001 - absent / locked / junk
                _log.debug("standalone TFT: client log unreadable (%s)",
                           type(exc).__name__)
                # A log that is there but refused this open keeps its offset
                # and state (a rotation shows on the next good read); dropping
                # them ended the live match and re-read the log from 0.
                if not isinstance(exc, OSError) or isinstance(
                        exc, (FileNotFoundError, NotADirectoryError)):
                    _client_log_reset(None)
        return _client_log_view(mono)


_DA_PREFIX = re.compile(r"^DA_(?:\d+_)?")
_SET_SUFFIX = re.compile(r"\d+(?:_[A-Za-z0-9]+)?$")


def clean_unit_name(raw) -> str:
    # DA_18_KhaZix -> "Kha'Zix", DA_18_Sentry -> "Pebbles": the game's name
    # for the id from the ingested set data (_unit_display_names), else the
    # split (_split_unit_name). ASCII, at most 40 chars, like clean_item_name
    # (the name reaches the coach prompt, the coach engine and the dashboard).
    """Return the board name of a TFT unit id ("" for a non-id)."""
    if not isinstance(raw, str) or not raw:
        return ""
    return (_unit_display_names().get(raw) or _roster_unit_name(raw)
            or _split_unit_name(raw))


def _split_unit_name(raw: object) -> str:
    """``DA_18_Yorick`` -> ``Yorick``; ``DA_Gromp18_AP`` -> ``Gromp``;
    ``TFT17_TwistedFate`` -> ``TwistedFate``.
    ASCII, at most 40 chars, like ``clean_item_name`` (the name reaches the
    coach prompt and the dashboard)."""
    if not isinstance(raw, str) or not raw:
        return ""
    raw = raw.encode("ascii", "ignore").decode("ascii")
    m = _TFT_UNIT_PREFIX.match(raw)
    if m:
        # S144-U-796: the set lives in the prefix, so the tail is the unit;
        # the suffix rule read "17_TwistedFate" as a set suffix -> "TFT".
        return raw[m.end():][:40]
    s = _DA_PREFIX.sub("", raw)
    s = _SET_SUFFIX.sub("", s)
    return (s or raw)[:40]


# S144-U-796: every set before 18 names a unit TFT<n>_<Name> (the
# CommunityDragon apiName; scripts/team_planner_sync.py _UNIT_ID_RE), and the
# split served every one as "TFT". Set 17 (still offered, queue 6110) has no
# cdragon units file, so a TFT<n>_ id reads set n's own roster
# (tft_set<n>_meta.json champions_set<n>, CommunityDragon's names) by a
# letters-and-digits key, plus the two short forms the client's ids use for
# "The Mighty Mech" and "Nunu & Willump". A key two roster names share is
# dropped; a roster is never lent to another set. Cached per set; never
# raises.
_TFT_UNIT_PREFIX = re.compile(r"^TFT(\d{1,3})_(?=.)")
# How long a name map is served before its set files are looked at again. A
# file that is new, changed or did not read last time is read then; it used to
# take a restart of RC. Names once read stand while their file is unreadable.
_NAMES_RETRY_S = 30.0
_ROSTER_NAMES: dict = {}
_ROSTER_RETRY: dict = {}         # set number -> monotonic time of the next try
_roster_names_lock = threading.Lock()


def _roster_key(text: str) -> str:
    return "".join(c for c in text.lower() if c.isascii() and c.isalnum())


def _roster_unit_name(raw: str) -> str:
    """Return the set roster's name for a ``TFT<n>_`` id, else ""."""
    m = _TFT_UNIT_PREFIX.match(raw)
    if not m:
        return ""
    key = _roster_key(raw[m.end():])
    return _roster_names(int(m.group(1))).get(key, "") if key else ""


def _roster_names(set_no: int) -> dict:
    with _roster_names_lock:
        names = _ROSTER_NAMES.get(set_no)
        if names is None or _retry_due(_ROSTER_RETRY.get(set_no)):
            names = _ROSTER_NAMES[set_no] = _build_roster_names(set_no)
            _ROSTER_RETRY[set_no] = None if names else _next_retry()
        return names


def _retry_due(at: float | None) -> bool:
    return at is not None and time.monotonic() >= at


def _next_retry() -> float:
    return time.monotonic() + _NAMES_RETRY_S


def _cached_names(cache: dict, build: Callable[[list], dict]) -> dict:
    """Return ``cache``'s name map, building it when absent or out of date."""
    # ``build`` takes the ingested CDragon set files; the caller holds the
    # cache's lock. The files belong to the map built from them: a cache whose
    # map was replaced or dropped starts over.
    names = cache["map"]
    if names is not None and not _retry_due(cache.get("retry_at")):
        return names
    kept_for, held = cache.get("held") or (None, {})
    if names is None or kept_for is not names:
        names, held = None, {}
    docs = _cdragon_docs(held)
    if names is None or docs != held:
        names = cache["map"] = build([doc for _stamp, doc in docs.values()])
    cache["held"] = (names, docs)
    cache["retry_at"] = _next_retry()
    return names


_NAMED_ROWS = ("units", "items")


def _cdragon_docs(held: dict) -> dict:
    """Map each set to (file stamp, named rows), reusing ``held`` rows."""
    # S144-R-243: a set fetched at run time has its file in data/tft/setdata,
    # not data/meta; tft_set.cdragon_path knows both, and a tracked file wins.
    # A set whose file is gone, half-written or malformed keeps its held rows.
    # Never raises.
    docs = dict(held)
    for n in _tft_set.ingested_sets():
        path = Path(_tft_set.cdragon_path(n))
        try:
            stat = path.stat()
        except OSError:
            continue        # a set with a meta file only, or a refresh in flight
        stamp = (str(path), stat.st_size, stat.st_mtime_ns)
        if n in held and held[n][0] == stamp:
            continue
        doc = _tft_set.load_json_file(path)
        rows = {k: doc[k] for k in _NAMED_ROWS if isinstance(doc.get(k), list) and doc[k]}
        if rows:
            docs[n] = (stamp, {**(held[n][1] if n in held else {}), **rows})
    return docs


def _build_roster_names(set_no: int) -> dict:
    """Map each roster key of set ``set_no`` to its name ({} if unread)."""
    try:
        path = _tft_set.meta_dir() / f"tft_set{set_no}_meta.json"
        roster = _tft_set.load_json_file(path).get(f"champions_set{set_no}")
    except (OSError, AttributeError, ValueError):
        return {}
    by_key: dict = {}
    for entry in roster if isinstance(roster, list) else []:
        name = _display_name(entry)
        if not name:
            continue
        keys = {_roster_key(name)}
        if name.lower().startswith("the "):
            keys.add(_roster_key(name[4:]))
        if " & " in name:
            keys.add(_roster_key(name.split(" & ", 1)[0]))
        for k in keys:
            if k:
                by_key.setdefault(k, set()).add(name)
    return {k: next(iter(v)) for k, v in by_key.items() if len(v) == 1}


# S144-U-793: the split kept what the id carries and nothing else, so 18 of
# the 74 Set 18 units reached the live board as "KhaZix", "MasterYi_AD",
# "Sentry" (the game's "Pebbles") or "Lux_Moonbeam" beside a Post Game Review
# (EOG names) reading "Kha'Zix" / "Pebbles", and the coach engine
# (tft/engine/comps.py resolve_unit_api) resolved only 56 of the 74. A unit
# row is keyed by the id the client sends, and the recorded EOG names match
# the set data's row 63 of 63, so the id's own row wins whatever it spells
# (unlike an item, see _ITEM_NAMES). An id with no usable row, or rows that
# disagree across set files, keeps the split. Built under a lock; never raises.
_UNIT_NAMES: dict = {"map": None, "retry_at": None}
_unit_names_lock = threading.Lock()


def _unit_display_names() -> dict:
    """Return the unit id -> game unit name map, built on first use."""
    with _unit_names_lock:
        return _cached_names(_UNIT_NAMES, _build_unit_display_names)


def _build_unit_display_names(docs: list) -> dict:
    """Map each unit id of the set files ``docs`` to its name; never raises."""
    by_id: dict = {}
    for doc in docs:
        units = doc.get("units")
        for u in units if isinstance(units, list) else []:
            if isinstance(u, dict) and isinstance(u.get("apiName"), str):
                by_id.setdefault(u["apiName"], set()).add(
                    _display_name(u.get("name")))
    # an id whose rows do not agree on one usable name keeps its split
    return {k: next(iter(v)) for k, v in by_id.items()
            if len(v) == 1 and next(iter(v))}


def _display_name(name: object) -> str:
    # a curly apostrophe made straight, ASCII, single-spaced, at most 40
    # chars; "" when unusable
    """Return a set data name as the board shows it."""
    if not isinstance(name, str):
        return ""
    name = name.replace(chr(0x2019), "'").encode("ascii", "ignore").decode("ascii")
    name = " ".join(name.split())
    return name if len(name) <= _ITEM_NAME_MAX else ""


_ITEM_PREFIX = re.compile(r"^(?:DA_|TFT\d*_Item_|TFT\d*_)(?:\d+_)?")
_CAMEL_GAP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
# RM-946: the client's category token is not part of the in-game item name
# (DA_Component_BFSword is B.F. Sword; an Ornn DA_Artifact_ is its own name),
# and it pushed "Component Needlessly Large Rod" past the dashboard's
# 28-char chip clip. The lookahead keeps a bare "DA_Component" a name.
_ITEM_CATEGORY = re.compile(r"^(?:Component|Artifact)_(?=.)")
_ITEM_RADIANT = re.compile(r"(?<=.)_?Radiant$")
_ITEM_EMBLEM = re.compile(r"^Emblem(?=[A-Z])")
_ITEM_SMALL_WORDS = frozenset({"Of", "The", "And"})


def clean_item_name(raw) -> str:
    # DA_GuinsoosRageblade -> "Guinsoo's Rageblade": the game's own item name
    # from the ingested set data (_item_display_names) where it spells the
    # id's split or is a DA_ id's own row, else the split (_split_item_name).
    # ASCII, at most 40 chars.
    """Return the board name of a TFT item id ("" for a non-id)."""
    split = _split_item_name(raw)
    if not split:
        return ""
    names = _item_display_names()
    if raw in names["id"]:
        return names["id"][raw] or split
    return names["split"].get(split, split)


# S144-U-792: the split cannot know the punctuation or case an id drops, so
# the live board read "Guinsoos Rageblade" / "BF Sword" beside a Post Game
# Review (EOG display names) reading "Guinsoo's Rageblade" / "B.F. Sword".
# The set data's name is taken only when it folds to the split's letters and
# digits: it restores what the id dropped and never renames an item (an Ornn
# artifact keeps the split; a DA_ id is the S144-U-795 exception below). The
# id's own entry wins
# (DA_Component_TearOfTheGoddess is "Tear Of The Goddess", the recorded EOG
# string, though TFT_Item_TearOfTheGoddess is "Tear of the Goddess"), and an
# id the data names otherwise keeps its split (TFT_Item_RapidFireCannon is
# "Red Buff" there, so never "Rapid Firecannon" off DA_Artifact_'s split); an
# id the data lacks (DA_KrakensFury_Radiant spelled another way) takes the
# name of its split only when every id with that split agrees.
# S144-U-795 ruling: a DA_ id's own row wins even when it does not spell
# the split (DA_18_EmblemSlayer is "Ravager Emblem", DA_Lucky718 "Lucky 7"):
# that row equals the recorded EOG string for 77 of 77 recorded DA_ ids.
# Every other prefix keeps the letters-only rule above. Built under a lock.
_ITEM_NAMES: dict = {"map": None, "retry_at": None}
_item_names_lock = threading.Lock()
_FOLD_DROP = re.compile(r"[^0-9a-z]")
_ITEM_NAME_MAX = 40


def _fold_name(s: str) -> str:
    """Return the letters and digits of ``s``, case-folded."""
    return _FOLD_DROP.sub("", s.casefold())


def _item_display_names() -> dict:
    """Return the id and split -> game item name maps, built on first use."""
    with _item_names_lock:
        return _cached_names(_ITEM_NAMES, _build_item_display_names)


def _build_item_display_names(docs: list) -> dict:
    """Map the item ids and splits of the set files ``docs``; never raises."""
    by_id: dict = {}
    named: dict = {}
    for doc in docs:
        items = doc.get("items")
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict):
                _add_item_display_name(by_id, named, it.get("apiName"),
                                       it.get("name"))
    # an id whose entries do not agree on one name keeps its split ("")
    return {"id": {k: next(iter(v)) if len(v) == 1 else ""
                   for k, v in by_id.items()},
            "split": {k: next(iter(v)) for k, v in named.items() if len(v) == 1}}


def _add_item_display_name(by_id: dict, named: dict, api: object,
                           name: object) -> None:
    """Record ``name`` for ``api``'s split when it spells the same letters."""
    split = _split_item_name(api)
    if not split:
        return
    name = name if isinstance(name, str) else ""
    name = name.replace(chr(0x2019), "'").encode("ascii", "ignore").decode("ascii")
    name = " ".join(name.split())
    if len(name) > _ITEM_NAME_MAX:
        name = ""
    spelled = bool(name) and _fold_name(name) == _fold_name(split)
    # S144-U-795: a DA_ id (the client's live form) takes its own row even
    # when the name is not the split's letters; never lent through the split
    by_id.setdefault(api, set()).add(
        name if spelled or api.startswith("DA_") else "")
    if spelled:
        named.setdefault(split, set()).add(name)


def _split_item_name(raw: object) -> str:
    """``DA_18_EmblemFloraFatalis`` -> ``Flora Fatalis Emblem`` (the repo's
    "<Trait> Emblem" form, tft_placement.display_from_id);
    ``DA_Component_TearOfTheGoddess`` -> ``Tear of the Goddess``;
    ``DA_GiantSlayer_Radiant`` -> ``Radiant Giant Slayer``;
    ``DA_SteadfastHeart`` -> ``Steadfast Heart``. ASCII, at most 40 chars.
    Apostrophes are not restored here (``Guinsoos Rageblade``); the set
    data restores them in ``clean_item_name``."""
    if not isinstance(raw, str) or not raw:
        return ""
    s = _ITEM_CATEGORY.sub("", _ITEM_PREFIX.sub("", raw))
    radiant = _ITEM_RADIANT.search(s)
    if radiant:
        s = s[:radiant.start()]
    emblem = _ITEM_EMBLEM.match(s)
    if emblem:
        s = s[emblem.end():]
    words = _CAMEL_GAP.sub(" ", s.replace("_", " ")).split()
    words = [w.lower() if i and w in _ITEM_SMALL_WORDS else w
             for i, w in enumerate(words)]
    if emblem:
        words.append("Emblem")
    if radiant:
        words.insert(0, "Radiant")
    s = " ".join(words).encode("ascii", "ignore").decode("ascii")
    return s[:40]


def _int(v, default=0) -> int:
    """``v`` truncated to an int, else ``default`` - never a raise: a JSON
    integer too large for a float (``10**400``) raises OverflowError, which
    used to escape every field read and drop the whole live game."""
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return int(f) if math.isfinite(f) else default


def _game_length(v):
    """The file's game clock in whole seconds, or None when it cannot vouch
    for one (missing, junk, bool, negative, past ``MAX_GAME_LENGTH_S``): the
    caller then falls back to the process clock. A missing field used to
    read as 0, so the game clock became the file's AGE (a 25 min game served
    as ~5 s) and the round clock anchored on 0."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    n = _int(v, -1)
    return n if 0 <= n <= MAX_GAME_LENGTH_S else None


def _short_ascii(v, limit: int = 40):
    """A non-empty ASCII string of at most ``limit`` chars, else None."""
    if not isinstance(v, str):
        return None
    s = v.encode("ascii", "ignore").decode("ascii").strip()[:limit]
    return s or None


def _file_age(eog: dict, now: float):
    """Seconds since the file's write (``read_eog`` stamps ``_mtime``), or
    None when the stamp is missing or junk - never a raise."""
    mt = eog.get("_mtime")
    if isinstance(mt, bool) or not isinstance(mt, (int, float)) or not math.isfinite(mt):
        return None
    return max(0.0, now - float(mt))


_MAX_STAR = 4  # no TFT unit goes past four stars


_UNIT_ID = re.compile(r"[A-Za-z0-9_]{1,64}")


def _whole_id(raw: str) -> str:
    # never clipped or stripped: a part of an id would name another unit
    """Return a unit id as sent, or "" when it is not one."""
    return raw if _UNIT_ID.fullmatch(raw) else ""


def _board(pieces) -> list:
    # S144-R-243: "api" is the unit's id. Two Set 19 units are both "Akali", so
    # a reader that looks a unit up takes the id; the name is for display.
    out = []
    for pc in pieces if isinstance(pieces, list) else []:
        if not isinstance(pc, dict):
            continue
        name = clean_unit_name(pc.get("championName"))
        if not name:
            continue
        raw_items = pc.get("itemNames")
        items = ([n for n in (clean_item_name(i) for i in raw_items) if n]
                 if isinstance(raw_items, list) else [])
        star = _int(pc.get("starLevel"), 1)
        out.append({"name": name, "api": _whole_id(pc["championName"]),
                    "star": star if 1 <= star <= _MAX_STAR else 1, "items": items})
    return out


def _status_hp(p):
    """A player's HP to serve, by the ONE alive rule (tft/local_player.py
    ``player_status``): alive -> its health; eliminated (health <= 0 on a
    scored entry) -> 0, never the file's negative value; unknown -> None.
    Measured live (match 3 QA, N10): for ~20 s at game start the file carries
    health -1 / ffaStanding -1 for every player; those are placeholders,
    never values to serve or render. An eliminated player keeps a real
    standing and a health of -11..0 (S135 N13 human lobby), so a value-only
    reading that took every negative HP as unknown emptied the lobby at the
    first elimination."""
    status = _lp.player_status(p)
    if status == _lp.ALIVE:
        # 0 means eliminated to every reader, and 0.5 HP is alive
        return max(1, _int(p.get("health")))
    return 0 if status == _lp.ELIMINATED else None


def _place(v):
    """A placement 1..8, or None while unknown (the file writes -1 / 0)."""
    n = _int(v, 0)
    return n if 1 <= n <= 8 else None


def _lobby(players: list, local_index=None) -> list:
    """All players' public round state - placement, HP, board size, and which
    one is the local player - sorted by placement. No identity fields: the
    per-round file names every player, RC carries none of it.

    Empty until EVERY player's status is knowable (``_lp.count_alive`` is
    None while the start-of-game placeholders stand), so a half-written lobby
    never renders; an eliminated player is a row with HP 0. The one "you" row
    is ``local_index``, the entry tft/local_player.py picked (S135 N13: never
    the first isInteractable entry - a human lobby flags all 8); none while
    the local player is unknown."""
    if _lp.count_alive(players) is None:
        return []
    rows = []
    for i, p in enumerate(players):
        pieces = p.get("boardPieces")
        rows.append({
            "standing": _place(p.get("ffaStanding")),
            "health": _status_hp(p),
            "you": i == local_index,
            "board_size": len(pieces) if isinstance(pieces, list) else 0,
        })
    rows.sort(key=lambda r: (r["standing"] or 99, -r["health"]))
    return rows


def _players(eog: dict) -> list:
    sb = eog.get("statsBlock") if isinstance(eog, dict) else None
    pl = sb.get("players") if isinstance(sb, dict) else None
    return [p for p in pl if isinstance(p, dict)] if isinstance(pl, list) else []


# -- LCU (read-only, via the vision relay the LCU agent already feeds) ----------

def relay_lcu_snapshot():
    """Seam: the LCU agent snapshot cached on the vision server, or None when
    stale / unreachable. GET only, plain http + X-RC-Token (loopback)."""
    try:
        import urllib.request

        from core.relay_age import is_stale
        from core.vision_token import get_vision_token
        req = urllib.request.Request(
            LCU_RELAY_URL, headers={"X-RC-Token": get_vision_token()})
        with open_local(req, timeout=1.0) as r:
            wrap = json.loads(r.read())
        if is_stale(wrap.get("ts", 0), LCU_RELAY_MAX_AGE_S):
            return None
        data = wrap.get("data")
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None


_UNSET = object()


def _client_verdict(client):
    if client is _UNSET:
        return client_log_state()["verdict"]
    return client if client in (True, False) else None


def lcu_tft_verdict(lcu, client=_UNSET):
    """What the LCU snapshot - and, where the LCU cannot speak for TFT, the
    TFT client's own log - says about a live TFT match: True / False, or
    None when neither can say.

    - No snapshot / no phase: the client log's verdict (``client_log_state``;
      ``client`` injects it), None when it has none.
    - A known phase outside ``IN_GAME_PHASES`` (lobby, champ select, end of
      game, and the idle ``None``) is False so a client left open post-game
      never reads as live - UNLESS the TFT client's log says a match is on.
      S156 S7: the Riot Client launches TFT directly now, League idles in
      phase ``None`` for the whole match, and that phase alone read every
      standalone match as not-in-game. The log is a positive-only override
      here: it never turns a League phase into "in game" on a lobby line.
    - In game, the queue decides when the snapshot carries it:
      ``lcu/snapshot_shape.py`` stamps ``game_queue_mode`` / ``game_queue_id``
      from the gameflow session it already reads at GameStart / InProgress,
      so an SR / ARAM game can never read as TFT even if the TFT binary
      lingers. An older LCU agent omits both keys; the phase then stands.
    """
    if not isinstance(lcu, dict) or lcu.get("phase") is None:
        return _client_verdict(client)
    phase = str(lcu.get("phase") or "")
    if phase not in IN_GAME_PHASES:
        return _client_verdict(client) is True
    qmode = str(lcu.get("game_queue_mode") or "")
    if qmode:
        return "TFT" in qmode.upper()
    qid = lcu.get("game_queue_id")
    if qid:
        try:
            from core.queue_modes import mode_key_from_queue_id
            mk = mode_key_from_queue_id(qid)
        except Exception:  # noqa: BLE001
            mk = None
        if mk is not None:
            return mk == "tft"
    if phase == "Reconnect":
        # An LCU agent older than S134 stamps no queue (or game id) in
        # Reconnect: unknown, and the caller then requires a FRESH per-round
        # file (an SR / ARAM reconnect with a lingering TFT binary has none;
        # a TFT reconnect mid-match does). The current snapshot_shape stamps
        # the queue in Reconnect too, which the branches above decide.
        return None
    return True


def standalone_in_game(lcu, running=None, eog=_UNSET) -> bool:
    """True when the standalone TFT client is running AND a match is live.

    ``lcu`` is an LCU snapshot dict or None when the LCU is unavailable; see
    ``lcu_tft_verdict``. With no LCU at all, a FRESH per-round file is the
    confirmation. Cheapest checks first: the process walk runs only after the
    LCU (or the file) already says a TFT match is live.
    """
    verdict = lcu_tft_verdict(lcu)
    if verdict is False:
        return False
    if verdict is None:
        if eog is _UNSET:
            eog = read_eog()
        if not isinstance(eog, dict):
            return False
        # A known LCU game id that the file does not carry = the file is an
        # earlier game's (e.g. an SR reconnect minutes after a TFT match).
        gid = str(lcu.get("game_id") or "") if isinstance(lcu, dict) else ""
        if gid and str(eog.get("gameId") or "") not in ("", gid):
            return False
    if running is None:
        running = standalone_client_running()
    return bool(running)


def _note_local(game_id: str, idx, basis: str) -> None:
    """Log how the local entry was chosen - or why it is unknown - once per
    game and outcome. Counts / basis only, never an identity."""
    key = (game_id, idx, basis)
    with _cache_lock:
        if key in _local_logged:
            return
        if len(_local_logged) > 64:
            _local_logged.clear()
        _local_logged.add(key)
    if idx is None:
        _log.info("standalone TFT game %s: local player unknown (%s) - HP, "
                  "standing and board withheld", game_id or "?", basis)
    else:
        _log.info("standalone TFT game %s: local player = entry %d (by %s)",
                  game_id or "?", idx, basis)


def eog_matches_game(eog, current_game_id, game_start=None) -> bool:
    """True only on a POSITIVE match of the per-round file to the CURRENT
    game: its game id equals the current (LCU) game id - a missing id on
    either side is no match - and, when the current game's start is known,
    the file was written after it. S136 T9 verifier: the file was accepted
    whenever the LCU carried no game id (or there was no LCU), so a previous
    game's board and HP, up to EOG_MAX_AGE_S old, reached the live coach
    prompt. Consumers that must not show a stale value gate on this."""
    gid = str(current_game_id or "")
    if not gid or not isinstance(eog, dict) or str(eog.get("gameId") or "") != gid:
        return False
    mtime = eog.get("_mtime")
    return not (game_start is not None and isinstance(mtime, (int, float))
                and not isinstance(mtime, bool) and mtime < game_start)


def _note_live_game(game_id: str, now: float) -> None:
    with _cache_lock:
        _last_live.update({"game_id": game_id, "seen": float(now)})


def current_game_id(lcu=_UNSET, now: float | None = None,
                    max_age_s: float = EOG_MAX_AGE_S) -> str:
    """The game a POST-GAME reader matches the per-round file against, or ""
    when nothing names it (S136 T10).

    The LCU snapshot's ``game_id`` when it carries one; else the LCU game id
    of the live game this process served (``_round_state``) when seen within
    ``max_age_s``. At the game-end rating the snapshot carries none:
    lcu/snapshot_shape.py stamps it in GameStart / InProgress / Reconnect
    only, and the rating runs once the phase has left the game. Never the
    per-round file's own id - that is what is being checked."""
    now = time.time() if now is None else now
    if lcu is _UNSET:
        lcu = relay_lcu_snapshot()
    gid = str(lcu.get("game_id") or "") if isinstance(lcu, dict) else ""
    if gid and gid != "0":
        return gid
    with _cache_lock:
        gid, seen = _last_live["game_id"], _last_live["seen"]
    return gid if gid and 0 <= now - seen <= max_age_s else ""


def eog_for_game(eog, game_id):
    """``eog`` when it is POSITIVELY game ``game_id``'s (``eog_matches_game``,
    plus the TFT process start when one is running), else None. The one gate
    every post-game per-round reader applies (S136 T10: the game-end rating
    took any fresh file - another game's store record, standing or id)."""
    gid = str(game_id or "")
    if not eog_matches_game(eog, gid, _game_create_time() if gid else None):
        if isinstance(eog, dict):
            _log.debug("standalone TFT: per-round file not positively game %s "
                       "(file game %s) - not used post-game", gid or "?",
                       "set" if eog.get("gameId") else "missing")
        return None
    return eog


def _round_state(lcu, eog, now: float) -> dict:
    """The local player's round state from a fresh EoG file that is
    POSITIVELY this game's (``eog_matches_game``), else the no-file shape.

    S136 T9 verifier round 2: a file was accepted unless BOTH game ids were
    present and differed, so with no current game id (an LCU snapshot without
    one, or no LCU at all) a previous game's file up to EOG_MAX_AGE_S old set
    the game clock (prompt "Stage 5-7" in a 200 s old game) and fed every
    file field of /api/state (hp, standing, board, lobby, counts, as_of, its
    game id). A file that is not positively this game's is no file here, so
    no caller (synth_allgamedata, tft_live_status) can serve it."""
    game_id = str((lcu or {}).get("game_id") or "") if isinstance(lcu, dict) else ""
    summoner_id = _lp.summoner_id_of(lcu)
    if not game_id:
        # S156 S7: a match on the Riot-Client-launched TFT client - the idle
        # League LCU names no game; the client's own log does (its gsm
        # IN_PROGRESS push), and the local player id with it. Only while
        # that log says a match is on.
        client = client_log_state(now=now)
        if client["verdict"] is True and client["game_id"]:
            game_id = client["game_id"]
            summoner_id = summoner_id or client["summoner_id"]
    out = {"eog": False, "eog_match": False, "local": {}, "players_alive": None,
           "players_total": None, "game_length_s": None, "eog_age_s": None,
           "game_id": game_id, "queue_id": None, "set": None, "lobby": [],
           "local_index": None, "local_basis": "",
           "alive_others": None, "dead_others": None, "opening": False}
    if game_id:
        # Callers reach here only for a live standalone match: remember its
        # LCU id for the post-game readers (current_game_id).
        _note_live_game(game_id, now)
    if not isinstance(eog, dict):
        return out
    if not eog_matches_game(eog, game_id, _game_create_time() if game_id else None):
        _log.debug("standalone TFT: per-round file not positively game %s "
                   "(file game %s) - not served", game_id or "?",
                   "set" if eog.get("gameId") else "missing")
        return out
    players = _players(eog)
    sb = eog.get("statsBlock") if isinstance(eog.get("statsBlock"), dict) else {}
    # S135 N13: by the LCU summoner id, never the first isInteractable entry
    # (a human lobby flags all 8); unknown rather than a stranger.
    idx, basis = _lp.local_player_index(players, summoner_id=summoner_id)
    _note_local(game_id, idx, basis)
    local = players[idx] if idx is not None else None
    game_len = _game_length(sb.get("gameLengthSeconds"))
    out.update({
        "local_index": idx,
        "local_basis": basis,
        "eog": True,
        "eog_match": True,
        "game_id": game_id,
        # typed here: both are served on (gameData.queueId, rc_standalone)
        "queue_id": _lp.real_id(eog.get("queueId")) or None,
        "set": _short_ascii(sb.get("setCoreName")),
        "players_total": len(players),
        "game_length_s": game_len,
        "eog_age_s": _file_age(eog, now),
        "lobby": _lobby(players, idx),
        # Match 3 QA: the client rewrites the file at combat start and on an
        # elimination only, so during planning board / HP / placement are the
        # LAST combat's (HP lags 10-20 s, placement up to 40 s). The file has
        # no round id; its own game clock is the honest "as of".
        "as_of_game_s": game_len or None,
        # S136 T15: every entry still the start-of-game placeholder (no
        # player's status knowable by the ONE rule) = no round has resolved:
        # measured in both s136 games, the game's FIRST write lands during
        # round 1-1 like this and the second already has real health. The
        # round clock anchors 1-1 on it (tft_state_reader RoundClock).
        "opening": bool(players) and all(
            _lp.player_status(p) is None for p in players),
    })
    # players_alive / alive_others / dead_others: ONE rule
    # (tft/local_player.lobby_counts), None (unknown, not 0) while the
    # start-of-game placeholders stand - never "8 eliminated".
    out.update(_lp.lobby_counts(players, idx))
    if local is not None:
        status = _lp.player_status(local)
        out["local"] = {
            # unknown (start-of-game -1) -> None; eliminated -> 0, never -11
            "health": _status_hp(local),
            "standing": _place(local.get("ffaStanding")),
            "eliminated": None if status is None else status == _lp.ELIMINATED,
            "board": _board(local.get("boardPieces")),
        }
    return out


def synth_allgamedata(*, lcu=_UNSET, running=None, eog=_UNSET,
                      now: float | None = None):
    """An allgamedata-shaped dict for a live standalone TFT match, or None.

    Shape matches what the Live Client API would have served closely enough
    for ``snapshot_normalizer._process_game`` (TFT early exit) and
    ``TftStateReader._parse``; the RC-only ``rc_source`` / ``rc_standalone``
    keys carry the honest provenance (``live_api`` False). Never raises: a
    malformed per-round file or snapshot reads as "no standalone game".
    """
    try:
        return _synth_allgamedata(lcu=lcu, running=running, eog=eog, now=now)
    except Exception as exc:  # noqa: BLE001
        _note_fault("synth", exc)
        return None


def _synth_allgamedata(*, lcu, running, eog, now):
    now = time.time() if now is None else now
    # Cheapest gates first: the SR/ARAM poller reaches this on every no-game
    # tick. An explicit running=False ends it; otherwise the loopback LCU
    # relay read (or, with no LCU, a stat of the per-round file) must say
    # "TFT match live" before the process table is walked at all.
    if running is False:
        return None
    if lcu is _UNSET:
        lcu = relay_lcu_snapshot()
    if lcu_tft_verdict(lcu) is False:
        return None
    if eog is _UNSET:
        eog = read_eog(now=now)
    if not standalone_in_game(lcu, running=running, eog=eog):
        return None
    rs = _round_state(lcu, eog, now)
    if rs["eog"] and rs["game_length_s"] is not None:
        game_time = float(rs["game_length_s"]) + float(rs["eog_age_s"] or 0.0)
        clock_basis = CLOCK_ROUND_FILE
    else:
        ct = _game_create_time()
        game_time = max(0.0, now - ct) if ct else 0.0
        clock_basis = CLOCK_PROCESS_AGE
    players = []
    if rs["eog"]:
        for i, p in enumerate(_players(eog) if isinstance(eog, dict) else []):
            hp = _status_hp(p)
            row = {
                # ONE local row, the selected entry (TftStateReader matches the
                # local row by name; several LOCAL_NAME rows made it read the
                # LAST one - S134 verifier, S135 N13 / N14)
                "summonerName": (LOCAL_NAME if i == rs["local_index"]
                                 else f"opponent-{i}"),
                # the ONE rule (tft/local_player.player_status): eliminated =
                # HP <= 0 on a SCORED entry; the start-of-game -1 / -1 is
                # unknown - neither dead nor a value (N14)
                "isDead": _lp.player_status(p) == _lp.ELIMINATED,
                "scores": {"kills": 0, "deaths": 0},
                "items": [],
            }
            if hp is not None:
                row["health"] = hp
            players.append(row)
    st = dict(rs)
    st["live_api"] = False
    st["clock_basis"] = clock_basis
    active = {"summonerName": LOCAL_NAME}
    if rs["local"] and rs["local"].get("health") is not None:
        # read by mode_router.tft_minimal_state (hp_pct) on the poller path
        active["currentHP"] = rs["local"]["health"]
    return {
        "gameData": {"gameMode": "TFT", "gameTime": round(game_time, 1),
                     "mapName": "", "mapNumber": 0, "mapTerrain": "",
                     "queueId": rs["queue_id"]},
        "activePlayer": active,
        "allPlayers": players,
        "events": {"Events": []},
        "rc_source": SOURCE_TAG,
        "rc_standalone": st,
    }


# -- dashboard helpers -------------------------------------------------------------

def _clock(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 60}:{t % 60:02d}"


def standalone_liveclient_summary(lcu, running=None, eog=_UNSET) -> dict:
    """A small, honest liveclient-style summary for /api/state while the
    standalone client is live, else {}. Deliberately carries no ``champion``
    (an SR consumer must not read TFT as a Rift champion)."""
    raw = synth_allgamedata(lcu=lcu, running=running, eog=eog)
    if raw is None:
        return {}
    return _summary_from_raw(raw)


def _summary_from_raw(raw: dict) -> dict:
    st = raw["rc_standalone"]
    gt = float(raw["gameData"]["gameTime"] or 0.0)
    out = {"game_mode": "TFT", "source": SOURCE_TAG, "live_api": False,
           "game_time_s": gt, "game_time": _clock(gt),
           "game_id": st.get("game_id") or ""}
    local = st.get("local") or {}
    if local:
        board = local.get("board") or []
        # null (unknown) at game start, 0 + eliminated once out - never -1 / -11
        out["hp"] = local.get("health")
        out["standing"] = local.get("standing")
        out["eliminated"] = local.get("eliminated")
        out["board_size"] = len(board)
        if board:
            out["board_str"] = ", ".join(
                f"{u.get('name')}*{u.get('star', 1)}" for u in board)
            # the local board as structured rows for the TFT panel
            out["board"] = [dict(u) for u in board]
    if st.get("eog"):
        # null (unknown) until the file carries real counts - never a 0 / -1
        out["players_alive"] = st.get("players_alive")
    if st.get("lobby"):
        # every player's placement + HP (opponents anonymous), by placement
        out["players"] = [dict(r) for r in st["lobby"]]
    if st.get("as_of_game_s") is not None:
        # what board / HP / placement / lobby were read from: the last
        # per-round write (combat start or an elimination), on the game clock
        out["as_of"] = {"game_s": st["as_of_game_s"],
                        "clock": _clock(st["as_of_game_s"]),
                        "age_s": round(float(st.get("eog_age_s") or 0.0), 1),
                        "basis": "combat_start"}
    return out


def tft_live_status(lcu, running=None, live_api: bool = False,
                    eog=_UNSET) -> dict:
    """Which TFT live source is in play, with one honest display line."""
    if live_api:
        return {"source": "live_client", "live_api": True, "eog": False,
                "line": "TFT: Live Client API connected."}
    # standalone_in_game checks the LCU phase / queue BEFORE any process walk,
    # so a TFT lobby (mode_key pre-flipped to tft) never scans.
    if not standalone_in_game(lcu, running=running, eog=eog):
        return {"source": "none", "live_api": False, "eog": False,
                "line": "TFT: no live data source."}
    if eog is _UNSET:
        eog = read_eog()
    has_eog = _round_state(lcu, eog, time.time())["eog"]
    line = ("TFT standalone client: no Live Client API - vision only, "
            "board/HP from the per-round stats file."
            if has_eog else
            "TFT standalone client: live data unavailable - vision only.")
    return {"source": SOURCE_TAG, "live_api": False, "eog": has_eog,
            "line": line}
