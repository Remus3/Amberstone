"""core/obs_frame_source.py - sync facade over the OBS-WS frame lane.

ZOI orchestration plan spec O (2026-07-05): OBS Game Capture is
OCCLUSION-PROOF (it captures the game surface even when the RC overlay
sits on top), so an OBS `GetSourceScreenshot` frame is a strictly better
CV input than the full-desktop GDI BitBlt. This module is the ONE sync
entry point the vision pipeline calls:

    from core.obs_frame_source import get_obs_frame
    raw = get_obs_frame()          # raw JPEG bytes or None

Config-gated via the `obs` block in config/coach_settings.json (see
core/obs_publisher.py for the full documented shape):

    "obs": { ..., "frame_source": false, "frame_source_name": "Game Capture",
             "frame_timeout_s": 1.5, "frame_width": 0, "frame_max_age_s": 3.0 }

DEFAULT OFF: with `frame_source` false or absent (or the whole obs block
absent, or the config unreadable) `get_obs_frame` returns None without
touching the network - consumers fall back to their existing GDI path
byte-identically.

Fail-soft contract (repo-wide for new pure modules): NEVER raises on any
input or environment state (OBS down, not identified, corrupt config,
malformed payloads) - degrades to None. Never blocks the caller beyond
roughly the configured timeout: the one-shot fetch runs on a daemon
worker thread that is abandoned (not joined further) if it overruns.

Fast path: when the OBS publisher loop is running with the flag on it
keeps a frame warm every tick (core.obs_publisher keep-warm slot);
`get_obs_frame` serves that slot when fresh and only pays a one-shot
connect+identify+screenshot round-trip when the slot is cold.

Failure split (RM-1214): None still means "no frame", but a caller that
passes `on_failure=` learns WHY a flag-on fetch failed - one reason from
`OBS_FETCH_FAILURES` - while an OBS reply that simply carries no frame
reports nothing. Without the callback the contract is unchanged.
RM-1215: an OBS reply with no frame now names its reason too (no reply,
source missing, request refused, bad payload), so only a grab that names
no reason at all still reports nothing.

s144 true-audit (S144-T-911..918), every bound below measured, not assumed:
  * the round trip never goes through a system proxy (`proxy=None`); an
    HTTP_PROXY in the environment used to carry the loopback hop to OBS
    through that proxy and fail every fetch;
  * a reply may be up to `_MAX_MESSAGE_BYTES`: the websockets default of
    1 MiB closed the connection on a native-resolution screenshot;
  * `frame_timeout_s` and a caller's `timeout_s` are finite and clamped to
    [_MIN_TIMEOUT_S, _MAX_TIMEOUT_S]; junk or non-finite reads the default;
  * `frame_max_age_s` is finite and clamped to [0, _MAX_AGE_CAP_S], so an
    old keep-warm frame (a previous game's) is never served as current;
  * host, port, password and width are validated before any connect - a
    junk host or port is the "error" reason with no network touched, a
    JSON-integer password is its decimal text, a junk width is native;
  * only a JSON `true` turns `frame_source` on (fail-closed: the string
    "false" used to turn it ON);
  * at most `_MAX_INFLIGHT` one-shot workers run at once; a call past the
    cap reports "timeout" at once instead of stacking another thread, and
    an abandoned worker's closing handshake waits `_CLOSE_TIMEOUT_S`.

ASCII only (repo hard rule). No em-dashes.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import math
import re
import threading
import time

_log = logging.getLogger("rc.obs_frame_source")

_DEFAULT_TIMEOUT_S = 1.5
_DEFAULT_MAX_AGE_S = 3.0
_JOIN_GRACE_S = 0.75      # extra headroom over timeout_s when joining the worker
_CFG_TTL_S = 5.0          # config re-read cadence (disk JSON is cheap but not free)

# S144-T-913 / 914: config and caller numbers are clamped, never taken raw.
_MIN_TIMEOUT_S = 0.05
_MAX_TIMEOUT_S = 5.0      # the publisher's own handshake bound is 5 s
_MAX_AGE_CAP_S = 30.0
_OPEN_TIMEOUT_CAP_S = 4.0  # same opening-handshake bound as the publisher loop
# S144-T-917 / 918: abandoned workers are capped and die quickly.
_MAX_INFLIGHT = 2
_CLOSE_TIMEOUT_S = 1.0
# S144-T-912: a native-resolution JPEG, base64-encoded inside JSON, passes
# the websockets default 1 MiB cap; 32 MiB still bounds a hostile peer.
_MAX_MESSAGE_BYTES = 32 * 1024 * 1024
# S144-P-1259: the long-lived publisher / recorder sessions keep their 4 s open.
_SESSION_OPEN_TIMEOUT_S = 4.0
_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 4455
_DEFAULT_SOURCE = "Game Capture"
# S144-P-1257: the publisher loop's own obs keys (core/obs_publisher.py).
_DEFAULT_TEXT_SOURCE = "RC State"
_DEFAULT_INTERVAL_S = 2.0
_MIN_INTERVAL_S = 0.5     # 0 or a negative interval would spin the loop
_MAX_INTERVAL_S = 60.0    # a longer sleep would also hold off stop()
_HOSTNAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}")

# RM-1214: why a flag-on get_obs_frame returned None. "ws_error" = the
# websocket round trip raised (OBS down, refused, closed, identify timed
# out); "auth" = OBS answered but the identify handshake failed; "timeout"
# = the one-shot worker overran its join and was abandoned; "error" = any
# other exception inside the facade. RM-1215 adds the GetSourceScreenshot
# reasons from core.obs_publisher.GRAB_FAILURES (no_reply, source_missing,
# request_failed, bad_payload), so an OBS reply with no frame says why.
# vision_server._stats.OBS_LANE_FAILURES carries every one of these.
OBS_FETCH_FAILURES = ("ws_error", "auth", "timeout", "error",
                      "no_reply", "source_missing", "request_failed",
                      "bad_payload")


class _FetchFailure:
    """Falsy marker `_fetch_async` / `_fetch_once` return instead of None
    when the fetch FAILED, so `get_obs_frame` can tell a failure from "OBS
    had no frame". Never leaves this module: get_obs_frame turns it into None."""

    __slots__ = ("reason",)

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return f"_FetchFailure({self.reason!r})"


