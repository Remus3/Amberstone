"""Shared screen capture and Claude Sonnet vision extraction base for the non-TFT game modes.

modes/shared_vision.py

Shared screen-capture + Claude Sonnet vision extraction base used by
ARAM, Arena, Brawl, and other non-TFT game modes.

Each mode subclasses GameVisionReader and provides its own extraction prompt.
"""

import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import Optional

from core.jsonl_append import append_lines
from core.loopback_http import open_local

logger = logging.getLogger("rc.vision")

# League window dimensions (Legion native). Used by region-aware vision only;
# screenshots themselves come from the Legion-local screen agent (full screen).
GAME_W, GAME_H = 1920, 1080

_VISION_SERVER = "http://127.0.0.1:8889"
# AUDIT (2026-04-22): token now resolved via core.vision_token -
# env var RC_VISION_TOKEN, then config/vision_token.txt, then
# legacy hardcoded default for backward compat.
from core.vision_token import get_vision_token as _get_vision_token
_AUTH_TOKEN    = _get_vision_token()
_FRAME_TIMEOUT = 3.0
# RM-314: per-request bound on the DIRECT Anthropic call in `_extract`.
# Without it the request inherits the SDK default of 600s. This site is the
# slowest of the vision path - SONNET_MODEL over a full-screen frame - and it
# is the LAST resort, reached only after the moon_proxy relay already failed
# (which itself costs up to core/moon_proxy.py TIMEOUT_S = 8), so it needs
# real headroom rather than the relay's tighter budget. 20s keeps a hung call
# inside roughly one Arena/Brawl vision cycle (Coach._VISION_INTERVAL: 20.0s
# in coaches/arena_coach.py, 18.0s in coaches/brawl_coach.py) and matches the
# repo ceiling for Sonnet-class work (timeout=20 in Coach._run_coach of
# coaches/aram_coach.py, arena_coach.py and brawl_coach.py, analyze_match in
# coaches/replay_coach.py, TftCoachEngine.__init__ in tft/tft_coach_engine.py).
_REQUEST_TIMEOUT_S = 20
_FRAME_MAX_AGE_S = 8.0   # warn if cached frame older than this
_FRAME_HARD_AGE_S = 90.0 # skip clearly stale frames so a wedged relay does not
                         # feed minutes-old game state into vision
_FRAME_MAX_SKEW_S = 5.0  # tolerated future-stamp jitter (same-host relay)
_FRAME_UNKNOWN_AGE_S = 86400.0  # reported age for an untrustworthy timestamp

# AUDIT (2026-04-22): track consecutive failures so we escalate from
# DEBUG to WARNING after the issue persists - a silent debug-only log
# made "screen agent is dead" invisible until someone spotted the
# absence of frames in the dashboard.
_FRAME_FAIL_WARN_STREAK = 3
_fail_streak = 0

# The capture stamp of the frame each thread last fetched (last_frame_ts).
_fetched = threading.local()


def last_frame_ts() -> float:
    """Return the epoch capture time of this thread's last frame, 0.0 for no frame."""
    return getattr(_fetched, "ts", 0.0)


