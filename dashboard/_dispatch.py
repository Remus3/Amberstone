# arch: route registration | section=dashboard | frozen=no
"""Route dispatcher for the dashboard HTTP server.

Slice 2C (2026-05-01): replaces the giant `if/elif self.path == ...`
chain in web_dashboard._Handler.do_GET / do_POST. Each routes_*
module exposes:

  GET_ROUTES  : list[tuple[matcher, handler]]    handler(h)
  POST_ROUTES : list[tuple[matcher, handler]]    handler(h, body)

`matcher` is `(path: str) -> bool`. `handler` is called with the
BaseHTTPRequestHandler (so it can use `self._send` etc.) and, for
POST, the parsed JSON body (already validated upstream for size).

Routes are tried in registration order; first match wins. An unmatched
path returns False and dashboard/_handler.py answers 404 (the legacy
web_dashboard elif chains are gone; every route lives in a routes_* module).

Phase 4.1 (s143): POST bodies for paths in _REQUEST_MODELS are
validated against dashboard.api_schema before dispatch. Originally
warnings-only; since RM-243 an invalid body is REJECTED with a 400 that
names each field (see `_validate_request_body`). Since s144 true-audit
cycle 74 that 400 names at most _MAX_FIELD_ERRORS fields plus one summary
entry, and one rejected request writes ONE log line, however many fields
are wrong.
"""
import importlib
import json
import logging
from http.server import BaseHTTPRequestHandler

from pydantic import ValidationError

from dashboard.api_schema import (
    BuildOrderRequest,
    CommandRequest,
    DsPreviewRequest,
    InputRequest,
    TeamContextRefreshRequest,
)

log = logging.getLogger("rc.dispatch")

# -- matcher factories ------------------------------------------------
# Bodies live in dashboard/_matchers.py (2026-07-31, Mission Control S10) so
# they can be imported without pulling in api_schema + pydantic. Re-exported
# here because 40-plus route modules already import them from this module.
from dashboard._matchers import equals, prefix  # noqa: E402,F401


# -- registry (cached so each request doesn't rebuild the list) -------

_GET_CACHE: list | None = None
_POST_CACHE: list | None = None