def _notify(on_failure, reason: str) -> None:
    """Hand `reason` to the caller's hook; a raising hook is swallowed."""
    if on_failure is None:
        return
    try:
        on_failure(reason)
    except Exception:  # noqa: BLE001 - the facade never raises
        _log.debug("obs frame on_failure hook raised", exc_info=True)


def _finite(raw, default: float) -> float:
    """`raw` as a finite float, else `default`. A bool is junk, not 0/1."""
    if isinstance(raw, bool):
        return default
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return default
    return val if math.isfinite(val) else default


def _clamp_timeout(raw) -> float:
    """S144-T-913: a fetch timeout in [_MIN_TIMEOUT_S, _MAX_TIMEOUT_S]."""
    val = _finite(raw, _DEFAULT_TIMEOUT_S)
    return min(max(_MIN_TIMEOUT_S, val), _MAX_TIMEOUT_S)


def _clamp_max_age(raw) -> float:
    """S144-T-914: a keep-warm max age in [0, _MAX_AGE_CAP_S]."""
    val = _finite(raw, _DEFAULT_MAX_AGE_S)
    return min(max(0.0, val), _MAX_AGE_CAP_S)


def _flag_on(cfg) -> bool:
    """S144-T-916: only a JSON `true` turns the frame source on."""
    return isinstance(cfg, dict) and cfg.get("frame_source") is True


