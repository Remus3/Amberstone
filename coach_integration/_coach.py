# arch: CoachIntegration - SR coaching class (Haiku + cache + DS) | section=coaching | frozen=no
"""CoachIntegration: SR coaching dispatch, budget gating, CacheEngine, atomic writers."""

import json
import time
import logging
import threading
try:
    import anthropic
    _APITimeoutError = anthropic.APITimeoutError
    _APIConnectionError = anthropic.APIConnectionError
except ImportError:
    anthropic = None  # type: ignore[assignment]
    _APITimeoutError = Exception
    _APIConnectionError = Exception
from datetime import datetime
from pathlib import Path

from core import anthropic_key
from core import live_metrics
from core.polled_json import atomic_write_text
from ._profiles import CHAMPION_PROFILES, GENERIC_PROFILE, HAS_ROLE_PROFILES, get_role_profile
from ._sr_prompt import (
    SR_SYSTEM_PROMPT, _load_sr_rune_rec, _load_sr_build_note, _load_lane_matchup_note,
    _build_user_prompt, WaveTracker, _finite,
)

logger = logging.getLogger("coach")

_SETTINGS_PATH = Path(__file__).parent.parent / "config" / "coach_settings.json"
_MAX_DEBOUNCE_S = 3600
_MAX_TIMEOUT_S = 600


def _load_settings(path: Path) -> dict:
    """Return the validated overrides from coach_settings.json (S144-T-2420).

    Returns only the keys that hold a usable value: ``debounce_s`` (a finite
    number of seconds in 0..3600), ``timeout_s`` (finite, above 0, at most
    600) and ``model`` (a non-blank str). A missing, unreadable, non-JSON or
    non-object file is no override. A str debounce used to be stored as is
    and raised TypeError in every ``_should_coach``, which ended SR coaching
    for the life of the process.
    """
    try:
        if not path.exists():
            return {}
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("coach_settings unreadable (%s) - defaults kept",
                       type(exc).__name__)
        return {}
    if not isinstance(cfg, dict):
        logger.warning("coach_settings is not an object - defaults kept")
        return {}
    out: dict = {}
    debounce = _finite(cfg.get("debounce_seconds"))
    if debounce is not None and 0 <= debounce <= _MAX_DEBOUNCE_S:
        out["debounce_s"] = debounce
    timeout = _finite(cfg.get("timeout_seconds"))
    if timeout is not None and 0 < timeout <= _MAX_TIMEOUT_S:
        out["timeout_s"] = timeout
    model = cfg.get("model")
    if isinstance(model, str) and model.strip():
        out["model"] = model.strip()
    for key, name in (("debounce_seconds", "debounce_s"),
                      ("timeout_seconds", "timeout_s"), ("model", "model")):
        if key in cfg and name not in out:
            logger.warning("coach_settings %s rejected - default kept", key)
    return out


def _response_text(response: object) -> str:
    """Return the text of a Messages reply: every ``text`` block, joined.

    A reply may open with a non-text block or carry no content at all (a
    refusal); ``content[0].text`` raised there, before the call's cost was
    recorded (S144-T-2416). One text block reads back byte-identical.
    """
    parts = []
    for block in getattr(response, "content", None) or []:
        if getattr(block, "type", "text") != "text":
            continue
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)
    return "\n".join(parts)


def _caster_hp(game_state: dict) -> object:
    """Return the current HP for the DS R5 self-HP seam (S144-T-2419).

    On SR ``hp`` is the display string "300/1000 (30%)", which the dispatch
    guard reads as no signal, so R5 never reached the SR dispatch. The number
    is ``hp_abs``; a numeric ``hp`` still serves when it is absent.
    """
    hp_abs = game_state.get("hp_abs")
    return hp_abs if _finite(hp_abs) is not None else game_state.get("hp")


def _seq(value: object) -> list:
    """Return a list / tuple as a list, anything else as [] (a str is not a comp)."""
    return list(value) if isinstance(value, (list, tuple)) else []