def _gather_get() -> list:
    global _GET_CACHE
    if _GET_CACHE is None:
        from dashboard import (routes_static, routes_state, routes_history,
                               routes_diag, routes_coach, routes_champions, routes_skins,
                               routes_ban_suggest,
                               routes_cc_blended_ehp_threat,
                               routes_cc_conditional_pressure,
                               routes_cc_pairing,
                               routes_peel_priority,
                               routes_ops_panels,
                               routes_ds_combo, routes_ds_knobs,
                               routes_ds_shape,
                               routes_ds_matchup,
                               routes_ds_profile,
                               routes_ds_sweep,
                               routes_ds_relscore, routes_ds_statcheck,
                               routes_ds_skill_order,
                               routes_aram_balance,
                               routes_auto_accept,
                               routes_damage_mix, routes_draft_elo,
                               routes_duo_synergy,
                               routes_item_wpa,
                               routes_skill_wpa,
                               routes_rune_wpa,
                               routes_summspell_wpa,
                               routes_loadout,
                               routes_loop_monitor,
                               routes_lobby_aux, routes_metrics,
                               routes_moon_sync,
                               routes_pickban, routes_adaptive_summoners,
                               routes_ban_suggestions, routes_dictionary,
                               routes_personal_context,
                               routes_personal_build,
                               routes_player_profile,
                               routes_player_snapshot,
                               routes_duration_winrate,
                               routes_patch_impact,
                               routes_snowball_elasticity,
                               routes_champ_benchmarks,
                               routes_bench_role_bracket,
                               routes_bench_rank_tier,
                               routes_perf_curve,
                               routes_op_score,
                               routes_personal_vs,
                               routes_post_game_rubric,
                               routes_post_game_wpa,
                               routes_replay_events,
                               routes_recordings,
                               routes_spike_curve,
                               routes_spike_markers,
                               routes_sr_draft, routes_sr_user_builds,
                               routes_team_context,
                               routes_ward_heat,
                               routes_archetype, routes_last_match,
                               routes_session_hygiene,
                               routes_playstyle_labels,
                               routes_draft_score,
                               routes_tft,
                               routes_vision_calibrator)
        _GET_CACHE = (list(routes_static.GET_ROUTES)
                      + list(routes_state.GET_ROUTES)
                      + list(routes_history.GET_ROUTES)
                      + list(routes_diag.GET_ROUTES)
                      + list(routes_coach.GET_ROUTES)
                      + list(routes_champions.GET_ROUTES)
                      + list(routes_skins.GET_ROUTES)
                      + list(routes_ban_suggest.GET_ROUTES)
                      + list(routes_cc_blended_ehp_threat.GET_ROUTES)
                      + list(routes_cc_conditional_pressure.GET_ROUTES)
                      + list(routes_cc_pairing.GET_ROUTES)
                      + list(routes_peel_priority.GET_ROUTES)
                      + list(routes_ops_panels.GET_ROUTES)
                      + list(routes_ds_combo.GET_ROUTES)
                      + list(routes_ds_knobs.GET_ROUTES)
                      + list(routes_ds_shape.GET_ROUTES)
                      + list(routes_ds_matchup.GET_ROUTES)
                      + list(routes_ds_profile.GET_ROUTES)
                      + list(routes_ds_sweep.GET_ROUTES)
                      + list(routes_ds_relscore.GET_ROUTES)
                      + list(routes_ds_statcheck.GET_ROUTES)
                      + list(routes_ds_skill_order.GET_ROUTES)
                      + list(routes_aram_balance.GET_ROUTES)
                      + list(routes_auto_accept.GET_ROUTES)
                      + list(routes_damage_mix.GET_ROUTES)
                      + list(routes_draft_elo.GET_ROUTES)
                      + list(routes_duo_synergy.GET_ROUTES)
                      + list(routes_item_wpa.GET_ROUTES)
                      + list(routes_skill_wpa.GET_ROUTES)
                      + list(routes_rune_wpa.GET_ROUTES)
                      + list(routes_summspell_wpa.GET_ROUTES)
                      + list(routes_loadout.GET_ROUTES)
                      + list(routes_loop_monitor.GET_ROUTES)
                      + list(routes_lobby_aux.GET_ROUTES)
                      + list(routes_metrics.GET_ROUTES)
                      + list(routes_moon_sync.GET_ROUTES)
                      + list(routes_pickban.GET_ROUTES)
                      + list(routes_adaptive_summoners.GET_ROUTES)
                      + list(routes_ban_suggestions.GET_ROUTES)
                      + list(routes_dictionary.GET_ROUTES)
                      + list(routes_personal_context.GET_ROUTES)
                      + list(routes_personal_build.GET_ROUTES)
                      + list(routes_player_profile.GET_ROUTES)
                      + list(routes_player_snapshot.GET_ROUTES)
                      + list(routes_duration_winrate.GET_ROUTES)
                      + list(routes_patch_impact.GET_ROUTES)
                      + list(routes_snowball_elasticity.GET_ROUTES)
                      + list(routes_champ_benchmarks.GET_ROUTES)
                      + list(routes_bench_role_bracket.GET_ROUTES)
                      + list(routes_bench_rank_tier.GET_ROUTES)
                      + list(routes_perf_curve.GET_ROUTES)
                      + list(routes_op_score.GET_ROUTES)
                      + list(routes_personal_vs.GET_ROUTES)
                      + list(routes_post_game_rubric.GET_ROUTES)
                      + list(routes_post_game_wpa.GET_ROUTES)
                      + list(routes_replay_events.GET_ROUTES)
                      + list(routes_recordings.GET_ROUTES)
                      + list(routes_spike_curve.GET_ROUTES)
                      + list(routes_spike_markers.GET_ROUTES)
                      + list(routes_sr_draft.GET_ROUTES)
                      + list(routes_sr_user_builds.GET_ROUTES)
                      + list(routes_team_context.GET_ROUTES)
                      + list(routes_ward_heat.GET_ROUTES)
                      + list(routes_archetype.GET_ROUTES)
                      + list(routes_last_match.GET_ROUTES)
                      + list(routes_session_hygiene.GET_ROUTES)
                      + list(routes_playstyle_labels.GET_ROUTES)
                      + list(routes_draft_score.GET_ROUTES)
                      + list(routes_tft.GET_ROUTES)
                      + list(routes_vision_calibrator.GET_ROUTES))
    return _GET_CACHE