def _host_part(raw) -> "str | None":
    """URL host part for a configured host, or None when it is unusable.
    A hostname or IPv4 literal stays as written; an IPv6 literal (with or
    without brackets) is bracketed. Anything that could re-shape the URL
    (a slash, an "@", whitespace, a query) is refused."""
    if not isinstance(raw, str):
        return None
    host = raw
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if ":" in host:
        try:
            return f"[{ipaddress.IPv6Address(host).compressed}]"
        except ValueError:
            return None
    if _HOSTNAME_RE.fullmatch(host):
        return host
    return None


def _port_number(raw) -> "int | None":
    """A TCP port 1..65535 from an int, an integral float or a digit string."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, float):
        if not (math.isfinite(raw) and raw.is_integer()):
            return None
        raw = int(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if not (text.isascii() and text.isdigit()):
            return None
        raw = int(text)
    if not isinstance(raw, int) or not 1 <= raw <= 65535:
        return None
    return raw


def _password_text(raw) -> str:
    """The OBS password as text. A JSON integer (an all-digit password typed
    without quotes) is its decimal text; null and any other shape is no
    password, so a password-protected OBS refuses the identify ("auth")."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, int) and not isinstance(raw, bool):
        return str(raw)
    return ""


def _frame_width(raw) -> int:
    """Requested screenshot width; junk, non-finite or negative is 0 (native)."""
    if isinstance(raw, bool):
        return 0
    try:
        width = int(raw or 0)
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, width)


def _conn_params(cfg: dict) -> "tuple[str, str, str, int] | None":
    """(url, password, source name, width) from the obs block, or None when
    the host or port is unusable (S144-T-915) - checked before any connect."""
    host = _host_part(cfg.get("host", _DEFAULT_HOST))
    port = _port_number(cfg.get("port", _DEFAULT_PORT))
    if host is None or port is None:
        return None
    source = cfg.get("frame_source_name")
    if not isinstance(source, str) or not source.strip():
        source = _DEFAULT_SOURCE
    return (f"ws://{host}:{port}", _password_text(cfg.get("password", "")),
            source, _frame_width(cfg.get("frame_width", 0)))


def loop_settings(cfg: object) -> dict | None:
    """Return the publisher loop's vetted obs settings, or None for an unusable block, host or port (S144-P-1257)."""
    # One parse for core/obs_publisher.py OBSPublisher._async_loop, built on
    # the helpers this facade vets its own config with: the host and port as
    # _conn_params reads them, a JSON true for frame_source (_flag_on), a
    # clamped frame timeout and a finite interval in
    # [_MIN_INTERVAL_S, _MAX_INTERVAL_S]. The recorder's session factory
    # in core/obs_recorder.py takes its url and password from here as well,
    # per S144-P-1258.
    if not isinstance(cfg, dict):
        return None
    params = _conn_params(cfg)
    if params is None:
        return None
    url, password, frame_source_name, frame_width = params
    source = cfg.get("source_name")
    if not isinstance(source, str) or not source.strip():
        source = _DEFAULT_TEXT_SOURCE
    interval = _finite(cfg.get("interval_s", _DEFAULT_INTERVAL_S), _DEFAULT_INTERVAL_S)
    return {
        "url": url,
        "password": password,
        "source_name": source,
        "interval_s": min(max(_MIN_INTERVAL_S, interval), _MAX_INTERVAL_S),
        "frame_source_on": _flag_on(cfg),
        "frame_source_name": frame_source_name,
        "frame_width": frame_width,
        "frame_timeout_s": _clamp_timeout(cfg.get("frame_timeout_s", _DEFAULT_TIMEOUT_S)),
    }


def _connect_kwargs(timeout_s) -> dict:
    """websockets.connect options for the one-shot round trip (S144-T-911,
    912, 918): no system proxy, a frame-sized message cap, a bounded open
    and a short close so an abandoned worker does not linger."""
    return {
        "open_timeout": min(_clamp_timeout(timeout_s), _OPEN_TIMEOUT_CAP_S),
        "close_timeout": _CLOSE_TIMEOUT_S,
        "max_size": _MAX_MESSAGE_BYTES,
        "proxy": None,
    }