def _capture_screen() -> Optional[str]:
    """Fetch the latest screenshot from the local vision-server cache.

    Post 1-PC (ADR-011, 2026-05-29): RC runs on a single Legion machine.
    The Legion-local screen agent (`tools/screen_agent.py`, relocated
    2026-05-29) pushes frames to `/upload-frame`; this function
    pulls the latest from `/latest-frame`.
    """
    global _fail_streak
    _fetched.ts = 0.0
    try:
        import json as _j
        import urllib.request
        req = urllib.request.Request(
            f"{_VISION_SERVER}/latest-frame",
            headers={"X-RC-Token": _AUTH_TOKEN},
        )
        with open_local(req, timeout=_FRAME_TIMEOUT) as r:
            data = _j.loads(r.read())
        # S144-T-2185: only a non-empty str is a frame. A non-dict payload or
        # a non-str b64 (int, list) used to be served as a frame (or counted
        # as a fetch failure); both now read as an empty payload.
        b64 = data.get("b64") if isinstance(data, dict) else None
        if not b64 or not isinstance(b64, str):
            logger.debug("latest-frame: empty payload")
            return None
        raw_age = time.time() - float(data.get("ts", 0))
        if not raw_age >= -_FRAME_MAX_SKEW_S:
            # Frame stamped in the FUTURE by more than clock jitter allows.
            # The previous max(0.0, ...) clamped this to zero age, so an
            # untrustworthy frame read as perfectly fresh and sailed through
            # the hard cap below - fail-open, the exact case the cap exists to
            # stop. Report it as unusably stale instead. Same root cause as the
            # core/liveclient_cache.Snapshot.age_s fix in this slice.
            # S144-T-2184: written as `not >=` so a NaN ts lands here too;
            # max(0.0, nan) is 0.0, which served a NaN-stamped frame as fresh.
            raw_age = _FRAME_UNKNOWN_AGE_S
        age = max(0.0, raw_age)
        if age > _FRAME_HARD_AGE_S:
            # Skip a clearly stale frame; coach loops skip the vision tick
            # this turn rather than analyze minutes-old game state.
            logger.warning(
                "latest-frame skipped: age=%.1fs > cap %.0fs (relay stalled?)",
                age, _FRAME_HARD_AGE_S,
            )
            _fail_streak += 1
            return None
        if age > _FRAME_MAX_AGE_S:
            logger.warning("latest-frame stale: age=%.1fs (relay stalled?)", age)
        _fail_streak = 0
        _fetched.ts = time.time() - age
        return b64
    except Exception as exc:  # noqa: BLE001
        _fail_streak += 1
        if _fail_streak >= _FRAME_FAIL_WARN_STREAK:
            logger.warning(
                "latest-frame fetch failed %dx in a row: %s "
                "(screen agent or vision server likely down)",
                _fail_streak, exc,
            )
        else:
            logger.debug("latest-frame fetch failed (streak=%d): %s",
                         _fail_streak, exc)
        return None


# AUDIT 2026-04-28 (suggestion 5.6): Haiku model for cheap pre-screens
# that gate the expensive Sonnet vision call. Subclasses can pass a
# `state_summary` to read() so the pre-screen skips Sonnet when the
# summary hasn't drifted from the last successful extraction.
HAIKU_MODEL = "claude-haiku-4-5-20251001"
# RM-516: current Sonnet. The three mode coaches import this name instead of
# re-pinning a literal, so a model refresh is this one line.
SONNET_MODEL = "claude-sonnet-5-5"

# -- R126 fusion shadow lane (RM-01 / Lane E, S6 - SHADOW-FIRST) --------------
# Wires core.vision_fusion.fuse_reads into the tiered vision tick as LOG-ONLY
# telemetry: one record per read_tiered() when BOTH sources (liveclient cache
# snapshot + CV reads) exist. Sibling of the R101 OCR shadow lane
# (core/vision_routing._log_ocr_shadow -> data/ocr_shadow.jsonl) - same
# env-overridable path + fail-soft append pattern, but per-tick (fusion is a
# whole-read merge) rather than per-field. The served coach dict is untouched.

# Same staleness bound as coaches/_base_coach._fetch_game_data: past it the
# coach itself would treat the snapshot as gone, so fusion marks it stale.
_LIVECLIENT_STALE_S = 12.0


def _fusion_shadow_path() -> Path:
    """Resolve the fusion shadow-log path. Honors RC_FUSION_SHADOW_PATH
    (tests + ops override), else data/fusion_shadow.jsonl at the repo root."""
    import os
    override = os.getenv("RC_FUSION_SHADOW_PATH")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "data" / "fusion_shadow.jsonl"


