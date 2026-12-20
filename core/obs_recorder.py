# arch: OBS match recorder (operator-gated, default OFF) | section=core | frozen=no
"""core/obs_recorder.py - record League matches through the operator's OBS.

RM-637 (directive X-37). The binding design is
``docs/adr/ADR-016-local-match-recording.md``. Behaviour observed in external
references C/E/G/H, re-implemented clean-room; nothing is vendored and every
numeric constant below is RC's own choice (each says why).

DEFAULT OFF, twice over. Nothing happens unless BOTH hold:
  * ``obs.record.enabled`` is literally ``true`` in the gitignored
    ``config/coach_settings.json`` (the publisher's own ``obs.enabled`` is a
    different flag and does not turn recording on), AND
  * the mode / queue is opted in via ``core.feature_policy.vod_record_allowed``
    (feature ``vod_record``, itself default-off).

Rules from ADR-016, each enforced here:
  * Ownership token = the ``outputPath`` of the RecordStateChanged STARTED
    event that follows RC's own StartRecord. RC stops a recording only while
    it still owns it. If OBS is already recording when a game starts, RC
    starts nothing, never stops it, and the sidecar says ``owner=operator``.
  * Never alter the operator's OBS: no Set* request is ever sent. Probes are
    reads (GetVersion, GetProfileParameter, GetRecordDirectory, the active
    scene's item lists). Chapters only when obs-websocket >= 5.5 AND the
    profile's record format is hybrid MP4; otherwise degrade silently.
  * Refuse to start if an ENABLED game-capture input is in the active scene
    (ADR-011: hook injection trips Vanguard). An unreadable scene refuses too.
  * Start when gameflow reaches InProgress AND the Live Client answers.
    Stop on the end-of-game block, a GameEnd event, leaving the game, N
    consecutive Live Client TRANSPORT failures, N consecutive OBS transport
    failures, or a disk-guard trip. A parse error or an HTTP error status
    never ends a recording.
  * Gameflow comes from ``core/lcu_events.py`` - never the frozen
    ``app/_game_lifecycle.py``.
  * Bookmarks: Live Client events keyed by EventTime, with the EventID
    high-water mark captured at attach as the baseline (attach emits nothing).
  * Alignment: ``core/vod_alignment.py``. Stall detector: GetRecordStatus
    ``outputDuration`` delta (the G6-03 check).
  * Sidecar ``data/recordings/<matchId>.json`` (gitignored), atomic write.
  * The disk guard (``core/disk_guard.py``) runs as its own producer.

Known limit (push-only LCU bus): ``core/lcu_events.py`` delivers gameflow
CHANGES only; it never replays the current phase on connect. An RC that
starts (or restarts) mid-game therefore never sees InProgress for that game
and does not record it. Recording resumes with the next game's transition.

Reconnect rule: RecordStateChanged events sent while the obs-websocket
connection was down are lost, so after any reconnect during an RC-owned
recording ownership is RE-VERIFIED before any StopRecord or chapter:
GetRecordStatus must report outputActive, and its outputPath (when the server
supplies one) must equal the token; when it does not, the recording's
outputDuration must match the wall time since RC's own STARTED within
``REVERIFY_TOLERANCE_S`` (an operator stop + restart resets the duration).
Anything that cannot be confirmed is treated as NOT owned. No answer at all
proves nothing either way: RC keeps the claim, sends nothing, and asks again
(S144-T-3346, S144-T-3347).

Operator identity (S144-T-3337): the operator is found by full Riot ID, and
kill events carry only the game name. When another player shares that game
name, an unresolvable death has ``own_death`` null, never a guess.

Stop rule (S144-T-3340): a StopRecord with no answer is tried once more after
ownership is re-verified. A recording RC could not stop is logged as a warning
and the sidecar's ``diagnostics.stop_failed`` says why.

Late stop (S144-T-3341): that stop stays owed after the game is finalized. RC
retries it, ever more slowly, until the same ownership proof holds, or OBS
shows the recording already ended, or the proof fails (then RC lets go). The
sidecar gets ``obs_output_path`` and ``diagnostics.late_stop``: ``stopped``,
``already_ended`` or ``unconfirmed``. An owed stop does not survive an RC exit.

Lost start (S144-T-3348): when the connection drops before RC sees the STARTED
event, OBS may be recording. RC warns, then claims that recording only if OBS
was idle just before and its outputDuration fits RC's own StartRecord.
``diagnostics.lost_start`` is ``claimed``, ``not_recording``, ``unconfirmed``,
or ``unanswered`` while OBS has not settled it. A STARTED event counts as RC's
only within ``REVERIFY_TOLERANCE_S`` of that request (S144-T-3363). A start
still ``unanswered`` when the game ends is asked about afterwards like an owed
stop; once claimed it is stopped, and the sidecar says owner ``rc``
(S144-T-3365).

Wiring: ``install_if_enabled()`` is called from the default-off optional-tap
hook in ``core/liveclient_cache.py`` (non-frozen). With the flag off it reads
the config once and returns False.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from core import disk_guard as _dg
from core.obs_frame_source import loop_settings, session_connect_kwargs
from core.vod_alignment import AlignmentTracker, Poll

_log = logging.getLogger("rc.obs_recorder")

_APP_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SIDECAR_DIR = _APP_DIR / "data" / "recordings"

SIDECAR_SCHEMA = 1

# obs-websocket v5 EventSubscription::Outputs (1 << 6): RecordStateChanged.
EVENT_SUB_OUTPUTS = 1 << 6

PHASE_IN_GAME = "InProgress"
END_PHASES = frozenset({"PreEndOfGame", "WaitingForStats", "EndOfGame"})
# Phases that prove the game is over without an end-of-game block (remake,
# dodge, crash back to client). "Reconnect" and "GameStart" are NOT here: a
# reconnect keeps the recording running.
OUT_OF_GAME_PHASES = frozenset({"None", "Lobby", "Matchmaking", "ReadyCheck",
                                "ChampSelect", "TerminatedInError"})

STARTED = "OBS_WEBSOCKET_OUTPUT_STARTED"
STOPPED = "OBS_WEBSOCKET_OUTPUT_STOPPED"

CHAPTER_MIN_WS = (5, 5, 0)

# Our own choice: OBS reports outputDuration from its first encoded frame and
# RC stamps STARTED when the event is read, so a few seconds of skew are
# normal; 10 s still rejects an operator restart unless it landed within
# 10 s of RC's own start (documented residual risk).
REVERIFY_TOLERANCE_S = 10.0
# Our own choice: a recording longer than the time since RC's StartRecord was
# there first. One second allows for a small step of the wall clock.
_CLAIM_SLACK_S = 1.0
HYBRID_FORMATS = frozenset({"hybrid_mp4"})
GAME_CAPTURE_KIND = "game_capture"

# Our own defaults (configurable under obs.record):
# - liveclient_failures_to_stop 20: the cache polls every 0.5 s, so 10 s of
#   an unreachable relay; a loading-screen hiccup is far shorter.
# - obs_failures_to_stop 5: one OBS request per tick at 1 s, about 5 s.
# - stall_polls 3: three consecutive polls where outputDuration advanced by
#   less than half the wall time count as one stall episode.
# - poll_s 1.0: tick cadence; cheap read-only GetRecordStatus.
_DEFAULTS = {"liveclient_failures_to_stop": 20, "obs_failures_to_stop": 5,
             "stall_polls": 3, "poll_s": 1.0}
# poll_s bounds (S144-P-1258): below 0.2 s the tick would hammer OBS; above a
# minute the recorder cannot follow a game (ownership, stall and end checks
# run once per tick), and Infinity would never tick again.
_MIN_POLL_S = 0.2
_MAX_POLL_S = 60.0
# Owed-stop retries, in ticks: soon at first, then every 60 (a minute at 1 s),
# so an OBS that stays closed costs next to nothing.
_OWED_FIRST_TICKS = 5
_OWED_MAX_TICKS = 60

# What a late claim or a late stop can change in a finalized sidecar.
_LATE_KEYS = ("owner", "obs_output_path", "ownership_token", "game_time_offset_s",
              "alignment", "start_game_time_s", "wall", "bookmarks", "diagnostics")

# Events that mark no moment worth a chapter.
_NOT_BOOKMARKS = frozenset({"GameStart", "MinionsSpawning"})

_SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")
# Windows opens a device, not a file, for these names even with ".json" added.
_DEVICE_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", re.IGNORECASE)

# Marks a game without a usable id as already attempted.
_NO_GAME_ID = "__nogid__"

# Our own bounds: no game runs a day, and no real event id or death count comes
# near a million. One absurd EventID would otherwise hide every later event.
_MAX_GAME_S = 86_400.0
_MAX_COUNT = 1_000_000


# -- config ------------------------------------------------------------------

def _load_obs_config() -> dict:
    """The ``obs`` block of config/coach_settings.json (read only)."""
    try:
        from core.obs_publisher import _load_obs_config as _pub_load
        cfg = _pub_load()
        return cfg if isinstance(cfg, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def record_enabled(obs_cfg: Any) -> bool:
    """True only for a literal boolean ``obs.record.enabled: true``."""
    if not isinstance(obs_cfg, dict):
        return False
    rec = obs_cfg.get("record")
    return isinstance(rec, dict) and rec.get("enabled") is True


def _int_cfg(rec: dict, key: str) -> int:
    # A bool is junk, not 1; a JSON Infinity raised OverflowError out of
    # ObsRecorder() before S144-P-1258.
    raw = rec.get(key, _DEFAULTS[key])
    if isinstance(raw, bool):
        return int(_DEFAULTS[key])
    try:
        v = int(raw)
    except (TypeError, ValueError, OverflowError):
        return int(_DEFAULTS[key])
    return v if v > 0 else int(_DEFAULTS[key])


def _poll_s_cfg(rec: dict) -> float:
    # Tick cadence from obs.record.poll_s: a finite number clamped to
    # [_MIN_POLL_S, _MAX_POLL_S]; a bool or anything else is the default.
    default = float(_DEFAULTS["poll_s"])
    raw = rec.get("poll_s", default)
    if isinstance(raw, bool):
        return default
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(val):
        return default
    return min(max(_MIN_POLL_S, val), _MAX_POLL_S)


def _version_tuple(v: Any) -> tuple:
    parts = []
    for p in str(v or "").split(".")[:3]:
        m = re.match(r"\d+", p)
        parts.append(int(m.group(0)) if m else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def _ok(d: Any) -> bool:
    status = d.get("requestStatus") if isinstance(d, dict) else None
    return isinstance(status, dict) and status.get("result") is True


def _finite(v: object) -> float | None:
    """Return ``v`` as a finite float, else None (a bool is not a number)."""
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None


def _count(v: object) -> int | None:
    """Return ``v`` as an int in 0.._MAX_COUNT, else None."""
    f = _finite(v)
    return int(f) if f is not None and 0 <= f <= _MAX_COUNT else None


def _game_s(v: object) -> float | None:
    """Return a game clock value in seconds, or None when it is not one."""
    f = _finite(v)
    return f if f is not None and 0 <= f <= _MAX_GAME_S else None


def _duration_s(status: dict) -> float | None:
    """Return GetRecordStatus outputDuration in seconds, or None."""
    ms = _finite(status.get("outputDuration"))
    return ms / 1000.0 if ms is not None and ms >= 0 else None


def _names(row: dict) -> tuple[set[str], set[str]]:
    """Return a player's (full "name#tag" ids, bare game names)."""
    vals = [v for k in ("riotId", "summonerName", "riotIdGameName")
            if isinstance(v := row.get(k), str) and v]
    return {v for v in vals if "#" in v}, {v.rpartition("#")[0] or v for v in vals}