# S144-P-1259 (S144-T-919 network half): the publisher loop and the recorder
# connect with no system proxy and the frame-sized message cap, as the
# one-shot round trip does, since the keep-warm grab pulls a screenshot over
# the publisher's session. The open stays bounded at the 4 s both callers
# already used.
def session_connect_kwargs() -> dict:
    """Return websockets.connect options for a long-lived OBS session."""
    return {
        "open_timeout": _SESSION_OPEN_TIMEOUT_S,
        "max_size": _MAX_MESSAGE_BYTES,
        "proxy": None,
    }


_inflight_lock = threading.Lock()
_inflight = 0


def _inflight_count() -> int:
    """How many one-shot workers are running now (S144-T-917)."""
    with _inflight_lock:
        return _inflight


def _take_slot() -> bool:
    """Claim one of the `_MAX_INFLIGHT` worker slots; False when all are taken."""
    global _inflight
    with _inflight_lock:
        if _inflight >= _MAX_INFLIGHT:
            return False
        _inflight += 1
        return True


def _release_slot() -> None:
    """Give a worker slot back (the worker's own `finally`)."""
    global _inflight
    with _inflight_lock:
        _inflight = max(0, _inflight - 1)


_cfg_lock = threading.Lock()
_cfg_cache: dict = {"cfg": None, "mono": 0.0}


def _get_obs_cfg() -> dict:
    """TTL-cached `obs` config block. {} on any failure (fail-soft)."""
    now = time.monotonic()
    with _cfg_lock:
        cached = _cfg_cache["cfg"]
        if cached is not None and (now - _cfg_cache["mono"]) < _CFG_TTL_S:
            return cached
    try:
        from core.obs_publisher import _load_obs_config
        cfg = _load_obs_config()
        if not isinstance(cfg, dict):
            cfg = {}
    except Exception:  # noqa: BLE001
        cfg = {}
    with _cfg_lock:
        _cfg_cache.update(cfg=cfg, mono=now)
    return cfg


def _reset_for_tests() -> None:
    """Test helper: drop the cached config so monkeypatched loaders apply."""
    with _cfg_lock:
        _cfg_cache.update(cfg=None, mono=0.0)


def obs_frame_source_enabled() -> bool:
    """True only when config `obs.frame_source` is JSON `true` (S144-T-916).
    Fail-CLOSED: any other value, a string included, is off."""
    try:
        return _flag_on(_get_obs_cfg())
    except Exception:  # noqa: BLE001
        return False


def get_obs_frame(timeout_s: "float | None" = None,
                  on_failure=None) -> "bytes | None":
    """Return the latest OBS source frame as raw image bytes (JPEG), or None.

    None when: the `obs.frame_source` flag is off/absent (DEFAULT), OBS is
    down or not identified, the request times out, or anything else goes
    wrong. Never raises; never blocks much past `timeout_s` (default from
    config `frame_timeout_s`, else 1.5s).

    `on_failure` (RM-1214, optional): called with one reason from
    `OBS_FETCH_FAILURES` when the None is a FAILURE; never called for the
    flag off, a served frame, or a grab that returned nothing and named no
    reason. An OBS reply without a frame is a failure since RM-1215 and
    names its `GRAB_FAILURES` reason. A raising hook is swallowed.

    `timeout_s` and the config numbers are clamped (S144-T-913 / 914): a
    junk or non-finite value reads the default, a huge one the cap.
    """
    try:
        cfg = _get_obs_cfg()
        if not _flag_on(cfg):
            return None
        if timeout_s is None:
            timeout_s = cfg.get("frame_timeout_s", _DEFAULT_TIMEOUT_S)
        timeout_s = _clamp_timeout(timeout_s)
        max_age_s = _clamp_max_age(
            cfg.get("frame_max_age_s", _DEFAULT_MAX_AGE_S))
        from core import obs_publisher as _pub
        data = _pub.peek_frame(max_age_s=max_age_s)
        if data:
            return data
        got = _fetch_once(cfg, timeout_s)
        if isinstance(got, _FetchFailure):
            _notify(on_failure, got.reason)
            return None
        return got
    except Exception:  # noqa: BLE001
        _notify(on_failure, "error")
        return None