class CoachIntegration:
    def __init__(self, data_file: Path, debug: bool = False):
        self.data_file = Path(data_file)
        self.debug = debug

        settings = _load_settings(_SETTINGS_PATH)
        self._debounce_s = settings.get("debounce_s", 3.0)
        self._timeout_s  = settings.get("timeout_s", 20)
        self._model = settings.get("model", "claude-haiku-4-5-20251001")
        self._patch = "current"

        # ENV-APIKEY (s112): this read the environment ONLY, so with the
        # Machine-scope variable removed SR auto-coaching went off even with
        # a good API-Key-Claude.txt. The ONE shared lookup: env, then file.
        api_key = anthropic_key.read_anthropic_key()
        if not api_key:
            logger.warning("no Anthropic API key (ANTHROPIC_API_KEY or "
                           "API-Key-Claude.txt) - auto-coaching disabled")
        self._client = anthropic.Anthropic(api_key=api_key, base_url="https://api.anthropic.com") if (api_key and anthropic) else None

        # RM-812: the one shared default (data/decisions.db, or RC_DECISIONS_DB).
        from modules.cache_engine import CacheEngine, decisions_db_path
        self._cache = CacheEngine(decisions_db_path())

        self._wave = WaveTracker()
        self._lock = threading.Lock()
        # In-process interval stamp: time.monotonic(), so a clock step cannot move the debounce
        # (S144-P-370). -inf = never coached; 0.0 would debounce a call made seconds after boot.
        self._last_coach_time = float("-inf")
        self._last_state: dict = {}
        self._last_submitted_state: dict = {}
        self._pending = False

        logger.info("CoachIntegration ready (api_key=%s)", "set" if api_key else "MISSING")

    def submit_state(self, game_state: dict) -> None:
        """Called from _apply_auto_fields every 2s. Non-blocking."""
        if not self._client:
            return
        # AUDIT 2026-04-28 (2.2): per-mode kill switch.
        try:
            from core.cost_tracker import get_tracker as _gt
            if _gt().coach_disabled("sr"):
                return
        except Exception:  # noqa: BLE001
            pass
        # S144-T-2421: a call is in flight, so _run_safe would skip this
        # state. Recording it as submitted consumed its trigger (an HP drop,
        # a new kill) and it was never coached; leave it for the next tick.
        if self._lock.locked():
            return
        if not self._should_coach(game_state):
            return
        self._last_submitted_state = game_state
        self._last_coach_time = time.monotonic()
        t = threading.Thread(target=self._run_safe, args=(game_state,),
                             daemon=True, name="CoachCall")
        t.start()

    def request_now(self, game_state: dict) -> None:
        """Force immediate coaching call - from context menu."""
        if not self._client or not game_state:
            return
        self._last_coach_time = time.monotonic()
        t = threading.Thread(target=self._run_safe, args=(game_state,),
                             daemon=True, name="CoachForced")
        t.start()

    def flag_last_bad(self) -> None:
        if self._last_state:
            self._cache.flag_bad(self._last_state)
            logger.info("Bad advice flagged for %s", self._last_state.get("champion"))

    def reset_state(self) -> None:
        self._last_submitted_state = {}
        self._last_state = {}
        self._last_coach_time = float("-inf")
        self._pending = False
        self._wave = WaveTracker()
        # S144-T-2417: forget the previous game's DS picks, signature and raw
        # state. A cache hit on the next game's first tick wrote the last
        # champion's DS picks and stats into the fresh artifact, and an equal
        # signature skipped the new game's first call.
        self._last_ds_rows = None
        self._last_sig = None
        self._last_gs = {}
        try:
            blank = self._default_data()
            blank["mode"] = "game"
            # Audit cycle 10 (P2-W1-app-B): take the shared writer lock -
            # pre-fix this wrote OUTSIDE coaching_data_lock while sharing
            # the exact .tmp path with _write_fields, so a game-boundary
            # reset racing a finishing CoachCall thread could interleave
            # two write_text calls on one tmp file (cycle-9 shared-tmp
            # corruption class) and clobber the RMW cycle.
            from core.coaching_data_lock import coaching_data_lock
            with coaching_data_lock():
                atomic_write_text(self.data_file, json.dumps(blank, indent=2))
        except Exception as _e:  # QUAL-002  # noqa: BLE001
            import logging as _lg; _lg.getLogger(__name__).debug("blank artifact write: %s", _e)
        logger.info("Coach state reset for new game")

    def set_wave_override(self, state: str) -> None:
        self._wave.set_override(state, duration_s=30)
        logger.info("Wave override: %s (30s)", state)

    def _state_signature(self, coach_state: dict) -> str:
        """AUDIT 2026-04-28 (5.7): compact stable hash of the coach-relevant
        state fields. If this is identical to the last call's signature,
        the previous coach response is still correct and we can skip a
        round-trip. Keep the field set narrow: drift in irrelevant fields
        (e.g., minor timer ticks) shouldn't force a new call."""
        try:
            import hashlib
            keys = (
                "champion", "wave_state", "hp_bucket", "mana_bucket",
                "gold_bucket", "level", "kda", "objective_window",
                "dead_count", "kill_window",
            )
            parts = []
            for k in keys:
                v = coach_state.get(k)
                # Bucket continuous values to absorb noise.
                # _convert outputs my_hp_pct (0.0-1.0), my_gold, my_level -
                # fix key names to match; hp_pct was the old wrong fallback.
                if k == "hp_bucket" and v is None:
                    v = int(coach_state.get("my_hp_pct", 0) * 10)
                if k == "mana_bucket" and v is None:
                    v = int(coach_state.get("my_mana_pct", 0) * 10)
                if k == "gold_bucket" and v is None:
                    v = int(coach_state.get("my_gold", 0) // 300)
                if k == "level" and v is None:
                    v = coach_state.get("my_level")
                if k == "objective_window" and v is None:
                    ot = coach_state.get("objective_timers") or {}
                    v = 1 if any(
                        isinstance(t, (int, float)) and 0 <= float(t) < 90
                        for obj, t in ot.items() if obj in ("dragon", "baron", "elder")
                    ) else 0
                parts.append(f"{k}={v}")
            return hashlib.sha1("|".join(parts).encode("utf-8"), usedforsecurity=False).hexdigest()
        except Exception:  # noqa: BLE001
            return ""

    def _should_coach(self, state: dict) -> bool:
        # S144-T-2415: every number is read through _finite and every timer
        # map through _timer, so a None / str / NaN field is its default
        # instead of a TypeError out of submit_state on every tick.
        now = time.monotonic()

        dead_count = _finite(state.get("dead_count"), 0)
        last_dead  = _finite(self._last_submitted_state.get("dead_count"), 0)
        new_kills  = dead_count > last_dead
        kill_window = state.get("kill_window", False)

        if (kill_window or new_kills) and now - self._last_coach_time > 2.0:
            return True

        if now - self._last_coach_time < self._debounce_s:
            return False

        last = self._last_submitted_state
        if not last:
            return True

        hp_delta     = abs(_finite(state.get("hp_pct"), 50)
                           - _finite(last.get("hp_pct"), 50))
        gold_changed = ((_finite(state.get("gold"), 0) // 300)
                        != (_finite(last.get("gold"), 0) // 300))

        def _timer(snapshot: dict, key: str) -> "float | None":
            timers = snapshot.get("obj_timers_dict")
            return _finite(timers.get(key)) if isinstance(timers, dict) else None

        # A None last timer is "no data" (RM-236(f)), read like an absent key.
        obj_trigger = False
        for k in ("dragon", "baron", "elder"):
            cur_t, last_t = _timer(state, k), _timer(last, k)
            if cur_t is not None and cur_t < 90 and (last_t is None or last_t >= 90):
                obj_trigger = True

        return hp_delta >= 10 or gold_changed or obj_trigger

    def _run_safe(self, game_state: dict) -> None:
        if not self._lock.acquire(blocking=False):
            logger.debug("Coach already running, skipping")
            return
        try:
            self._run(game_state)
        except Exception:
            # Audit cycle 10 (P2-W1-app-B): never surface raw exception
            # text in the dashboard status field (CLAUDE.md Error
            # Handling rule) - log the full detail, render friendly.
            logger.exception("Coach error")
            self._write_status_field("(coach paused - internal error)")
        finally:
            self._lock.release()

    def _run(self, game_state: dict) -> None:
        t0 = time.time()
        coach_state = self._convert(game_state)
        self._last_state = coach_state
        # Stash the raw game_state too - _write_fields needs unprefixed
        # live stats (kda / cs / level / gold / game_time_s) to populate
        # the dashboard top-bar pills, which read from coaching_data.json
        # via the WS /push channel (raw file content, no liveclient
        # overlay). _last_state has these prefixed (my_cs, my_level...).
        self._last_gs = game_state

        cached = self._cache.get(coach_state)
        if cached:
            latency = round((time.time() - t0) * 1000)
            logger.debug("Cache hit in %dms", latency)
            self._write_fields(cached, cache_hit=True)
            return

        if not self._client:
            return

        champion   = coach_state.get("champion", "")
        profile = CHAMPION_PROFILES.get(champion)
        if not profile and HAS_ROLE_PROFILES:
            role = game_state.get("role", "bot")
            profile = get_role_profile(champion, role)
        if not profile:
            try:
                from champion_profiles import CHAMPIONS as _ALL_CHAMPS
                cp = _ALL_CHAMPS.get(champion, {})
                if cp:
                    role    = cp.get("role", "unknown")
                    dmg     = cp.get("dmg", "ad")
                    mechanic = cp.get("mechanic", "")
                    spikes   = ", ".join(cp.get("spikes", [])) if cp.get("spikes") else ""
                    # SR context: the champion's "aram" tip is not read (ARAM-specific)
                    profile  = (
                        f"{champion} ({role}, {dmg} damage). "
                        f"{mechanic} "
                        + (f"Item spikes: {spikes}." if spikes else "")
                    )
                else:
                    profile = GENERIC_PROFILE
            except Exception:  # noqa: BLE001
                profile = GENERIC_PROFILE
        # SrAramWorker only submits CLASSIC/RANKED - always SR path.
        # ARAM/KIWI/Arena/Brawl coaching is owned by dedicated mode coaches.
        sr_rune_rec  = _load_sr_rune_rec(champion)
        sr_build_note = _load_sr_build_note(champion)
        # Audit round-9: env-gated adaptation hint. Default off; empty-safe.
        _adapt_hint = ""
        import os as _os
        if _os.environ.get("RC_COACH_ADAPTATION") == "1":
            try:
                from coaches.adaptation_hint import format_hint_line as _fhl
                _adapt_hint = _fhl(champion, "sr_ranked",
                                   game_state.get("enemy_comp") or [])
            except Exception:  # noqa: BLE001
                _adapt_hint = ""
        system = SR_SYSTEM_PROMPT.format(
            profile=profile,
            sr_rune_rec=sr_rune_rec or "use meta keystone for this champion",
            sr_build_note=sr_build_note or "use standard ADC build for this champion",
            adaptation_hint=_adapt_hint,
        )

        # Inject lane matchup note (adc_lane_matchups data)
        _enemy_adc = (game_state.get("enemy_comp") or [""])[0]
        game_state["_lane_matchup_note"] = _load_lane_matchup_note(_enemy_adc)
        user = _build_user_prompt(game_state, coach_state.get("wave_state", "unknown"))

        # s182 (2026-05-13): rank_for() -> archetype dispatcher.
        # `_last_ds_rows` is now `display_rows` (list of dicts) rather than
        # a list of RankedItem dataclasses; the post-prompt-merge block
        # below at `_pending_ds = getattr(...)` reads it that way.
        _ds_dispatch = None
        _ds_picks_str = "unavailable"
        _ds_label = "DPS"
        try:
            from core.daemon_slayer_resolver import resolve_inventory as _ds_resolve_inventory
            from coach_integration.enemy_stats import compute_enemy_stats as _ds_enemy_stats
            from coach_integration.archetype_dispatch import (
                dispatch_for_coach as _ds_dispatch_for_coach,
                display_label as _ds_display_label,
            )
            _owned_ids = _ds_resolve_inventory(game_state.get("items", []), mode="sr")
            _lvl = int(game_state.get("level", 1)) or 1
            # s170: replaces hardcoded target_armor=80.0 - DS now sees a
            # level-scaled armor/MR/hp target instead of the SR-mid-game
            # anchor regardless of game time. ``bonus_hp_override`` not
            # supplied here because SR coach didn't have an item-aware
            # bonus_hp estimator pre-s170 (unlike ARAM/Arena/Brawl); the
            # heuristic curve drives all four fields.
            _es = _ds_enemy_stats(
                mode="sr",
                game_seconds=int(game_state.get("game_seconds", 0) or 0),
                level=_lvl,
                enemy_champions=game_state.get("enemy_comp", []),
            )
            _ds_dispatch = _ds_dispatch_for_coach(
                champion=champion,
                mode_engine="SR",
                level=_lvl,
                item_ids=_owned_ids,
                enemy_stats=_es,
                top=5,
                # R5 self-HP: absent -> dispatch guard yields 0.0 (OFF).
                caster_hp=_caster_hp(game_state),
                caster_hp_max=game_state.get("hp_max"),
            )
            if _ds_dispatch is not None:
                _ds_picks_str = _ds_dispatch.picks_str
                _ds_label = _ds_display_label(_ds_dispatch.scorer)
        except Exception as _ds_exc:  # noqa: BLE001
            logger.debug("SR daemon_slayer pre-call: %s", _ds_exc)
        self._last_ds_rows = _ds_dispatch.display_rows if _ds_dispatch is not None else None
        if _ds_dispatch is not None and _ds_dispatch.rows:
            try:
                from core.ds_calibration import log_ds_run as _ds_log
                # D-01b: SR usually has a real game_id (the key then resolves to
                # live_<gameId>); mint through the same seam so every mode's
                # rows carry one uniform join key.
                _ds_mk = live_metrics.match_key(
                    self, {"champion": champion,
                           "game_time_s": game_state.get("game_seconds")},
                    game_state, "SR")
                _ds_log(champion=champion, mode="SR", level=int(game_state.get("level", 1)) or 1,
                        owned_items=list(_owned_ids), match_key=_ds_mk,
                        game_id=str(game_state.get("game_id") or ""),
                        ds_picks=[{"item_id": _r["id"], "item_name": _r["name"],
                                   "delta_dps": _r["delta_dps"], "gold": _r["gold"],
                                   "scorer": _r["scorer"]}
                                  for _r in _ds_dispatch.display_rows])
            except Exception:  # noqa: BLE001
                pass
        if _ds_picks_str != "unavailable":
            user += f"\nDS top items ({_ds_label} ranked, own-items-accounted): {_ds_picks_str}"

        if self.debug:
            logger.debug("User prompt:\n%s", user)

        # AUDIT 2026-04-28 (5.7): if the coach-relevant slice of state is
        # byte-identical to the last submitted slice, the previous response
        # is already correct - skip the API call entirely.
        sig = self._state_signature(coach_state)
        if sig and sig == getattr(self, "_last_sig", None):
            logger.debug("Coach skip: state signature unchanged (%s)", sig[:16])
            return
        # AUDIT 2026-04-28 (5.4): hard daily spend cap.
        try:
            from core.cost_tracker import get_tracker as _gt
            if not _gt().allow_call():
                logger.warning("Coach call blocked: daily budget exceeded")
                self._write_status_field("daily budget - paused until midnight")
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            # AUDIT 2026-04-28 (5.3): mark the system prompt with
            # cache_control=ephemeral so subsequent ticks with the same
            # prefix replay at ~10% of the input-token cost. system param
            # accepts a list of content blocks for fine-grained caching.
            response = self._client.messages.create(
                model=self._model,
                max_tokens=500,
                timeout=self._timeout_s,
                system=[{
                    "type": "text",
                    "text": system,
                    "cache_control": {"type": "ephemeral"},
                }],
                messages=[{"role": "user", "content": user}],
            )
            # AUDIT 2026-04-28 (5.8 + 2.5): record token telemetry +
            # persistent coach trace for the "why did the coach say that?"
            # dashboard tab. usage may include cache_*_input_tokens
            # depending on SDK version; fall back to plain input_tokens.
            _tin = _tout = _cr = _cw = 0
            try:
                u = getattr(response, "usage", None)
                if u is not None:
                    _tin  = getattr(u, "input_tokens", 0) or 0
                    _tout = getattr(u, "output_tokens", 0) or 0
                    _cr   = getattr(u, "cache_read_input_tokens", 0) or 0
                    _cw   = getattr(u, "cache_creation_input_tokens", 0) or 0
            except Exception:  # noqa: BLE001
                pass
            self._record_cost(_tin, _tout, _cr, _cw)
            # S144-T-2416: the text is read AFTER the cost is recorded, so a
            # reply with no leading text block still counts against the
            # daily budget (content[0].text raised before the record).
            raw = _response_text(response)
            try:
                from core.coach_trace import append as _trace_append
                _trace_append(
                    mode="sr",
                    model=self._model,
                    system_prompt=system,
                    user_prompt=user,
                    response=raw,
                    latency_ms=int((time.time() - t0) * 1000),
                    tokens_in=_tin, tokens_out=_tout,
                    cache_read=_cr, cache_write=_cw,
                )
            except Exception as _exc:  # noqa: BLE001
                logger.debug("coach_trace append: %s", _exc)
            if not raw.strip():
                # Nothing to parse, cache or show; the next trigger retries.
                logger.warning("Claude reply carried no text (stop_reason=%s)",
                               getattr(response, "stop_reason", None))
                self._write_status_field("(coach paused - empty reply)")
                return
            self._last_sig = sig
        except _APITimeoutError:
            logger.warning("Claude API timeout after %ds - will retry at next trigger", self._timeout_s)
            self._last_coach_time = time.monotonic() - self._debounce_s + 2.0
            self._write_status_field("Timeout - retrying next trigger")
            return
        except _APIConnectionError:
            logger.error("Claude API unreachable")
            self._write_status_field("API unreachable")
            return
        except Exception as e:  # noqa: BLE001
            logger.error("Claude error: %s", e)
            # 2026-05-25 item 201 fix: don't leak raw API error JSON into
            # the dashboard CALL/RIGHT NOW panel. Detect the common
            # permanent-failure cases (credit balance exhausted, rate
            # limit, auth) and write short friendly status text. Operator
            # is switching to A+B prompt mode; the verbose prose path is
            # the legacy that hits these errors first. Once credits are
            # topped up the call resumes and the synthesizer + native
            # choices repopulate the chips on the next tick.
            _msg = str(e)
            _low = _msg.lower()
            if "credit balance" in _low:
                _status = "(coach paused - add API credits)"
            elif "rate" in _low and "limit" in _low:
                _status = "(coach paused - rate limited)"
            elif "authentication" in _low or "401" in _low:
                _status = "(coach paused - auth error)"
            elif "400" in _low or "invalid_request" in _low:
                _status = "(coach paused - request invalid)"
            else:
                _status = "(coach paused)"
            self._write_status_field(_status)
            return

        latency = round((time.time() - t0) * 1000)
        logger.info("Coach response in %dms (model=%s)", latency, self._model)
        self._cache.set(coach_state, raw)
        self._write_fields(raw, cache_hit=False)

    def _record_cost(self, tin: int, tout: int, cache_read: int, cache_write: int) -> None:
        """Record one call's tokens against the daily budget (never raises)."""
        try:
            from core.cost_tracker import get_tracker as _gt
            _gt().record_call(
                model=self._model,
                input_tokens=tin, output_tokens=tout,
                cache_read=cache_read, cache_write=cache_write,
                purpose="sr_coach",
            )
        except Exception as _exc:  # noqa: BLE001
            logger.debug("cost_tracker record_call: %s", _exc)

    def _convert(self, gs: dict) -> dict:
        # S144-T-2414: every number is a finite real or its default (bool,
        # str, None, NaN, inf and an int past float range refused), so a
        # None hp_pct no longer raises here on every tick ("(coach paused -
        # internal error)") and a NaN no longer breaks the state signature.
        # A valid snapshot converts byte-identically.
        hp_pct = _finite(gs.get("hp_pct"), 100) / 100.0
        mp_pct = _finite(gs.get("mana_pct"), 100) / 100.0
        game_s = _finite(gs.get("game_seconds"), 0)
        cs = _finite(gs.get("cs"), 0)

        wave = self._wave.update(cs, game_s)

        enemy_comp = _seq(gs.get("enemy_comp"))
        timers = gs.get("obj_timers_dict")
        return {
            "champion":         gs.get("champion", ""),
            "game_time_s":      game_s,
            "my_hp_pct":        hp_pct,
            "my_mana_pct":      mp_pct,
            "my_gold":          _finite(gs.get("gold"), 0),
            "my_items":         gs.get("items", []),
            "my_level":         _finite(gs.get("level"), 1),
            "my_cs":            cs,
            "wave_state":       wave,
            "ally_comp":        gs.get("ally_comp", []),
            "enemy_comp":       enemy_comp,
            "lane_matchup":     {
                "enemy_adc": enemy_comp[0] if enemy_comp else "unknown",
                "enemy_sup": enemy_comp[1] if len(enemy_comp) > 1 else "unknown",
            },
            "nearby_enemies":   [],
            "objective_timers": timers if isinstance(timers, dict) else {},
            "patch_version":    self._patch,
            "kda":              gs.get("kda", ""),
            "dead_count":       gs.get("dead_count", 0),
            "kill_window":      gs.get("kill_window", False),
        }

    def _parse_response(self, text: str) -> dict:
        import re as _re
        field_map = {
            "action":       "action",
            "immediate":    "immediate",
            "next":         "next",
            "wave":         "wave",
            "objective":    "objective",
            "fight rule":   "fight_rule",
            "reset / item": "reset_item",
            "risk":         "risk",
            "choices":      "choices",
        }

        def _clean(key: str, val: str) -> str:
            # item 244: strip stray markdown emphasis the Haiku coach
            # occasionally leaks into a field value (observed live as
            # action="** FREEZE WAVE"). Unwrap paired **bold**/*em* and
            # strip leading/trailing emphasis runs. The choices field is a
            # JSON array passthrough - leave it byte-identical.
            if key == "choices":
                return val.strip()
            v = _re.sub(r"\*\*(.+?)\*\*", r"\1", val)
            v = _re.sub(r"\*(.+?)\*", r"\1", v)
            return v.strip().strip("*").strip()

        # JSON-object fallback (2026-06-21). The Haiku coach occasionally returns
        # its reply as a (markdown ```json-fenced or bare) JSON OBJECT instead of
        # the line format. The line loop below reads ZERO fields from such a reply
        # (every line is `"action": ...`), so _write_fields wrote nothing and the
        # live coach text went BLANK until the next state-change re-tick (observed
        # live: a fenced {"action": "SETUP DRAKE CONTEST", ...} parsed to nothing,
        # the overlay stuck on its scaffold). Map the object's keys through the
        # SAME field_map. Gated on the reply starting with ``` or { so the
        # line-format path stays byte-identical; choices stays a JSON-string
        # passthrough for the downstream decode_choices seam.
        import json as _json

        _stripped = (text or "").strip()
        if _stripped.startswith(("```", "{")):
            _s = _stripped
            if _s.startswith("```"):
                _nl = _s.find("\n")
                if _nl != -1:
                    _s = _s[_nl + 1:]
                if _s.rstrip().endswith("```"):
                    _s = _s.rstrip()[:-3]
                _s = _s.strip()
            _a, _b = _s.find("{"), _s.rfind("}")
            if _a != -1 and _b > _a:
                try:
                    _obj = _json.loads(_s[_a:_b + 1])
                except (ValueError, TypeError):
                    _obj = None
                if isinstance(_obj, dict):
                    _l2i = {}
                    for _lab, _intn in field_map.items():
                        _l2i[_lab.lower()] = _intn
                        _l2i[_intn.lower()] = _intn
                    _jf = {}
                    for _k, _v in _obj.items():
                        _ik = _l2i.get(str(_k).strip().lower())
                        if not _ik:
                            continue
                        if _ik == "choices":
                            _jf[_ik] = _v if isinstance(_v, str) else _json.dumps(_v)
                        else:
                            _jf[_ik] = _clean(_ik, "" if _v is None else str(_v))
                    if _jf:
                        return _jf

        fields = {}
        current_key = None
        current_val = []
        for line in text.strip().splitlines():
            s = line.strip()
            if not s:
                continue
            s_clean = s.lstrip("*").rstrip("*")
            s_clean = _re.sub(r"^\*{1,2}(.*?)\*{1,2}(:)", r"\1\2", s_clean)
            matched = False
            for prefix, key in field_map.items():
                if s_clean.lower().startswith(prefix + ":"):
                    if current_key:
                        fields[current_key] = _clean(current_key, " ".join(current_val).strip())
                    current_key = key
                    current_val = [s_clean[len(prefix)+1:].strip()]
                    matched = True
                    break
            if not matched and current_key:
                current_val.append(s)
        if current_key:
            fields[current_key] = _clean(current_key, " ".join(current_val).strip())
        return fields

    def _write_fields(self, raw_response: str, cache_hit: bool = False,
                       update_ts: bool = True) -> None:
        fields = self._parse_response(raw_response)
        if not fields:
            logger.warning("No fields parsed from response (first 200 chars): %r",
                           raw_response[:200])
            return

        if "action" in fields:
            import re as _re
            plain = _re.sub(r"\[/?[AET]\]", "", fields["action"]).strip()
            fields["action"] = plain.upper()

        # Passthrough for the optional native-emit `choices` JSON array.
        # The model returns a single-line JSON list (per the OUTPUT FORMAT
        # block); _parse_response stores it as a string. Decode here and
        # write a real Python list into the artifact so the dashboard's
        # state builder picks it up via core.coach_choices.parse_choices.
        # On any failure: silently swallow and let the synthesizer
        # fallback in _state_builder cover the tick. The choices field
        # is OPTIONAL by contract.
        # Built through the shared, validated CoachOutput model so the SR
        # coach shares one decode seam with ARAM/Arena/Brawl; from_fields
        # preserves all other parsed fields (extra="allow") and only
        # decodes the choices string - byte-identical to the prior helper.
        from core.coach_output import CoachOutput
        fields["choices"] = CoachOutput.from_fields(fields).choices

        # (audit cycle 10) Mirror ARAM/Arena/Brawl pattern: surface
        # champion + ally_spells from _last_state so the dashboard
        # header pill flips immediately on SR games instead of relying
        # on the slower /api/locked-champion fallback.
        ls = getattr(self, "_last_state", None) or {}
        _champ = ls.get("champion") or ""
        if _champ:
            fields.setdefault("champion", _champ)
            _sd = ls.get("summoner_d") or ""
            _sf = ls.get("summoner_f") or ""
            if _sd or _sf:
                fields.setdefault("ally_spells", {
                    _champ: [{"spell": _sd, "cd_s": 0},
                             {"spell": _sf, "cd_s": 0}],
                })

        # 2026-05-02 (s31): force-overwrite ally_comp/enemy_comp from the
        # coach's current input. Claude's response shape doesn't include
        # comps, so the read-merge-write cycle below preserves whatever
        # was in coaching_data.json from a prior game. Without this, the
        # dashboard's RIGHT NOW / target / fight-rule panels reference the
        # PREVIOUS match's enemy comp for the first ~5 minutes of every
        # new game (until the coach engine eventually surfaces fresh
        # advice that names the actual current opponents). Use direct
        # assignment (not setdefault) - these MUST trump whatever's on
        # disk every tick.
        for _k in ("ally_comp", "enemy_comp"):
            _v = ls.get(_k)
            if _v is not None:
                fields[_k] = _v

        # Mirror live game stats from the raw gs so the dashboard top-bar
        # pills (CS / level / gold / KDA / game time) populate. Coaching
        # JSON is what file_ingest broadcasts to the WS /push channel -
        # without these keys, the pills hide via the dashboard JS's
        # `if (typeof p.cs === "number")` guards. /api/state already does
        # this via state-builder's liveclient overlay, but the WS push
        # path reads the file content directly.
        gs = getattr(self, "_last_gs", None) or {}
        for _k in ("kda", "cs", "level", "gold",
                   "game_time", "game_time_s",
                   "hp", "hp_max", "hp_pct",
                   "items", "owned_items", "enemy_team"):
            _v = gs.get(_k)
            if _v is not None:
                fields[_k] = _v

        # NOTE-003: hold the shared coaching_data_lock around the entire
        # read-modify-write cycle so the dashboard's _set_pregame /
        # /api/command refresh handlers can't clobber our update with their
        # own stale read. The lock is process-local and lives in
        # core.coaching_data_lock.
        from core.coaching_data_lock import coaching_data_lock
        retries = 3
        for attempt in range(retries):
            try:
                with coaching_data_lock():
                    current = self._read_artifact()
                    # 2026-04-27 audit: a partially-flushed file or a bad
                    # external write could leave non-dict JSON here, and
                    # current.update(...) would crash on TypeError. Treat
                    # it like a fresh start rather than propagating.
                    if not isinstance(current, dict):
                        logger.warning("coaching_data.json was %s, resetting", type(current).__name__)
                        current = self._default_data()

                    current.update(fields)
                    if "action" not in fields:
                        current["action"] = ""
                    current["mode"] = "game"

                    _pending_ds = getattr(self, "_last_ds_rows", None)
                    if _pending_ds is not None:
                        # s182: _pending_ds is now already in display_rows shape
                        # ({id, name, delta_dps, gold, delta, scorer}) - written
                        # directly. Empty list -> empty list (no picks this tick).
                        current["daemon_slayer_picks"] = list(_pending_ds)

                    imm = fields.get("immediate", "")
                    if imm:
                        log = current.get("log", [])
                        if isinstance(log, str):
                            log = [log]
                        elif not isinstance(log, list):
                            # S144-T-2418: a dict / number / null log raised
                            # on .append in every write; start a fresh one.
                            log = []
                        ts = datetime.now().strftime("%H:%M")
                        suffix = " [C]" if cache_hit else ""
                        log.append(f"[{ts}] {imm[:60]}{suffix}")
                        current["log"] = log[-12:]

                    atomic_write_text(self.data_file, json.dumps(current, indent=2))
                logger.debug("Wrote %d fields (cache=%s)", len(fields), cache_hit)
                if update_ts:
                    try:
                        from core.coaching_timestamps import write_coaching_ts as _wts
                        _wts("sr")
                    except Exception:  # noqa: BLE001
                        pass  # non-fatal
                    # Live metric streaming (feature-flagged; core.live_metrics
                    # gate). Gated on update_ts so only genuine coaching writes
                    # record - status / pregame writes (update_ts=False) skip.
                    live_metrics.stream(
                        self, current, getattr(self, "_last_gs", None) or {}, "sr")
                return
            except Exception as e:  # noqa: BLE001
                if attempt < retries - 1:
                    time.sleep(0.05)
                else:
                    logger.error("Failed to write coaching_data.json: %s", e)
                    self._last_sig = None  # S144-Q-542: not shown, so not "unchanged"

    def _read_artifact(self) -> object:
        """Return the parsed artifact, or the default dict when absent or undecodable.

        S144-T-2418: every writer of this file replaces it atomically, so
        undecodable bytes are not a transient read - they stay, and re-raising
        failed all three write attempts on every tick (the coach went dark for
        the session). An OSError (a reader racing a replace) still raises, so
        the caller's retry covers it. The value may be any JSON type; the
        caller resets a non-dict.
        """
        if not self.data_file.exists():
            return self._default_data()
        try:
            return json.loads(self.data_file.read_text(encoding="utf-8"))
        except ValueError as exc:
            logger.warning("coaching_data.json unreadable (%s), resetting",
                           type(exc).__name__)
            return self._default_data()

    def _write_status_field(self, status: str) -> None:
        # S144-Q-542: the status replaces the advice on screen, so the state it
        # was given for is coached again.
        self._last_sig = None
        self._write_fields(f"Immediate: {status}", update_ts=False)

    def _default_data(self) -> dict:
        return {
            "mode": "game",
            "action": "",
            "immediate": "", "next": "", "fight_rule": "",
            "wave": "", "objective": "", "reset_item": "",
            "risk": "", "map": "", "log": [], "pregame": "",
        }