# Who the operator is in one Live Client frame (S144-T-3337).
class _Operator:
    def __init__(self, data: dict) -> None:
        """Find the operator's roster row and whether the name is shared."""
        ap = data.get("activePlayer")
        self.full, self.bare = _names(ap if isinstance(ap, dict) else {})
        players = data.get("allPlayers")
        rows = [p for p in players if isinstance(p, dict)] if isinstance(players, list) else []
        exact, loose, named = [], [], []
        for p in rows:
            full, bare = _names(p)
            if bare & self.bare:
                named.append(p)
            if full & self.full:
                exact.append(p)
            elif bare & self.bare and not (full and self.full):
                loose.append(p)
        found = exact or loose
        self.row: dict | None = found[0] if len(found) == 1 else None
        self.shared = any(p is not self.row for p in named)

    def is_victim(self, event: dict) -> bool | None:
        """Return whether the event's victim is the operator; None = unknown."""
        victim = event.get("VictimName")
        if not isinstance(victim, str):
            return False
        if victim in self.full:
            return True
        if victim not in self.bare:
            return False
        return None if self.shared else True


def _rdata(d: Any) -> dict:
    if not isinstance(d, dict):
        return {}
    r = d.get("responseData")
    return r if isinstance(r, dict) else {}


def _mode_key(game_mode: Any) -> str:
    try:
        from core.game_snapshot import mode_from_game_mode_string
        return str(mode_from_game_mode_string(str(game_mode or ""))).lower()
    except Exception:  # noqa: BLE001
        return ""


def _default_policy(mode: str, queue_id: Any) -> bool:
    try:
        from core.feature_policy import vod_record_allowed
        return bool(vod_record_allowed(mode, queue_id))
    except Exception:  # noqa: BLE001
        return False