def _liveclient_flat_fields(data: dict) -> dict:
    """Flatten /allgamedata to the CV-comparable numerics (gold/level/cs/kda).

    Mirrors the coach parse (aram_coach._parse_state) including the
    summonerName-vs-riotIdGameName active-player match, so fused pairs
    compare the same player the coach serves. Fields the Live Client
    structurally lacks (tower HP, fight_state, augments, ally HP bars) are
    simply not emitted - fuse_reads then records the CV read as fallback.
    """
    # S144-T-2180: a wrong-typed envelope piece reads as absent instead of
    # raising (an AttributeError lost the whole shadow record).
    ap = _dict_or_empty(data.get("activePlayer"))
    players = data.get("allPlayers")
    all_p = [p for p in players if isinstance(p, dict)] if isinstance(players, list) else []
    my_name = _name_head(ap.get("summonerName")) or _name_head(ap.get("riotIdGameName"))
    my_champ = ap.get("championName") if isinstance(ap.get("championName"), str) else ""
    me = None
    for p in all_p:
        # S144-T-2182: an empty name or champion never matches an empty one,
        # so a nameless active player no longer adopts a stranger's row.
        pn = _name_head(p.get("summonerName"))
        if (my_name and pn == my_name) or (my_champ and p.get("championName") == my_champ):
            me = p
            break
    out: dict = {}
    # S144-T-2179 / S144-T-2181: each numeric stands alone (a junk gold no
    # longer drops a good level), Infinity / NaN / bool / negative read as
    # absent instead of raising OverflowError or counting True as 1.
    for key, raw in (("gold", ap.get("currentGold")), ("level", ap.get("level"))):
        if (n := _finite_count(raw)) >= 0:
            out[key] = n
    sc = _dict_or_empty((me or {}).get("scores"))
    if sc:
        if (n := _finite_count(sc.get("creepScore"))) >= 0:
            out["cs"] = n
        kda = [_finite_count(sc.get(k, 0)) for k in ("kills", "deaths", "assists")]
        if min(kda) >= 0:
            out["kda"] = "/".join(str(n) for n in kda)
    return out


def _dict_or_empty(value: object) -> dict:
    """Return value when it is a dict, else a new empty dict."""
    return value if isinstance(value, dict) else {}


def _name_head(value: object) -> str:
    """Return the part of a str name before any '#' tag; '' for a non-str."""
    return value.split("#")[0] if isinstance(value, str) else ""


def _finite_count(value: object) -> int:
    """Return a finite, non-negative real number as an int (truncated), else -1."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return -1
    if isinstance(value, int):
        return value if value >= 0 else -1
    return int(value) if math.isfinite(value) and value >= 0 else -1


def _log_fusion_shadow(cv_reads) -> None:
    """Append one fuse_reads shadow record when both sources exist.

    SHADOW-FIRST contract: compute + LOG only - the caller's dict is never
    modified, so served coach output stays byte-identical. The liveclient
    snapshot is read passively off the cache module attribute rather than
    via get(), because get() auto-starts the poll loop and a shadow
    observer must not spawn threads or polls; in the live process the
    coach's _fetch_game_data() gate has already warmed the cache before
    any vision tick reaches this point. Fail-soft: never raises into the
    coach path.
    """
    try:
        if not isinstance(cv_reads, dict) or not cv_reads:
            return
        import core.liveclient_cache as _lcc
        snap = getattr(_lcc, "_snapshot", None)
        data = getattr(snap, "data", None)
        if not isinstance(data, dict):
            return
        lc = _liveclient_flat_fields(data)
        # S144-T-2183: `not <=` so a NaN age reads as stale, not as fresh.
        live_stale = not float(getattr(snap, "age_s", 0.0)) <= _LIVECLIENT_STALE_S
        from core.vision_fusion import fuse_reads
        fused = fuse_reads(lc, cv_reads, live_stale=live_stale)
        disagree = sorted(
            f for f in lc if f in cv_reads and cv_reads[f] != lc[f]
        )
        rec = {
            "ts": time.time(),
            "live_stale": live_stale,
            "live_client": lc,
            "cv_reads": cv_reads,
            "fused": fused,
            "disagree_fields": disagree,
            "disagreement": bool(disagree),
        }
        path = _fusion_shadow_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Single write of one full line: readers of the JSONL lane never
        # see a torn record (R101 writer precedent). S144-T-2183: the record
        # is copied through _json_safe first, so a NaN / Infinity read lands
        # as null (a bare NaN token is not JSON) and a cycle cannot raise.
        rec = _json_safe(rec)
        line = json.dumps(rec, ensure_ascii=True, allow_nan=False, default=str) + "\n"
        append_lines(path, line)
    except Exception as exc:  # noqa: BLE001 - shadow lane must never raise
        logger.debug("fusion shadow log failed: %s", exc)


# Nesting cap for a shadow record copy: the record itself is 3 deep, a CV
# read adds its own value shapes; anything deeper (or a cycle) becomes null.
_SHADOW_MAX_DEPTH = 8


def _json_safe(value: object, depth: int = 0) -> object:
    """Copy value for a strict JSON dump: non-finite floats and over-deep containers become None."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (dict, list, tuple)) and depth >= _SHADOW_MAX_DEPTH:
        return None
    if isinstance(value, dict):
        return {str(k): _json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v, depth + 1) for v in value]
    return value