def _gather_post() -> list:
    global _POST_CACHE
    if _POST_CACHE is None:
        from dashboard import (routes_static, routes_state, routes_history,
                               routes_diag, routes_coach,
                               routes_auto_accept,
                               routes_build_plan,
                               routes_coach_choice,
                               routes_loadout,
                               routes_lobby_aux, routes_metrics,
                               routes_sr_draft, routes_sr_user_builds,
                               routes_team_context,
                               routes_archetype, routes_last_match,
                               routes_tft, routes_tft_gep,
                               routes_vision_calibrator)
        # RM-2163: POST /api/scouting (League per-player rank fan-out) is not
        # shipped in a distribution bundle, so its module is an optional import.
        try:
            scouting_post = list(
                importlib.import_module("dashboard.routes_scouting").POST_ROUTES)
        except ImportError:
            scouting_post = []
        _POST_CACHE = (list(routes_static.POST_ROUTES)
                       + list(routes_state.POST_ROUTES)
                       + list(routes_history.POST_ROUTES)
                       + list(routes_diag.POST_ROUTES)
                       + list(routes_coach.POST_ROUTES)
                       + list(routes_auto_accept.POST_ROUTES)
                       + list(routes_build_plan.POST_ROUTES)
                       + list(routes_coach_choice.POST_ROUTES)
                       + list(routes_loadout.POST_ROUTES)
                       + list(routes_lobby_aux.POST_ROUTES)
                       + list(routes_metrics.POST_ROUTES)
                       + scouting_post
                       + list(routes_sr_draft.POST_ROUTES)
                       + list(routes_sr_user_builds.POST_ROUTES)
                       + list(routes_team_context.POST_ROUTES)
                       + list(routes_archetype.POST_ROUTES)
                       + list(routes_last_match.POST_ROUTES)
                       + list(routes_tft.POST_ROUTES)
                       + list(routes_tft_gep.POST_ROUTES)
                       + list(routes_vision_calibrator.POST_ROUTES))
    return _POST_CACHE


def dispatch_get(handler: BaseHTTPRequestHandler) -> bool:
    """Try each registered GET route in order. Returns True if one
    matched and handled the request (the handler is responsible for
    writing a response). Returns False if no route matched."""
    path = handler.path
    for matcher, fn in _gather_get():
        if matcher(path):
            fn(handler)
            return True
    return False


# -- POST body validation (rejecting since RM-243) ---------------------

# Path -> pydantic Request model. Only paths listed here are validated;
# unmapped paths pass through silently (no false-warning noise on
# routes that haven't been schema'd yet). Path lookup matches
# equals()-style routes - strip query string before lookup so
# `/api/input?foo=1` still validates.
_REQUEST_MODELS = {
    "/api/input":                   InputRequest,
    "/api/command":                 CommandRequest,
    "/api/ds-preview":              DsPreviewRequest,
    "/api/build-order":             BuildOrderRequest,
    "/api/team-context/refresh":    TeamContextRefreshRequest,
}