def _game_key(raw: object) -> str | None:
    """Return a game id as a safe file stem, or None when there is no id."""
    # 0 is no id, 7001.0 is game 7001, and a Windows device name is no file stem.
    if isinstance(raw, float):
        raw = int(raw) if raw.is_integer() else None
    if raw is None or isinstance(raw, bool):
        return None
    s = _SAFE_ID.sub("", str(raw))[:64]
    return None if not s.strip("0") or _DEVICE_NAME.fullmatch(s) else s


def _safe_match_id(raw: Any, wall: float) -> str:
    return _game_key(raw) or f"unknown-{int(wall)}"


def _atomic_write_json(path: Path, data: dict) -> None:
    """Write by tmp + replace through core.polled_json (per-writer scratch name,
    bounded PermissionError retry, scratch cleanup on failure)."""
    from core.polled_json import atomic_write_bytes
    atomic_write_bytes(Path(path), json.dumps(data, indent=2, ensure_ascii=True).encode("ascii"))


def _fmt_clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


# -- transport (reuses core/obs_publisher.py's request/response lane) -------

class _WsSession:
    """One identified obs-websocket connection. Events read on the request
    lane or by ``pump`` go to ``on_event``."""

    def __init__(self, ws: Any, on_event: Callable[[dict], None]) -> None:
        self._ws = ws
        self._on_event = on_event

    async def request(self, rtype: str, data: Optional[dict] = None,
                      timeout_s: float = 2.0) -> Optional[dict]:
        from core.obs_publisher import request_response
        return await request_response(self._ws, rtype, data, timeout_s=timeout_s,
                                      on_event=self._on_event)

    async def pump(self, timeout_s: float = 0.05) -> bool:
        """Read pending frames for up to ``timeout_s``. False if the socket
        is gone."""
        deadline = time.monotonic() + max(0.01, timeout_s)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            try:
                raw = await asyncio.wait_for(self._ws.recv(), timeout=remaining)
            except (asyncio.TimeoutError, TimeoutError):
                return True
            except Exception:  # noqa: BLE001
                return False
            try:
                msg = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(msg, dict) and msg.get("op") == 5 and isinstance(msg.get("d"), dict):
                try:
                    self._on_event(msg["d"])
                except Exception:  # noqa: BLE001
                    pass

    async def close(self) -> None:
        try:
            await self._ws.close()
        except Exception:  # noqa: BLE001
            pass


async def _default_session_factory(cfg: dict, on_event: Callable[[dict], None]):
    import websockets

    from core.obs_publisher import identify
    # S144-P-1258: host, port and password through the publisher's vetted
    # parse, so an unusable host or port never connects (it was spliced raw,
    # and int(port) raised) and an integer password reaches identify as text.
    settings = loop_settings(cfg)
    if settings is None:
        _log.warning("OBS recorder: obs host or port is unusable; not connecting")
        return None
    url = settings["url"]
    try:
        # S144-P-1259: no system proxy, frame-sized message cap.
        ws = await websockets.connect(url, **session_connect_kwargs())
    except Exception as exc:  # noqa: BLE001
        _log.debug("OBS recorder connect failed for %s: %s", url, exc)
        return None
    if not await identify(ws, settings["password"], EVENT_SUB_OUTPUTS):
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass
        _log.warning("OBS recorder: obs-websocket identify failed")
        return None
    return _WsSession(ws, on_event)


# -- per-game state ----------------------------------------------------------

class _Game:
    def __init__(self, match_id: str, queue_id: Any, game_mode: Any, mode: str,
                 attach_wall: float) -> None:
        self.match_id = match_id
        self.queue_id = queue_id
        self.game_mode = game_mode
        self.mode = mode
        self.owner = "none"
        self.attach_wall = attach_wall
        self.record_start_wall: Optional[float] = None
        self.record_stop_wall: Optional[float] = None
        self.game_end_wall: Optional[float] = None
        self.start_game_time: Optional[float] = None
        self.idle_before = False
        self.start_asked_wall = attach_wall
        self.pending_start = False
        self.doubt: _Retry | None = None  # a start nobody confirmed
        self.by_duration = False  # claimed from a status, not a STARTED event
        self.owned = False
        self.stopping = False
        self.final_reason: str | None = None  # set once the game is finalized
        self.token: Optional[str] = None
        self.output_path: Optional[str] = None
        self.record_dir: Optional[str] = None
        self.chapters_supported = False
        self.chapters_off = False
        self.pending_chapters: list[str] = []
        self.event_hw: Optional[int] = None
        self.game_end_seen = False
        self.bookmarks: list[dict] = []
        self.death_count: Optional[int] = None
        self.tracker = AlignmentTracker(record_start_wall=attach_wall)
        self.last_status: Optional[dict] = None
        self.reverify = False
        self.prev_duration: Optional[tuple[float, float]] = None
        self.stall_run = 0
        self.diag: dict = {
            "refused": None, "obs_version": None, "obs_websocket_version": None,
            "output_mode": None, "record_format": None,
            "chapters_supported": False, "chapters_created": 0,
            "chapters_failed": 0, "stall_count": 0, "ownership_lost": None,
            "started_event_missing": False, "stop_failed": None, "late_stop": None,
            "lost_start": None,
            "obs_transport_failures": 0,
            "liveclient_transport_failures": 0, "start_free_bytes": None,
            "start_rc_recorded_bytes": None, "output_path_mismatch": False,
        }


# A question to OBS that is asked again, ever more slowly.
class _Retry:
    def __init__(self) -> None:
        """Wait the first interval before the first retry."""
        self.interval = self.wait = _OWED_FIRST_TICKS

    def due(self) -> bool:
        """Count one tick; True when it is time to try again."""
        self.wait -= 1
        if self.wait > 0:
            return False
        self.interval = self.wait = min(self.interval * 2, _OWED_MAX_TICKS)
        return True


# A finalized game whose recording RC could not stop (S144-T-3341), or whose
# start is still in doubt (S144-T-3365).
class _OwedStop(_Retry):
    def __init__(self, game: _Game) -> None:
        """Remember the game."""
        super().__init__()
        self.game = game


# -- the recorder --------------------------------------------------------------