def _fetch_once(cfg: dict, timeout_s: float) -> "bytes | _FetchFailure | None":
    """One-shot synchronous fetch: run the async round-trip on a private
    daemon thread with its own event loop so this works from ANY caller
    thread (including the AppLoop's own asyncio thread) and can never wedge
    the caller - an overrunning worker is abandoned, not awaited.

    Returns bytes, None (OBS answered with no frame) or a `_FetchFailure`
    (RM-1214): "timeout" for an abandoned worker, "error" when the worker
    or the thread machinery raised, else the round trip's own reason.

    S144-T-917: at most `_MAX_INFLIGHT` workers run at once. While that
    many are still running (OBS hung, earlier workers abandoned) the call
    reports "timeout" at once instead of stacking another thread."""
    timeout_s = _clamp_timeout(timeout_s)
    if not _take_slot():
        _log.debug("OBS frame fetch: %d one-shot workers still running",
                   _MAX_INFLIGHT)
        return _FetchFailure("timeout")
    box: dict = {}

    def _worker() -> None:
        try:
            box["data"] = asyncio.run(_fetch_async(cfg, timeout_s))
        except Exception:  # noqa: BLE001
            box["data"] = _FetchFailure("error")
        finally:
            _release_slot()

    try:
        t = threading.Thread(target=_worker, name="obs-frame-oneshot",
                             daemon=True)
        t.start()
    except Exception:  # noqa: BLE001 - any start failure must free the slot
        _release_slot()
        return _FetchFailure("error")
    t.join(timeout=timeout_s + _JOIN_GRACE_S)
    if "data" not in box:
        return _FetchFailure("timeout" if t.is_alive() else "error")
    return box["data"]


async def _fetch_async(cfg: dict,
                       timeout_s: float) -> "bytes | _FetchFailure | None":
    """Connect, identify (OBS-WS v5 handshake incl. auth), grab one
    GetSourceScreenshot. Returns raw bytes, None when the grab returned
    nothing and named no reason, or a `_FetchFailure` - "auth" for a failed
    identify, "ws_error" when the round trip raised (RM-1214), or the
    grab's own `GRAB_FAILURES` reason (RM-1215: no_reply, source_missing,
    request_failed, bad_payload); a success also warms the keep-warm slot
    (inside grab_source_screenshot).

    S144-T-915: an unusable host or port is "error" before any connect."""
    timeout_s = _clamp_timeout(timeout_s)
    try:
        params = _conn_params(cfg)
    except (AttributeError, TypeError):  # a non-dict cfg; never raises
        params = None
    if params is None:
        _log.debug("OBS frame fetch: unusable host or port in the obs config")
        return _FetchFailure("error")
    url, password, source, width = params
    try:
        import websockets

        from core import obs_publisher as _pub
        async with websockets.connect(url, **_connect_kwargs(timeout_s)) as ws:
            ok = await asyncio.wait_for(
                _pub.OBSPublisher()._identify(ws, password),
                timeout=timeout_s)
            if not ok:
                _log.debug("OBS frame fetch: identify failed")
                return _FetchFailure("auth")
            reasons: list = []
            raw = await _pub.grab_source_screenshot(
                ws, source, image_width=width, timeout_s=timeout_s,
                on_failure=reasons.append)
            if not raw and reasons:
                return _FetchFailure(str(reasons[0]))
            return raw
    except Exception as exc:  # noqa: BLE001
        _log.debug("OBS frame fetch failed: %s", exc)
        return _FetchFailure("ws_error")