# s144 true-audit cycle 74: bounds on what one rejected body can produce.
# Measured before them: the handler admits a 1 MiB body
# (dashboard/_handler.py _MAX_POST_BYTES), and POST /api/ds-preview - not a
# control endpoint, so any LAN peer reaches it - with `items` holding ~524k
# integers produced 524268 pydantic errors. Each was logged as its own WARNING
# line (one request evicted the day's logs: the file handler keeps 3 MB x 4
# per day) and all of them went back in a 35.5 MB 400 body. A forbidden extra
# key (InputRequest / CommandRequest forbid extras) was also echoed back as
# the field label at full length. Twenty fields is far more than any real
# sender's mistake; the summary entry keeps the total visible.
_MAX_FIELD_ERRORS = 20
_MAX_FIELD_CHARS = 128
_MAX_MSG_CHARS = 200


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...(+{len(text) - limit} chars)"


def _validate_request_body(path: str, body) -> "list[dict] | None":
    """Validate a POST body against api_schema.

    Returns None when the body is acceptable (or the path is unmapped), else
    a list of ``{"field", "msg"}`` dicts - pydantic's location and generic
    message only, never the raw ValidationError text or the offending INPUT
    (RM-134). At most ``_MAX_FIELD_ERRORS`` errors are listed, in pydantic's
    order; when there are more, one last entry with an empty ``field`` says
    how many were not shown. A field label (which can be a caller-chosen
    extra KEY) is clipped to ``_MAX_FIELD_CHARS``. ONE summary line is logged
    at WARNING per rejected body (s144 true-audit cycle 74).

    RM-243 (2026-10-03): this used to DETECT the defect, LOG it, return None,
    and let `dispatch_post` dispatch the bad body anyway. Flipped to reject
    after the per-route production survey the row required:
      * logs/: 32 retained day logs carry ZERO `request_body[` warnings, and
        sibling rc.* loggers (rc.lcu, rc.resources) are measured to reach that
        sink, so no live traffic currently fails any of the six models;
      * senders read: /api/input main.js `{text}`; /api/command dev.js and
        screen_read.js `{command}`; /api/ds-preview active_match.js and
        champ_select.js `{champion, mode, level|0, items: [str], archetype?,
        enemies?}`; /api/build-order active_match.js / build_order.js (adds
        slots / incumbent / enemies - extras are allowed on that model);
        /api/team-context/refresh tools/lcu_agent._build_team_context_body
        `{queue_id: int, roster: [{puuid, summoner_name, team_id,
        locked_champion}]}`. (A sixth model, for POST /api/speak, went with
        that route in RM-762: it had no in-tree sender.)
    """
    base = path.split("?", 1)[0]
    model_cls = _REQUEST_MODELS.get(base)
    if model_cls is None:
        return None
    if not isinstance(body, dict):
        log.warning("request_body[%s]: expected dict, got %s",
                    base, type(body).__name__)
        return [{"field": "", "msg": "expected a JSON object"}]
    try:
        model_cls.model_validate(body)
    except ValidationError as exc:
        total = exc.error_count()
        errors = []
        for err in exc.errors(include_url=False, include_input=False,
                              include_context=False)[:_MAX_FIELD_ERRORS]:
            loc = ".".join(str(x) for x in err["loc"])
            errors.append({"field": _clip(loc, _MAX_FIELD_CHARS),
                           "msg": _clip(str(err["msg"]), _MAX_MSG_CHARS)})
        hidden = total - len(errors)
        log.warning("request_body[%s]: %d invalid field(s): %s%s",
                    base, total,
                    "; ".join(f"{e['field']}: {e['msg']}"
                              for e in errors[:5]),
                    f" (+{total - min(total, 5)} more)" if total > 5 else "")
        if hidden > 0:
            errors.append({"field": "",
                           "msg": f"{hidden} more invalid field(s) not shown"})
        return errors
    return None


def dispatch_post(handler: BaseHTTPRequestHandler, body: object) -> bool:
    """Same as dispatch_get but for POST. `body` is the parsed JSON
    payload (dict) extracted upstream."""
    path = handler.path
    errors = _validate_request_body(path, body)
    if errors:
        handler._send(400, json.dumps({"error": "bad_request_body",
                                       "fields": errors}).encode("utf-8"),
                      "application/json")
        return True
    for matcher, fn in _gather_post():
        if matcher(path):
            fn(handler, body)
            return True
    return False