class ObsRecorder:
    """Config-gated recorder. Inputs arrive on listener callbacks (any
    thread); all OBS traffic happens inside ``tick()`` on one coroutine."""

    def __init__(self, obs_cfg: dict, *, sidecar_dir: Optional[Path] = None,
                 policy_fn: Optional[Callable[[str, Any], bool]] = None,
                 free_bytes_fn: Optional[Callable[[Any], Optional[int]]] = None,
                 rc_bytes_fn: Optional[Callable[[Path], int]] = None,
                 clock: Callable[[], float] = time.time,
                 session_factory: Optional[Callable[..., Awaitable[Any]]] = None,
                 started_timeout_s: float = 5.0) -> None:
        self._cfg = obs_cfg if isinstance(obs_cfg, dict) else {}
        rec = self._cfg.get("record") if isinstance(self._cfg.get("record"), dict) else {}
        self.enabled = record_enabled(self._cfg)
        self._lc_limit = _int_cfg(rec, "liveclient_failures_to_stop")
        self._obs_limit = _int_cfg(rec, "obs_failures_to_stop")
        self._stall_polls = _int_cfg(rec, "stall_polls")
        self.poll_s = _poll_s_cfg(rec)
        self._sidecar_dir = Path(sidecar_dir) if sidecar_dir else DEFAULT_SIDECAR_DIR
        self._policy = policy_fn or _default_policy
        self._free = free_bytes_fn or _dg.free_bytes_for
        self._rc_bytes = rc_bytes_fn or _dg.rc_recorded_bytes
        self._clock = clock
        self._factory = session_factory or _default_session_factory
        self._started_timeout = float(started_timeout_s)
        self._lock = threading.RLock()
        self._phase: Optional[str] = None
        self._session_info: dict = {}
        self._lc_data: Optional[dict] = None
        self._lc_fail = 0
        self._obs_fail = 0
        self._sess: Any = None
        self._game: Optional[_Game] = None
        self._owed: _OwedStop | None = None
        self._done: set[str] = set()
        self._disk_trip = False
        self._stop = asyncio.Event()

    # -- listener inputs (any thread) ----------------------------------------

    def on_gameflow_phase(self, payload: Any) -> None:
        if not self.enabled:
            return
        if isinstance(payload, str):
            with self._lock:
                self._set_phase(payload)

    def _set_phase(self, phase: str) -> None:
        """Store the phase; leaving a game re-arms a game without an id."""
        self._phase = phase
        if phase in END_PHASES or phase in OUT_OF_GAME_PHASES:
            # S144-T-3338: this mark used to stay for the process lifetime, so
            # only the first game without an id was ever recorded.
            self._done.discard(_NO_GAME_ID)

    def on_gameflow_session(self, payload: Any) -> None:
        if not self.enabled or not isinstance(payload, dict):
            return
        gd = payload.get("gameData") if isinstance(payload.get("gameData"), dict) else {}
        q = gd.get("queue") if isinstance(gd.get("queue"), dict) else {}
        with self._lock:
            self._session_info = {"game_id": gd.get("gameId"),
                                  "queue_id": q.get("id"),
                                  "game_mode": q.get("gameMode")}
            ph = payload.get("phase")
            if isinstance(ph, str):
                self._set_phase(ph)

    def on_liveclient_snapshot(self, snap: Any) -> None:
        if not self.enabled:
            return
        data = getattr(snap, "data", None)
        failure = getattr(snap, "failure", "") or ""
        with self._lock:
            if isinstance(data, dict):
                self._lc_data = data
                self._lc_fail = 0
            else:
                self._lc_data = None
                if failure == "transport":
                    self._lc_fail += 1
                else:
                    # A parse error or an HTTP error status proves the
                    # transport answered: it never counts toward the stop.
                    self._lc_fail = 0
            g = self._game
            if g is None or not isinstance(data, dict):
                return
            wall = self._snap_wall(snap)
            self._ingest(g, data, wall)

    def _snap_wall(self, snap: Any) -> float:
        for attr in ("ts", "fetched_at"):
            v = getattr(snap, attr, None)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                return float(v)
        return float(self._clock())

    @staticmethod
    def _events(data: dict) -> list:
        evs = (data.get("events") or {}) if isinstance(data.get("events"), dict) else {}
        out = evs.get("Events") if isinstance(evs, dict) else None
        return [e for e in out if isinstance(e, dict)] if isinstance(out, list) else []

    @staticmethod
    def _event_id(e: dict) -> Optional[int]:
        return _count(e.get("EventID"))

    @staticmethod
    def _game_time(data: dict) -> Optional[float]:
        gd = data.get("gameData") if isinstance(data.get("gameData"), dict) else {}
        return _game_s(gd.get("gameTime"))

    def _baseline(self, g: _Game, data: Optional[dict]) -> None:
        """Attach: capture the EventID high-water mark; emit nothing."""
        hw = -1
        if isinstance(data, dict):
            for e in self._events(data):
                eid = self._event_id(e)
                if eid is not None and eid > hw:
                    hw = eid
            gt = self._game_time(data)
            if gt is not None:
                g.tracker.observe(Poll(wall=g.attach_wall, game_time=gt))
            g.death_count = self._deaths(data, g.death_count)
        g.event_hw = hw

    def _deaths(self, data: dict, prev: Optional[int]) -> Optional[int]:
        me = _Operator(data)
        if not me.bare:
            return prev
        scores = me.row.get("scores") if me.row is not None else None
        deaths = _count(scores.get("deaths")) if isinstance(scores, dict) else None
        if deaths is not None:
            return deaths
        own = [me.is_victim(e) for e in self._events(data)
               if e.get("EventName") == "ChampionKill"]
        if None in own and not any(own):
            return prev  # a shared name: unknown, not zero
        return max(own.count(True), prev or 0)

    def _ingest(self, g: _Game, data: dict, wall: float) -> None:
        if g.event_hw is None:
            self._baseline(g, data)
            return
        gt = self._game_time(data)
        if gt is not None:
            g.tracker.observe(Poll(wall=wall, game_time=gt))
        g.death_count = self._deaths(data, g.death_count)
        me = _Operator(data)
        for e in sorted(self._events(data), key=lambda x: self._event_id(x) or -1):
            eid = self._event_id(e)
            if eid is None or eid <= g.event_hw:
                continue
            g.event_hw = eid
            name = str(e.get("EventName") or "")
            if name == "GameEnd":  # ends the game whatever its EventTime says
                g.game_end_seen = True
                g.game_end_wall = wall
                continue
            et = _game_s(e.get("EventTime"))
            if et is None or name in _NOT_BOOKMARKS:
                continue
            m = g.tracker.mark(game_time=et, wall=wall, key=eid, label=name)
            bm = {"event_id": eid, "name": name, "game_time": et,
                  "video_time": m["video_time"], "provisional": m["provisional"]}
            if name == "ChampionKill":
                bm["own_death"] = me.is_victim(e)
            g.bookmarks.append(bm)
            if g.chapters_supported and not g.chapters_off and g.owned:
                g.pending_chapters.append(f"{name} {_fmt_clock(et)}"[:96])

    # -- OBS events -----------------------------------------------------------

    def _on_obs_event(self, ev: dict) -> None:
        if ev.get("eventType") != "RecordStateChanged":
            return
        d = ev.get("eventData") if isinstance(ev.get("eventData"), dict) else {}
        state = d.get("outputState")
        path = d.get("outputPath") if isinstance(d.get("outputPath"), str) else None
        with self._lock:
            g = self._game
            if g is None:
                return
            if state == STARTED:
                if g.pending_start:
                    g.pending_start = False
                    now = float(self._clock())
                    # S144-T-3363: long after RC asked, it is the operator's.
                    if now - g.start_asked_wall <= REVERIFY_TOLERANCE_S:
                        g.diag["started_event_missing"] = False
                        self._claim(g, path, now)
                elif g.by_duration and g.token is None and g.owned and not g.reverify:
                    g.token = path  # the event of the start RC just claimed
                elif g.owned and path != g.token:
                    g.owned = False
                    g.diag["ownership_lost"] = "restarted_externally"
            elif state == STOPPED and g.owned and (path is None or g.token is None or path == g.token):
                g.owned = False
                g.output_path = path or g.token
                if not g.stopping:
                    g.diag["ownership_lost"] = "stopped_externally"

    def _claim(self, g: _Game, token: str | None, start_wall: float) -> None:
        """Take the recording that began at ``start_wall`` as RC's own."""
        g.owned = True
        g.owner = "rc"
        g.token = token
        g.record_start_wall = start_wall
        g.tracker.rebase(start_wall)
        if g is not self._game:
            return  # the Live Client shows another game by now
        gt = self._game_time(self._lc_data) if isinstance(self._lc_data, dict) else None
        if gt is not None:
            g.start_game_time = max(0.0, gt - (float(self._clock()) - start_wall))

    # -- OBS requests -------------------------------------------------------------

    async def _connect(self) -> Any:
        try:
            return await self._factory(self._cfg, self._on_obs_event)
        except Exception as exc:  # noqa: BLE001
            _log.debug("OBS recorder session factory failed: %s", exc)
            return None

    async def _drop_session(self) -> None:
        s, self._sess = self._sess, None
        if s is not None:
            await s.close()

    async def _req(self, rtype: str, data: Optional[dict] = None) -> Optional[dict]:
        """One request. None = TRANSPORT failure (counted). A reply carrying
        requestStatus.result false is returned as-is and is not a failure."""
        if self._sess is None:
            self._sess = await self._connect()
            if self._sess is None:
                self._obs_fail += 1
                return None
            with self._lock:
                g = self._game
                if g is not None and g.owned and not g.pending_start:
                    # events were lost while disconnected: ownership must be
                    # re-proved before RC touches this recording again
                    g.reverify = True
        d = await self._sess.request(rtype, data)
        if d is None:
            self._obs_fail += 1
            await self._drop_session()
            return None
        self._obs_fail = 0
        return d

    async def _probe_ownership(self, g: _Game) -> str | None:
        """Return ours, ended, replaced or unproven; None when OBS gave no status."""
        st = await self._req("GetRecordStatus")
        if not _ok(st):
            return None
        sd = _rdata(st)
        active, path = sd.get("outputActive"), sd.get("outputPath")
        if active is False:
            return "ended"
        if active is not True or not (g.token or g.by_duration):
            return "unproven"
        if g.token and isinstance(path, str) and path:
            # OBS writes one recording at a time: another path means RC's ended.
            return "ours" if path == g.token else "replaced"
        dur = _duration_s(sd)
        if dur is None or g.record_start_wall is None:
            return "unproven"
        skew = abs(dur - (float(self._clock()) - g.record_start_wall))
        return "ours" if skew <= REVERIFY_TOLERANCE_S else "unproven"

    async def _reverify(self, g: _Game) -> None:
        """Re-prove ownership after a reconnect; unconfirmed = not owned."""
        verdict = await self._probe_ownership(g)
        with self._lock:
            # No answer proves nothing: keep the claim and ask again.
            g.reverify = verdict is None
            if verdict in {None, "ours"} or not g.owned:
                return
            g.owned = False
            if verdict in {"ended", "replaced"}:
                g.output_path = g.token
            if verdict == "ended" and g.stopping:
                return  # OBS took RC's stop; only the answer was lost
            g.diag["ownership_lost"] = "unconfirmed_after_reconnect"
        _log.warning("OBS recorder: ownership not confirmed after reconnect; "
                     "RC will not stop this recording")

    async def _may_control(self, g: _Game) -> bool:
        """Return whether RC may act on the recording, re-proving it if needed."""
        # _req reconnects by itself, so without this the request that reopened
        # the connection reached a recording nobody had checked (S144-T-3346).
        if g.owned and (g.reverify or self._sess is None):
            await self._reverify(g)
        return g.owned and not g.reverify

    async def _lose_start(self, g: _Game) -> None:
        """Note that the connection died before RC saw its recording start."""
        with self._lock:
            # A STARTED event on a new connection may be the operator's.
            g.pending_start = False
            g.doubt = _Retry()
        g.diag["lost_start"] = "unanswered"
        _log.warning("OBS recorder: the connection was lost while starting; "
                     "OBS may be recording")
        await self._settle_start(g)

    async def _check_start(self, g: _Game) -> None:
        """Follow up, once per tick, a start OBS has not confirmed."""
        if g.pending_start and self._sess is None:
            await self._lose_start(g)
        elif g.doubt is not None and g.doubt.due():
            await self._settle_start(g)

    async def _settle_start(self, g: _Game) -> None:
        """Ask OBS once whether RC's unconfirmed start took, and claim it if so."""
        st = await self._req("GetRecordStatus")
        if not _ok(st):
            return
        sd = _rdata(st)
        active, path, dur = sd.get("outputActive"), sd.get("outputPath"), _duration_s(sd)
        now = float(self._clock())
        since = now - g.start_asked_wall
        if active is False and since <= REVERIFY_TOLERANCE_S:
            return  # OBS may still be starting
        ours = (active is True and g.idle_before and dur is not None
                and -_CLAIM_SLACK_S <= since - dur <= REVERIFY_TOLERANCE_S)
        with self._lock:
            g.doubt = None
            if ours:
                g.by_duration = True
                g.diag["refused"] = None
                self._claim(g, path if isinstance(path, str) and path else None, now - dur)
                if g.final_reason is not None:
                    g.diag["stop_failed"] = "obs_unreachable"  # until the late stop
        if ours:
            outcome = "claimed"
        else:
            outcome = "not_recording" if active is False else "unconfirmed"
        g.diag["lost_start"] = outcome
        if outcome == "unconfirmed":
            _log.warning("OBS recorder: the running recording is not proven RC's; "
                         "RC will not stop it")
        else:
            _log.info("OBS recorder: lost start of %s: %s", g.match_id, outcome)
        self._save(g)

    async def _pump(self, timeout_s: float = 0.05) -> None:
        if self._sess is not None and not await self._sess.pump(timeout_s):
            await self._drop_session()

    async def _probe_format(self, g: _Game) -> None:
        mode = _rdata(await self._req("GetProfileParameter", {
            "parameterCategory": "Output", "parameterName": "Mode"})).get("parameterValue")
        g.diag["output_mode"] = mode
        cat = "AdvOut" if str(mode or "").lower() == "advanced" else "SimpleOutput"
        fmt = None
        for name in ("RecFormat2", "RecFormat"):
            fmt = _rdata(await self._req("GetProfileParameter", {
                "parameterCategory": cat, "parameterName": name})).get("parameterValue")
            if fmt:
                break
        g.diag["record_format"] = fmt

    async def _game_capture_present(self) -> Optional[bool]:
        """True / False, or None when the active scene cannot be read."""
        cur = await self._req("GetCurrentProgramScene")
        if not _ok(cur):
            return None
        r = _rdata(cur)
        scene = r.get("currentProgramSceneName") or r.get("sceneName")
        if not isinstance(scene, str) or not scene:
            return None
        seen: set = set()

        async def walk(name: str, group: bool, depth: int) -> Optional[bool]:
            if depth > 6 or (name, group) in seen:
                return False
            seen.add((name, group))
            rt = "GetGroupSceneItemList" if group else "GetSceneItemList"
            d = await self._req(rt, {"sceneName": name})
            if not _ok(d):
                return None
            items = _rdata(d).get("sceneItems")
            if not isinstance(items, list):
                return None
            for it in items:
                if not isinstance(it, dict) or it.get("sceneItemEnabled") is False:
                    continue
                kind = str(it.get("inputKind") or "")
                if kind.startswith(GAME_CAPTURE_KIND):
                    return True
                child = it.get("sourceName")
                if not isinstance(child, str):
                    continue
                if it.get("isGroup") is True:
                    sub = await walk(child, True, depth + 1)
                elif it.get("sourceType") == "OBS_SOURCE_TYPE_SCENE":
                    sub = await walk(child, False, depth + 1)
                else:
                    continue
                if sub is None or sub:
                    return sub
            return False

        return await walk(scene, False, 0)

    async def _begin(self, info: dict, data: Optional[dict]) -> None:
        now = float(self._clock())
        gd = data.get("gameData") if isinstance(data, dict) else None
        mode = _mode_key(info.get("game_mode") or
                         (gd.get("gameMode") if isinstance(gd, dict) else None))
        queue = info.get("queue_id")
        mid = _safe_match_id(info.get("game_id"), now)
        try:
            allowed = bool(self._policy(mode, queue))
        except Exception:  # noqa: BLE001
            allowed = False
        if not allowed:
            _log.info("OBS recorder: %s queue %s not opted in; not recording", mode, queue)
            return
        g = _Game(mid, queue, info.get("game_mode"), mode, now)
        with self._lock:
            self._game = g
            self._lc_fail = 0
            self._baseline(g, self._lc_data)
        self._obs_fail = 0
        self._disk_trip = False

        st = await self._req("GetRecordStatus")
        if not _ok(st):
            g.diag["refused"] = "obs_unreachable" if st is None else "record_status_error"
            self._write_sidecar(g, "recording")
            return
        sd = _rdata(st)
        g.idle_before = sd.get("outputActive") is False
        if g.idle_before:
            self._settle_owed("already_ended")
        if sd.get("outputActive") is True:
            g.owner = "operator"
            dur = _duration_s(sd) or 0.0
            with self._lock:
                g.record_start_wall = now - dur
                g.tracker = AlignmentTracker(record_start_wall=now - dur)
            self._write_sidecar(g, "recording")
            return

        ver = _rdata(await self._req("GetVersion"))
        g.diag["obs_version"] = ver.get("obsVersion")
        g.diag["obs_websocket_version"] = ver.get("obsWebSocketVersion")
        await self._probe_format(g)
        g.chapters_supported = bool(
            _version_tuple(ver.get("obsWebSocketVersion")) >= CHAPTER_MIN_WS
            and str(g.diag["record_format"] or "").lower() in HYBRID_FORMATS)
        g.diag["chapters_supported"] = g.chapters_supported

        gc = await self._game_capture_present()
        if gc is not False:
            g.diag["refused"] = ("game_capture_in_active_scene" if gc
                                 else "scene_probe_failed")
            _log.warning("OBS recorder refused to start: %s", g.diag["refused"])
            self._write_sidecar(g, "recording")
            return

        rd = _rdata(await self._req("GetRecordDirectory")).get("recordDirectory")
        g.record_dir = rd if isinstance(rd, str) and rd else None
        free = self._free(g.record_dir) if g.record_dir else None
        try:
            rc_bytes = int(self._rc_bytes(self._sidecar_dir))
        except Exception:  # noqa: BLE001
            rc_bytes = 0
        g.diag["start_free_bytes"] = free
        g.diag["start_rc_recorded_bytes"] = rc_bytes
        ok, why = _dg.start_precondition(free, rc_bytes)
        if not ok:
            g.diag["refused"] = f"disk: {why}"
            _log.warning("OBS recorder refused to start: %s", g.diag["refused"])
            self._write_sidecar(g, "recording")
            return

        await self._start_recording(g)

    async def _start_recording(self, g: _Game) -> None:
        """Send StartRecord and wait for the STARTED event that proves it RC's."""
        with self._lock:
            g.pending_start = True
            g.start_asked_wall = float(self._clock())
        r = await self._req("StartRecord")
        if r is not None and not _ok(r):
            with self._lock:
                # S144-T-3364: a STARTED event read before the refusal was the
                # operator's recording, not RC's.
                g.pending_start = g.owned = False
                g.owner, g.token = "none", None
                g.record_start_wall = g.start_game_time = None
                g.tracker.rebase(g.attach_wall)
            g.diag["refused"] = "start_failed"
            self._write_sidecar(g, "recording")
            return
        deadline = time.monotonic() + self._started_timeout
        while time.monotonic() < deadline and self._sess is not None:
            with self._lock:
                if not g.pending_start:
                    break
            await self._pump(0.1)
        with self._lock:
            if g.pending_start:
                # Late STARTED events still claim ownership; until then RC
                # owns nothing and will never stop anything.
                g.diag["started_event_missing"] = True
                if r is None:
                    g.diag["refused"] = "start_no_ack"
        if g.pending_start and self._sess is None:
            await self._lose_start(g)
        _log.info("OBS recorder: start requested (owner=%s token=%s)", g.owner, g.token)
        self._write_sidecar(g, "recording")

    async def _poll_status(self, g: _Game) -> None:
        st = await self._req("GetRecordStatus")
        if not _ok(st):
            return
        sd = _rdata(st)
        g.last_status = sd
        now = float(self._clock())
        dur = _duration_s(sd)
        if dur is None:
            return
        prev, g.prev_duration = g.prev_duration, (now, dur)
        if prev is None:
            return
        dwall, dvid = now - prev[0], dur - prev[1]
        if dwall < 1.0:
            return
        if dvid < 0.5 * dwall:
            g.stall_run += 1
            if g.stall_run == self._stall_polls:
                g.diag["stall_count"] += 1
                _log.warning("OBS recorder: capture stall (duration +%.1fs over %.1fs)",
                             dvid, dwall)
        else:
            g.stall_run = 0

    async def _flush_chapters(self, g: _Game) -> None:
        with self._lock:
            names, g.pending_chapters = g.pending_chapters, []
        for name in names:
            if g.chapters_off or not await self._may_control(g):
                return
            d = await self._req("CreateRecordChapter", {"chapterName": name})
            if _ok(d):
                g.diag["chapters_created"] += 1
            elif d is not None:
                # degrade silently: the sidecar stays the source of truth
                g.diag["chapters_failed"] += 1
                g.chapters_off = True

    def _stop_reason(self, g: _Game) -> Optional[str]:
        with self._lock:
            phase, lc_fail, end_seen = self._phase, self._lc_fail, g.game_end_seen
        if self._disk_trip:
            return "disk_guard"
        if phase in END_PHASES:
            return "end_of_game"
        if end_seen:
            return "game_end_event"
        if phase in OUT_OF_GAME_PHASES:
            return "left_game"
        if lc_fail >= self._lc_limit:
            return "liveclient_transport_failures"
        if g.owner == "rc" and self._obs_fail >= self._obs_limit:
            return "obs_transport_failures"
        return None

    async def _finish(self, g: _Game, reason: str) -> None:
        g.diag["liveclient_transport_failures"] = self._lc_fail
        g.diag["obs_transport_failures"] = self._obs_fail
        if g.doubt is not None:
            await self._settle_start(g)
        if g.owner == "rc" and g.owned:
            await self._stop_recording(g, reason)
        elif g.doubt is not None:
            self._owed = _OwedStop(g)
        g.record_stop_wall = float(self._clock())
        self._write_sidecar(g, "final", reason)
        g.final_reason = reason
        with self._lock:
            self._game = None
            if g.match_id.startswith("unknown-") and self._phase == PHASE_IN_GAME:
                # The id can arrive after the start: never record this game twice.
                self._done.add(_game_key(self._session_info.get("game_id")) or _NO_GAME_ID)
        self._disk_trip = False
        await self._drop_session()
        _log.info("OBS recorder: finalized %s (%s)", g.match_id, reason)

    async def _stop_recording(self, g: _Game, reason: str) -> None:
        """Stop RC's recording, or keep the stop owed when OBS does not confirm."""
        r, why = None, "obs_unreachable"
        # S144-T-3340: one lost connection must not leave OBS recording with
        # nobody to stop it, so an unanswered stop is sent once more.
        for _ in range(0 if reason == "obs_transport_failures" else 2):
            if not await self._may_control(g):
                break
            g.stopping = True
            r = await self._req("StopRecord")
            if r is not None:
                break
            why = "no_answer"
        if _ok(r):
            p = _rdata(r).get("outputPath")
            if isinstance(p, str) and p:
                if g.token and p != g.token:
                    g.diag["output_path_mismatch"] = True
                g.output_path = p
            await self._pump(0.2)
            with self._lock:
                g.owned = False
        elif g.owned:
            g.diag["stop_failed"] = why if r is None else "refused"
            self._owed = _OwedStop(g)
            _log.warning("OBS recorder: OBS did not confirm the stop (%s); it may "
                         "still be recording", g.diag["stop_failed"])

    async def _retry_owed_stop(self) -> None:
        """Try the owed stop once; a recording not proven RC's is let go."""
        owed = self._owed
        if owed is None:
            return
        if owed.game.doubt is not None:
            await self._settle_start(owed.game)
            if not owed.game.owned:
                if owed.game.doubt is None:
                    self._owed = None
                return
        verdict = await self._probe_ownership(owed.game)
        if verdict in {"ended", "replaced"}:
            self._settle_owed("already_ended")
        elif verdict == "unproven":
            self._settle_owed("unconfirmed")
        elif verdict == "ours":
            r = await self._req("StopRecord")
            if _ok(r):
                p = _rdata(r).get("outputPath")
                self._settle_owed("stopped", p if isinstance(p, str) else None)

    def _settle_owed(self, outcome: str, path: str | None = None) -> None:
        """Record how the owed stop ended and forget it."""
        owed, self._owed = self._owed, None
        if owed is None:
            return
        g = owed.game
        if g.doubt is not None:  # the next game found OBS idle
            g.doubt = None
            g.diag["lost_start"] = "not_recording"
            self._save(g)
            return
        g.diag["late_stop"] = outcome
        if outcome == "unconfirmed":
            _log.warning("OBS recorder: the recording of %s is not proven RC's any more; "
                         "RC will not stop it", g.match_id)
        else:
            g.output_path = path or g.token
            g.diag["stop_failed"] = None
            if outcome == "stopped":
                g.record_stop_wall = float(self._clock())
            _log.info("OBS recorder: late stop of %s: %s", g.match_id, outcome)
        self._save(g)

    # -- sidecar -------------------------------------------------------------------

    def _save(self, g: _Game) -> None:
        """Write the sidecar of a game that may already be finalized."""
        self._write_sidecar(g, "recording" if g.final_reason is None else "final",
                            g.final_reason)

    def _merge_finalized(self, g: _Game, body: dict) -> dict:
        """Return the sidecar on disk with only what RC learned since."""
        try:
            doc = json.loads((self._sidecar_dir / f"{g.match_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return body
        if not isinstance(doc, dict):
            return body
        # Others add to a finalized sidecar (the death reel): keep that.
        return {**doc, **{k: body[k] for k in _LATE_KEYS}}

    def _write_sidecar(self, g: _Game, status: str, stop_reason: Optional[str] = None) -> None:
        with self._lock:
            res = g.tracker.resolve()
            bms = []
            for b in g.bookmarks:
                r = dict(b)
                if status == "final":
                    r["video_time"] = g.tracker.video_time_for(b["game_time"])
                    r["provisional"] = False
                bms.append(r)
            body = {
                "schema": SIDECAR_SCHEMA,
                "status": status,
                "match_id": g.match_id,
                "queue_id": g.queue_id,
                "game_mode": g.game_mode,
                "mode": g.mode,
                "owner": g.owner,
                "obs_output_path": g.output_path if g.owner == "rc" else None,
                "ownership_token": g.token,
                "game_time_offset_s": res["game_time_offset_s"],
                "alignment": {k: res[k] for k in ("proven", "method", "anchors")},
                "start_game_time_s": g.start_game_time,
                "wall": {"attach": g.attach_wall, "record_start": g.record_start_wall,
                         "record_stop": g.record_stop_wall, "game_end": g.game_end_wall},
                "stop_reason": stop_reason,
                "death_count": g.death_count,
                "bookmarks": bms,
                "diagnostics": dict(g.diag),
            }
        if g.final_reason is not None:
            body = self._merge_finalized(g, body)
        try:
            _atomic_write_json(self._sidecar_dir / f"{g.match_id}.json", body)
        except OSError as exc:
            _log.warning("OBS recorder sidecar write failed: %s", exc)

    # -- tick / loop -----------------------------------------------------------------

    async def tick(self) -> None:
        if not self.enabled:
            return
        with self._lock:
            phase = self._phase
            info = dict(self._session_info)
            data = self._lc_data
            g = self._game
        key = _game_key(info.get("game_id")) or _NO_GAME_ID
        starting = (g is None and phase == PHASE_IN_GAME and isinstance(data, dict)
                    and key not in self._done)
        # A new game cannot be recorded while the old recording still runs.
        if self._owed is not None and (self._owed.due() or starting):
            await self._retry_owed_stop()
            if g is None:
                await self._drop_session()
        if g is None:
            if not starting:
                return
            self._done.add(key)
            await self._begin(info, data)
            return
        await self._pump()
        await self._check_start(g)
        if g.owner == "rc" and g.owned:
            await self._poll_status(g)
            if g.reverify:
                await self._reverify(g)
            await self._flush_chapters(g)
        reason = self._stop_reason(g)
        if reason:
            await self._finish(g, reason)

    # -- disk guard glue (its own producer; never touches the socket) ----------

    def ownership(self) -> tuple:
        with self._lock:
            g = self._game
            return (bool(g and g.owner == "rc" and g.owned), False)

    async def _guard_status(self) -> Optional[dict]:
        with self._lock:
            g = self._game
            return dict(g.last_status) if g and g.last_status else None

    def _guard_record_dir(self) -> Optional[str]:
        with self._lock:
            g = self._game
            return g.record_dir if g else None

    async def request_disk_stop(self, actions: dict) -> None:
        """Disk-guard stop hook. Only flags a stop for an RC-owned recording;
        the next tick sends StopRecord on the recorder's own coroutine."""
        if isinstance(actions, dict) and actions.get("stop_record") and self.ownership()[0]:
            self._disk_trip = True

    def make_disk_guard(self, **kw: Any) -> _dg.DiskGuard:
        return _dg.DiskGuard(status_fn=self._guard_status,
                             record_dir_fn=self._guard_record_dir,
                             ownership_fn=self.ownership,
                             stop_fn=self.request_disk_stop, **kw)

    def stop(self) -> None:
        self._stop.set()

    async def close(self) -> None:
        await self._drop_session()

    async def run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001
                _log.warning("OBS recorder tick failed: %s", exc)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.poll_s)
            except (asyncio.TimeoutError, TimeoutError):
                pass
        await self.close()


# -- production wiring -----------------------------------------------------------

_LCU_URIS = ("/lol-gameflow/v1/gameflow-phase", "/lol-gameflow/v1/session")
_LCU_RESCAN_S = 30.0

_recorder: Optional[ObsRecorder] = None
_handle: Any = None
_install_lock = threading.Lock()


def _lcu_credentials() -> Optional[tuple]:
    """(port, password) from the League lockfile, read only. Discovery paths
    and parsing are the frozen lcu/lcu_client.py's own (imported, not
    re-implemented, and its connect() is not called so its log state machine
    is untouched)."""
    try:
        from lcu.lcu_client import _LOCKFILE_PATHS, _parse_lockfile_fields
    except Exception:  # noqa: BLE001
        return None
    for lf in _LOCKFILE_PATHS:
        try:
            if lf.exists():
                return _parse_lockfile_fields(lf.read_text(encoding="utf-8"))
        except (OSError, IndexError, ValueError, UnicodeDecodeError):
            continue
    return None


async def _lcu_supervisor(rec: ObsRecorder) -> None:
    """Keep one core/lcu_events.py bus subscribed for the recorder,
    re-created when the lockfile credentials rotate."""
    from core.game_host import GAME_HOST
    from core.lcu_events import LcuEventBus
    bus = None
    task = None
    creds = None
    while not rec._stop.is_set():
        # A raise here would leave this coroutine, and _main's gather would
        # then end the recorder and its disk guard with it (S144-P-365): a
        # lockfile with a non-numeric port makes LcuEventBus() raise
        # ValueError. Log the pass and try again at the next rescan.
        try:
            cur = _lcu_credentials()
            if cur != creds or (task is not None and task.done()):
                if bus is not None:
                    bus.stop()
                bus, task, creds = None, None, cur
                if cur is not None:
                    bus = LcuEventBus(GAME_HOST, cur[0], cur[1])
                    bus.subscribe(_LCU_URIS[0], rec.on_gameflow_phase)
                    bus.subscribe(_LCU_URIS[1], rec.on_gameflow_session)
                    task = asyncio.ensure_future(bus.run())
        except Exception as exc:  # noqa: BLE001
            _log.warning(
                "OBS recorder: LCU supervisor pass failed (%s); retrying",
                type(exc).__name__,
            )
            if bus is not None:
                try:
                    bus.stop()
                except Exception:  # noqa: BLE001
                    pass
            bus, task, creds = None, None, None
        try:
            await asyncio.wait_for(rec._stop.wait(), timeout=_LCU_RESCAN_S)
        except (asyncio.TimeoutError, TimeoutError):
            pass
    if bus is not None:
        bus.stop()


async def _main(rec: ObsRecorder) -> None:
    guard = rec.make_disk_guard()
    try:
        await asyncio.gather(rec.run(), guard.run(), _lcu_supervisor(rec))
    finally:
        guard.stop()


def start_background(obs_cfg: Optional[dict] = None) -> bool:
    """Start the recorder if ``obs.record.enabled`` is true. Returns True when
    a recorder was started. Default OFF: returns False and does nothing."""
    global _recorder, _handle
    cfg = obs_cfg if obs_cfg is not None else _load_obs_config()
    if not record_enabled(cfg):
        return False
    with _install_lock:
        if _recorder is not None:
            return False
        rec = ObsRecorder(cfg)
        try:
            from core import liveclient_cache
            liveclient_cache.add_listener(rec.on_liveclient_snapshot)
        except Exception as exc:  # noqa: BLE001
            _log.warning("OBS recorder: liveclient listener failed: %s", exc)
            return False
        try:
            from app._loop import get_loop as _get_loop
            sched = _get_loop()
        except Exception:  # noqa: BLE001
            sched = None
        if sched is not None:
            _handle = sched.spawn_task(_main(rec))
        else:
            def _run() -> None:
                try:
                    asyncio.run(_main(rec))
                except Exception:  # noqa: BLE001
                    _log.exception("OBS recorder loop crashed")
            _handle = threading.Thread(target=_run, name="obs-recorder", daemon=True)
            _handle.start()
        _recorder = rec
    _log.info("OBS recorder enabled (sidecars -> %s)", DEFAULT_SIDECAR_DIR)
    return True


def install_if_enabled() -> bool:
    """Optional-tap entry point (core/liveclient_cache.py). Default OFF."""
    try:
        cfg = _load_obs_config()
        if not record_enabled(cfg):
            return False
        return bool(start_background(cfg))
    except Exception as exc:  # noqa: BLE001
        _log.debug("OBS recorder install failed: %s", exc)
        return False