class GameVisionReader:
    """
    Base class for screen extraction.
    Subclasses provide PROMPT and override _postprocess(raw_dict).
    Always uses SONNET_MODEL for best small-text OCR.

    AUDIT 2026-04-28 (5.6): pass `state_summary` to read() - a short
    text snapshot of HUD-relevant facts the LCU/live-client API
    already gives us (gold bucket, level, dead-count, items hash, etc.)
    When that summary equals the previous successful read's, the cached
    result is returned without firing Sonnet. This is the cheap
    state-key dedupe sister to 5.5 (image-key dedupe).

    Tiered routing: set TIERED_FIELDS + TIERED_VALIDATORS on an instance
    (or subclass) and call read_tiered() instead of read().  OCR runs
    first via core.vision_routing.read_or_escalate; Sonnet fires only for
    fields OCR couldn't validate.  Fields with no region entry in
    vision_regions.json will always miss OCR -> escalate to Sonnet, so the
    system degrades gracefully when calibration is incomplete.
    """

    # Subclasses MUST override
    PROMPT: str = ""

    # RM-144: does this reader accept the shared relay transport?
    # `_extract()` prefers core.moon_proxy.extract_vision(img, model), whose
    # wire format carries NO prompt - vision_server/_inference.py runs its own
    # fixed _VISION_PROMPT (the TFT extraction schema) for every caller. Only
    # the direct-Anthropic fallback below actually sends self.PROMPT.
    # So a reader whose PROMPT asks for a field outside that schema gets a
    # well-formed dict back that silently never contains the field it asked
    # for (SCREEN READ wedged on empty_note this way while every layer beneath
    # it was healthy). Such readers set USE_RELAY = False and go direct.
    # Default stays True: the mode coaches want the shared relay + its dedupe.
    USE_RELAY: bool = True

    # Tiered-routing configuration - set per-instance or per-subclass.
    # TIERED_FIELDS: all fields the mode needs (OCR-able + semantic).
    # TIERED_VALIDATORS: {field: callable(value) -> bool} overrides on top
    #   of vision_routing.DEFAULT_VALIDATORS.  Semantic fields should use
    #   permissive validators (any non-None / correct type is OK).
    TIERED_FIELDS: list = []
    TIERED_VALIDATORS: dict = {}

    # SHADOW_FIELDS: subset of TIERED_FIELDS run in OCR-vs-Sonnet shadow mode -
    # always escalated to Sonnet AND logged (OCR value vs Sonnet value) to
    # data/ocr_shadow.jsonl. Non-consuming telemetry; Sonnet's value still wins
    # in the returned dict. Empty = no shadowing (unchanged behavior).
    SHADOW_FIELDS: list = []

    def __init__(self, api_key: str):
        import anthropic
        self._client = anthropic.Anthropic(api_key=api_key, base_url="https://api.anthropic.com")
        self._model  = SONNET_MODEL
        self._last   = {}
        # Cache of (last successful state_summary, last result) for the
        # 5.6 pre-screen short-circuit.
        self._last_state_summary: Optional[str] = None
        self._last_result: Optional[dict] = None

    def read(self, state_summary: Optional[str] = None) -> Optional[dict]:
        # AUDIT 2026-04-28 (5.6): cheap state-summary pre-screen. If the
        # caller supplies a summary identical to the one paired with the
        # last successful extraction, return the cached result and skip
        # the entire vision call. No Anthropic API hit.
        if state_summary and state_summary == self._last_state_summary \
                and self._last_result is not None:
            logger.debug("Vision pre-screen skip: state_summary unchanged")
            return self._last_result
        img = _capture_screen()
        if not img:
            return None
        raw = self._extract(img)
        if not isinstance(raw, dict):
            # S144-T-2186: a list / number / string / NaN reply from the
            # direct path is not a reading; it used to reach _postprocess
            # and the coach as a non-dict.
            return None
        if raw:
            raw = self._postprocess(raw)
            self._last = raw
            if state_summary:
                self._last_state_summary = state_summary
                self._last_result = raw
        return raw

    def read_tiered(self, state_summary: Optional[str] = None) -> Optional[dict]:
        """Tiered read: OCR first, Sonnet escalation for semantic misses.

        Routes through core.vision_routing.read_or_escalate using
        self.TIERED_FIELDS and self.TIERED_VALIDATORS.  Sonnet is the
        escalate_fn - it runs in bulk for all fields OCR couldn't validate,
        using self.PROMPT unchanged.  Results are merged (OCR wins for
        numeric fields it validates; Sonnet fills the rest).

        Falls back to full read() if TIERED_FIELDS is empty.
        """
        _last_summary = getattr(self, "_last_state_summary", None)
        _last_result  = getattr(self, "_last_result", None)
        if state_summary and state_summary == _last_summary and _last_result:
            logger.debug("Vision pre-screen skip (tiered): state_summary unchanged")
            return _last_result

        if not self.TIERED_FIELDS:
            return self.read(state_summary=state_summary)

        img = _capture_screen()
        if not img:
            return None

        from core.vision_routing import read_or_escalate, DEFAULT_VALIDATORS

        validators = {**DEFAULT_VALIDATORS, **(self.TIERED_VALIDATORS or {})}
        reader_self = self  # closure capture

        def _escalate(img_b64: str, _missing: list) -> Optional[dict]:
            return reader_self._extract(img_b64)

        raw = read_or_escalate(
            img,
            fields=self.TIERED_FIELDS,
            escalate_fn=_escalate,
            validators=validators,
            shadow_fields=self.SHADOW_FIELDS,
        )
        if raw:
            raw = self._postprocess(raw)
            self._last = raw
            if state_summary:
                self._last_state_summary = state_summary
                self._last_result = raw
            # R126 shadow-first fusion telemetry - log-only, fail-soft;
            # the returned dict is exactly what it was before this line.
            _log_fusion_shadow(raw)
        return raw

    def last(self) -> dict:
        return self._last

    # -- Private -----------------------------------------------------------

    def _extract(self, img_b64: str) -> Optional[dict]:
        # AUDIT-OPUS BUG-5 fix: route vision through core.moon_proxy.MoonProxy
        # singleton (unified Moon-PC client) instead of lan_bridge.  lan_bridge
        # is an HTTPServer module whose import-time `serve_forever()` call
        # blocks (or raises OSError if port 8888 is already bound by the
        # running lan_bridge process) - it was never a functioning client.
        # AUDIT 2026-04-28 (5.4): keep the daily spend cap as the cost
        # backstop. The per-second token-bucket rate limit is removed so
        # vision is unrestricted during live gameplay (the coach vision
        # loop interval already paces calls).
        try:
            from core.cost_tracker import get_tracker as _gt
            _ct = _gt()
            if not _ct.allow_call():
                logger.warning("Vision call blocked: daily budget exceeded")
                return None
        except Exception:  # noqa: BLE001
            pass
        if self.USE_RELAY:
            try:
                from core.moon_proxy import moon_proxy as _mp
                t0 = time.time()
                result = _mp.extract_vision(img_b64, self._model)
                if result is not None:
                    ms = int((time.time() - t0) * 1000)
                    logger.debug("Vision via Moon-PC (moon_proxy) in %dms", ms)
                    # moon_proxy returns a dict directly; no JSON string to strip
                    return result if isinstance(result, dict) else None
            except Exception as _e:  # noqa: BLE001
                logger.debug("moon_proxy vision routing failed, falling back: %s", _e)
        # Fallback: call Anthropic directly
        try:
            t0 = time.time()
            resp = self._client.messages.create(
                model      = self._model,
                max_tokens = 900,
                messages   = [{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {
                            "type": "base64",
                            "media_type": ("image/jpeg" if img_b64.startswith("/9j/")
                                           else "image/png"),
                            "data": img_b64}},
                        {"type": "text", "text": self.PROMPT}
                    ]
                }],
                timeout    = _REQUEST_TIMEOUT_S,
            )
            ms  = int((time.time() - t0) * 1000)
            # RM-516: SONNET_MODEL now runs adaptive thinking by default, so
            # content[0] can be a thinking block with no .text. Take the
            # first text block (same rule as vision_server._first_text).
            raw = next((b.text for b in (getattr(resp, "content", None) or [])
                        if isinstance(getattr(b, "text", None), str)), "").strip()
            if not raw:
                logger.warning("Vision direct: no text block in response")
                return None
            logger.debug("Vision direct (fallback) in %dms", ms)
            # AUDIT 2026-04-28 (5.8): record direct-fallback Sonnet calls.
            try:
                from core.cost_tracker import get_tracker as _gt
                u = getattr(resp, "usage", None)
                if u is not None:
                    _gt().record_call(
                        model=self._model,
                        input_tokens=getattr(u, "input_tokens", 0) or 0,
                        output_tokens=getattr(u, "output_tokens", 0) or 0,
                        cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
                        cache_write=getattr(u, "cache_creation_input_tokens", 0) or 0,
                        purpose="vision_direct",
                    )
            except Exception:  # noqa: BLE001
                pass
            raw = re.sub(r"^```(?:json)?", "", raw).strip().strip("`")
            # Any JSON value comes back as-is: dashboard/_screen_read.py's
            # override maps a non-object to {} (its empty_note), so the
            # dict-only gate lives in read(), not here (S144-T-2186).
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.warning("Vision JSON parse failed: %s", exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vision extract failed: %s", exc)
        return None

    def _postprocess(self, d: dict) -> dict:
        # The live vision relay (vision_server/_inference.py) emits the
        # augment-select flag as `is_augment_select`; the ARAM/Arena/Brawl
        # coaches gate on `augment_select` (e.g. Coach._run_vision in
        # coaches/aram_coach.py), and
        # `augment_choices` already shares its name. Alias the flag here - the
        # single chokepoint every GameVisionReader read()/read_tiered() runs -
        # so the augment-select handler fires. 2026-07-12: live-verified the
        # relay detects the ARAM Mayhem augment cards correctly; only the field
        # name diverged (is_augment_select vs augment_select). An explicit
        # augment_select is authoritative and is never overwritten.
        # B-01b (2026-07-25): `is_augment_select` is now ALSO declared in the
        # ARAM + Arena TIERED_FIELDS, so it survives a scoped
        # (RC_VISION_MERGE_STRICT=1) escalation merge and this alias still has
        # something to alias. Brawl/URF stay out - no augment consumer there.
        if (isinstance(d, dict) and "augment_select" not in d
                and "is_augment_select" in d):
            d["augment_select"] = d["is_augment_select"]
        return d
