# RC Dashboard API Reference

All endpoints served by `web_dashboard.py` on `:8888` HTTPS (Legion).
Pydantic schemas: `dashboard/api_schema.py` (outer shapes) - `core/coaching_payload.py` (coach field).
Ground truth = `dashboard/_dispatch.py` + each `dashboard/routes_*.py` module's
`GET_ROUTES` / `POST_ROUTES` registry (this file regenerated from that registry
2026-07-17, mdclean C5). Per-module roles: `docs/ARCHITECTURE.md` archmap.

---

## Core GET endpoints

| Path | Description | Schema |
|---|---|---|
| `/api/state` | Current coach payload + health + LCU snapshot (500 ms poll target); `tft_context` and `tft_hud` see "TFT view endpoints" | `StateResponse` |
| `/api/state-stream` | SSE stream of `/api/state` on change (heartbeat every 15 s); at most 8 open streams (more get 503 `too_many_subscribers`), each closed after 600 s; a client that stops reading is dropped once one write stalls 60 s | `StateResponse` events |
| `/api/events` | RM-604: discrete live events (death/respawn/level_up/item_completed/objective_taken) as SSE with monotonic `id:`; resume via `?since=<id>` (wins) or `Last-Event-ID`; bounded 1024 ring, `gap` {from,to} when fallen off; `hello` {head} for a fresh client (late joiners read `/api/state`); `: hb` every 15 s idle. A present `?since=` that is not 1-20 ASCII digits is 400 `bad_since` (a bad `Last-Event-ID` reads as fresh). Non-SSE Accept returns JSON `{head, events, gap, state}`, `head` = the last id it returned | see `dashboard/routes_events.py` |
| `/api/health` | RC process health (`ops/runtime/health.json` + `rc_version`) | `HealthResponse` |
| `/api/health/all` | Consolidated rollup: RC + vision + DS + supervisor + cost + agent6; `why` names unknown/errored sub-probes, which cap `status` at yellow (Y-13) | `HealthAllResponse` |
| `/api/ui-version` | SHA-1 hash of static asset mtimes (dashboard hot-reload trigger) | `{"v": str}` |
| `/api/asset-stamp` | Max mtime across `dashboard._static.asset_fileset()` (`index.html` + `css/**/*.css` + `js/**/*.js`, the same set `/api/ui-version` hashes) | `{"mtime": float}` |
| `/api/cost` | Cost tracker state + daily spend | - |
| `/api/coach/trace` | Coach execution trace (last N calls) | - |
| `/api/coach/state` | Coach kill-switch state per spend gate (all `GATES`; `disabled` = disabled gate names) | - |
| `/api/session/summary` | Current session summary (kills / deaths / gold delta etc.) | - |
| `/api/history?...` | Match-history sessions (query: `scope` = `14d` default, `season` (the current ranked season), `prior_season` (the one before it; dates in `core/ranked_seasons.py`), `all`, case-insensitive; any other value is 400 `bad_scope`) | - |
| `/api/loadouts/all` | All stored loadout variants from `data/champion_loadouts.json` | - |
| `/api/home/summary` | Home-screen summary card (win rate, streak, recent matches) | - |
| `/api/replay/matches` | Replay-eligible match list from `rewind_history.db` | - |
| `/api/replay/match/<id>` | Single replay match detail | - |
| `/api/champions` | Champion list from `data/champion_profiles/*.json` | - |
| `/api/sr-draft/user-builds` | SR draft user build list | - |
| `/api/lcu-cmd-result` | LCU command last result | - |
| `/api/vision-state` | Fog-of-war state from `core/vision_tracker.py`; `{}` when absent or over 60 s old (a past game's) | - |
| `/api/decisions` | Coaching decision ring (last 24 h) | - |
| `/api/decisions/log` | Extended decision log | - |
| `/api/decisions/heartbeat` | Decision-banner heartbeat | - |
| `/api/incidents/summary` | Supervisor 24h incident roll-up (`ops/runtime/incident_summary.json`; `available:false` when absent) | - |
| `/api/diagnostics` | Full system diagnostics dump | - |
| `/api/ocr` | OCR debug: run tiered OCR on latest frame | - |
| `/metrics` | Prometheus metrics (Counter / Gauge / Histogram) | text/plain |

## Panel / feature GET endpoints (module = `dashboard/routes_<name>.py`)

| Path | Module |
|---|---|
| `/api/aram-balance` | aram_balance |
| `/api/archetype-nudge` | archetype |
| `/api/ban-suggest` | ban_suggest |
| `/api/branch-review` / `/api/branch-review/runs` | coach |
| `/api/cc-blended-ehp-threat` | cc_blended_ehp_threat |
| `/api/cc-conditional-pressure` | cc_conditional_pressure |
| `/api/cc-pairing` | cc_pairing |
| `/api/champ-benchmarks` | champ_benchmarks |
| `/api/champ-select/adaptive-summoners` | adaptive_summoners |
| `/api/champ-select/ban-suggestions` | ban_suggestions |
| `/api/champ-select/counter-picks` | pickban |
| `/api/champ-select/personal-record` | pickban |
| `/api/champ-select/pickban-recs` | pickban |
| `/api/champ-select/spell-winrates` | adaptive_summoners |
| `/api/champ-select/team-damage-mix` | pickban |
| `/api/cs-archetype-pick` | archetype |
| `/api/damage-mix` | damage_mix |
| `/api/dictionary/{augments,champion-tags,items,runes}` | dictionary |
| `/api/draft-elo` | draft_elo |
| `/api/draft-score` | draft_score |
| `/api/ds-combo` | ds_combo |
| `/api/ds-knobs` | ds_knobs |
| `/api/ds-matchup` | ds_matchup |
| `/api/ds-profile` | ds_profile |
| `/api/ds-relscore` | ds_relscore |
| `/api/ds-shape` | ds_shape |
| `/api/ds-skill-order` | ds_skill_order |
| `/api/ds-statcheck` | ds_statcheck |
| `/api/ds-sweep` | ds_sweep |
| `/api/duo-synergy` | duo_synergy |
| `/api/duration-winrate` | duration_winrate |
| `/api/item-wpa` / `/api/skill-wpa` / `/api/rune-wpa` / `/api/summspell-wpa` | *_wpa |
| `/api/last-match` | last_match |
| `/api/lcu/auto-accept` | auto_accept |
| `/api/loop-monitor` / `/loop-monitor` | loop_monitor |
| `/api/mains` / `/api/top8` | lobby_aux |
| `/api/moon-sync-status` | moon_sync |
| `/api/op-score-curve` | op_score |
| `/api/ops/drift-strip` / `/api/ops/gated-queue` / `/api/ops/seam-map` / `/api/ops/ingest-freshness` | ops_panels |
| `/api/patch-impact` | patch_impact |
| `/api/peel-priority` | peel_priority |
| `/api/perf-curve` | perf_curve |
| `/api/personal-build` / `/api/personal-context` / `/api/personal-vs` | personal_* |
| `/api/player-profile` / `/api/player-snapshot` | player_* |
| `/api/playstyle-labels` | playstyle_labels |
| `/api/post-game-rubric` / `/api/post-game-wpa` | post_game_* |
| `/api/rank-tier-bench` / `/api/role-bracket-bench` | bench_rank_tier / bench_role_bracket |
| `/api/replay/events` | replay_events |
| `/api/session-hygiene` | session_hygiene |
| `/api/snowball-elasticity` | snowball_elasticity |
| `/api/spend/gates` | coach |
| `/api/spike-curve` / `/api/spike-markers` | spike_curve / spike_markers |
| `/api/team-context` | team_context |
| `/api/vision-frame` / `/api/vision-regions` / `/api/vision-reference-states` / `/vision-calibrator` | vision_calibrator |
| `/api/ward-heat` | ward_heat |

Static assets (`routes_static`): `/`, `/css/`, `/js/`, `/data/`, `/icons/*`,
`/agent/`, `/mock/`, `/manifest.json`, `/icon.svg`, `/ops.html` (the
between-game ops panels page, which reads the three `/api/ops/*` routes).

---

## TFT view endpoints (`dashboard/routes_tft.py`, TFT-09)

Read-only JSON for the TFT lobby / in-match / post-match panes
(`docs/TFT_PROGRAM.md` sections 4 and 7). Sources: the per-round store
`data/tft/tft_rounds.db` (opened read-only, one short-lived connection per read)
and the RM-616 post-game store `data/tft_matches/`. No route makes a network
call; a missing or unreadable store reads as empty with `store` set to
`absent` / `error`; an unexpected failure is HTTP 500
`{"ok": false, "error": "internal error - see logs"}` (raw text to the log only).

| Path | Returns |
|---|---|
| `/api/tft/live` | The open match: `status` (`no_match` / `no_round` / `live` / `stale`, stale after `stale_after_s` = 120 s), `store` (`ok` / `absent` / `error`; on `error` the last payload is kept and ages), `fresh`, `age_s`, `match` (summary row), `local_key`, `round` (latest round bundle, raw `obs` / `frames` dropped), `series` (per-round rows without bundles), `opponents` (8 rows by HP: `hp`, `level_badge`, `alive`, `standing`, `hp_series` `[[round_seq, hp], ...]`, `last_board`) |
| `/api/tft/matches?limit=N` | `{ok, store, postgame_store, count, matches}`, newest first; `limit` 1-200 (default 50). Row: `id`, `match_id` (store id, or null for a match only the post-game store knows; then `id` = the game id), `game_id`, `set_id`, `queue_id`, `queue_kind`, `placement`, `placement_src`, `started_at`, `ended_at`, `open`, `in_progress` (open, started under 90 minutes ago and no post-game record yet; the list leaves only such a game out), `gt_status`, `sources`, `board` (the operator's final board, strongest first: `name`, `star`, `cost`; `[]` when no post-game record holds one). Read by History's TFT tab and Home's TFT strip (`web/js/panels/tft_history.js`) |
| `/api/tft/match/<id>` | One match by store id or game id: `{ok, found, id, source: "store", store, match, rounds_db, postgame, review, engine}`; `review` = the Post Game Review match payload for this game (the one `/api/last-match` serves for the newest TFT game; null when only the per-round store knows it), painted by the archive review; its `missing_note` says why level, gold left or last round is missing ("" when none is) `traits_from_board` marks traits counted from the final board, and `traits_note` says why that count can be too low (the set file is unfinished or lacks a unit; "" when it is complete); `rounds_db` drops raw `obs` / `frames` unless `?raw=1`; `engine` = Augur digest (`status` `no_set` / `warming` / `not_in_catalogue` / `no_comp` / `ready`, plus `comp` and `milestones` versus that comp's top-4 medians). 404 `bad_id` / `not_found` |
| `/api/tft/match/<any>?fixture=<name>` | A scrubbed fixture (`tests/fixtures/tft_rounds/<name>.json` first, then `data/tft/exports/`), `source: "fixture"`; the scrub guard runs on every load, so an unscrubbed file is 404 `fixture_not_found` |
| `/api/tft/icon/<category>/<apiName>?set=N` | A cached icon from `data/tft/icon_cache/` (`tft/assets/icon_cache.py`; category `champion` / `item` / `trait` / `augment`), `image/png` or `image/jpeg` by its bytes, `Cache-Control: private, max-age=3600`. 404 `{"ok": false, "error": "not_cached"}` when not cached; nothing is fetched |
| `/api/tft/scouting` | `{ok, available, age_s, scouting}`: the opponent scouting digest (`tft/tft_scouting.py`) as published; `available: false` when absent or unreadable |
| `/api/tft/engine/milestones?set=N` | Augur (`engine`, `schema`) + `{ok, set_id, status, milestones, catalogue}`; `status` `warming` (the model builds on a background thread) / `no_history` / `ready` |
| `/api/tft/engine/planner?set=N` | `{..., status, live_status, planner}`: prior top-4 comp choices with hover digests; on a fresh round the choices count live contest from the other boards |
| `/api/tft/engine/pairs?set=N&queue_kind=<kind>` | `{..., status, queue_kind, suppressed, pairs}` (RM-1117): RM-893's ordered unit-pair placement deltas over the finished matches' lobby rows (RM-1095), built on the engine thread. `pairs` = `{rows, min_count, units: {api: {count, hist, mean, top4, won, insufficient}}, pairs: [{self, partner, count, place, delta, delta2, insufficient, rank}]}`; a pair under `min_count` has `insufficient: true` and `rank: null`. No `queue_kind` = Double Up and Hyper Roll left out; one of `normal` / `ranked` / `hyper_roll` / `double_up` / `other` = only that kind; anything else is 400 `bad_queue_kind`. Post-game only (RM-892, B4 RM-189): while a game is live `pairs` is null and `suppressed` is `"live_game"` |
| `/api/tft/engine/recommend?set=N&comp=<comp_id>` | `{..., status, live_status, suppressed, recommendation}` on the latest captured round. B4 (RM-189): while a game is live (health flags via `core/live_game_gate.py`, or the round is still fresh) `recommendation` is null and `suppressed` is `"live_game"` |

`/api/state` carries `tft_context` (`docs/TFT_PROGRAM.md` section 4.1), the one
server-side TFT context authority: `{"active": bool, "phase": "lobby" | "match" |
"post" | null, "queue_id": int | null, "source": "mode_key" | "lcu_queue" |
"standalone" | "last_match" | null}`. Lobby comes from the LCU queue through
`core/queue_modes.py` (1090, 1100, 1130, 1160, 1220, 1230, 6110); `post` holds for
30 min after a TFT match while the client is post-game or idle.

`/api/state` also carries `tft_hud` (`tft/hud/publish.py`), the stage, level, gold
and own HP as their readers last had them: no coach file and no model call on the
path. It is joined to the cached payload at serve time, and a new read is pushed on
`/api/state-stream` at once.

- The key is ABSENT outside a TFT game (any other `mode_key`, or no game open) and
  before the first read.
- Shape: `{"fresh": bool, "captured_at": float, "stale_after_s": 15.0, "fields": {...}}`.
  `fresh` = at least one field is not stale; `captured_at` = the newest field's.
- `fields` holds `stage` (`"3-2"`), `level`, `gold`, `hp`, each only once read:
  `{"value", "src", "captured_at", "stale"}`, plus `conf` (0-1, `ocr` only) and
  `game_s` (game clock of the read, `eog` only). `captured_at` is the epoch the value
  was read off its source (for the screen, when the frame was grabbed).
- `src`: `gep` (Overwolf event feed), `ocr` (local screen read), `eog` (the client's
  per-round file, own HP only, written about once a round).
- `stale: true` = nothing has confirmed the value for `stale_after_s`. A client may
  show it only marked as old. After 45 s (`HUD_HOLD_S`, one carousel) `value` is
  `null`: show no number, and never the older `coach` copy in its place. Exception:
  an `hp` read after the per-round file was written keeps its value, `stale: true`,
  for as long as that older file is still being confirmed; the next combat's file
  replaces it.

---

## POST endpoints

| Path | Body schema | Description |
|---|---|---|
| `/api/input` | `InputRequest` | Write `text` into `coaching_data.json.pregame` (coach reads next cycle) |
| `/api/command` | `CommandRequest` | Dashboard command: `force_vision` \| `refresh` \| `clear_pregame` |
| `/api/console-error` | `{kind, message, source, lineno, colno, stack, url}` | Relay browser JS errors to RC log (10 Hz server-side throttle) |
| `/api/analyze` | `{}` | Trigger Phase 3 supervisor analysis at `:8890` (synchronous, 30 s timeout) |
| `/api/ds-preview` | `DsPreviewRequest` | Top-8 items for a champion from `rank_for_primary_archetype()` (the champion's archetype scorer; the `archetype` body field overrides the stored pick). Posted by `active_match.js` and `champ_select.js`. Past the server's POST-wide gates: a full build is 200 with `ranked: []` and `reason` = `build_complete`; 400 = a body the schema rejects (`bad_request_body`), an empty `champion` or an ambiguous seam flag; 503 = the engine call failed, for example down, timed out or an engine error status; 500 = an uncaught handler failure |
| `/api/build-order` | `BuildOrderRequest` | Contextual DS-backed build-order plan |
| `/api/build-plan` | - | Build-plan panel payload (`routes_build_plan`) |
| `/api/aram-comp-verdict` | - | Deterministic ARAM comp-balance verdict |
| `/api/archetype-nudge/dismiss` | - | Dismiss the first-purchase mismatch nudge |
| `/api/cs-archetype-pick` | - | Store a champ-select archetype pick |
| `/api/coach-choice` | - | A/B tutoring-coach choice submit (`routes_coach_choice`) |
| `/api/coach/toggle` | `{enabled: bool}` | Enable/disable live coaching |
| `/api/champ-select-coach` | `{champion, allies, enemies}` | Trigger champ-select coaching |
| `/api/decisions/<id>` | `{choice}` | Record a coaching decision choice |
| `/api/decisions/respond_active` | - | Respond to the active decision banner |
| `/api/last-match/ingest` | - | Ingest the newest finished match |
| `/api/lcu-cmd` | `{command, args?}` | Send raw LCU command (admin gate) |
| `/api/lcu/auto-accept` | - | Toggle ready-check auto-accept |
| `/api/loadout/apply` | `{variant_id}` | Apply a saved SR loadout via LCU |
| `/api/loadout/list` | `{champion?, mode?}` | List available loadout variants |
| `/api/loadout/rune-pages` | - | Rune-page ops via LCU |
| `/api/scouting` | - | Player-scouting rank fan-out; each player row also carries `opening` (RM-613 opening tendencies from local timelines, '-' on thin samples, `null` when the read failed) |
| `/api/sr-draft/apply` | `{profile_id}` | Apply SR draft coaching profile |
| `/api/sr-draft/user-builds` | `{builds: [...]}` | Save SR user build list |
| `/api/team-context/refresh` | `TeamContextRefreshRequest` | Force team-context recompute |
| `/api/tft/match/<id>/export` | `{name?}` (`[A-Za-z0-9_-]`, max 64) | Write the match's scrubbed fixture (players `P1`..`P8`, relative times) to `data/tft/exports/<name>.json`; returns `{ok, match_id, name, path}`. 400 `bad_name`, 404 `not_found`, 422 `scrub_failed` (fixed reply; the violation detail goes to `logs/` only, RM-835), 503 `store_unavailable` (also when a read of the store fails) |
| `/api/tft/gep` | `{type, gameId, ts, event}` (`rc-gep/src/main.js` `toForwardEnvelope`) | One scrubbed Overwolf event from the rc-gep companion. Only the info keys of `rc-gep/src/features.js` `INFO_MAP` are kept (never augments or the opponent roster), and of a game event its name. Stage, level, gold and own HP go to `/api/state` `tft_hud` as `src: "gep"`; the event is appended to `data/tft/gep_events.jsonl` (5 MiB cap, oldest dropped). 202 `{ok, kept}`, also for an event RC drops, so the companion does not spool it; 503 `journal_unavailable` when the log cannot be written |
| `/api/top8` | - | Lobby top-8 refresh |
| `/api/vision-reference` / `/api/vision-regions` | - | Vision-calibrator reference/region writes |

---

## NOT on `:8888` - Mission Control (`:8895`)

These two live in `dashboard/routes_*.py` alongside the dashboard modules above, but
`dashboard/_dispatch.py` does NOT register them: `mc/routes.py` mounts them on the
Mission Control server (`mc/server.py`, `PORT = 8895`, loopback only). They are
listed here only so a reader who greps `dashboard/routes_loop_*` does not conclude
they are reachable on `:8888` - they are not.

| Path | Method | Module | Served by |
|---|---|---|---|
| `/api/loop-status` | GET | loop_status | `mc/routes.py` -> `:8895` |
| `/api/loop-control` | POST | loop_control | `mc/routes.py` -> `:8895` |

`:8895` is a JSON API and nothing else. The Mission Control web UI (`web/mc/`)
was removed on 2026-09-20: `mc/handler.py` has no `WEB_DIR`, no static
handler and no document root, so a GET that matches no route in the table
above is a JSON 404 (the final `self._send_json(404, ...)` of `do_GET` in
`mc/handler.py`). There is no page to load.

**`/api/loop-control` actions and the arm-then-confirm gate.** The nine side
-effect actions are `stop`, `resume`, `set_directive`, `clear_directive`,
`fire_lane`, `queue_intent`, `steer`, `interrupt_preview` and `interrupt`.
Three of them are IRREVERSIBLE and are gated server-side by
`dashboard/_arm_confirm.py`, enforced at the route layer in
`dashboard/routes_loop_control.route_action`: `fire_lane`, `queue_intent` and
`interrupt` (the `GATED_ACTIONS` tuple in `dashboard/_arm_confirm.py`). The gate used to live in the
deleted page's JavaScript; it is now on the server, so a `curl` cannot skip
it. Two further actions drive it:

| Action | Body | Returns |
|---|---|---|
| `arm` | `{"action":"arm","target_action":"<gated action>", ...}` | `arm_token` + an `idempotency_key` |
| `disarm` | `{"action":"disarm","arm_token":"..."}` | always 200; discards the token |

Re-send the real action with that `arm_token` inside the window. An unarmed
gated call returns **HTTP 409** with `{"ok": false, "refused": "arm_required"}`
(409 is a state conflict, not a malformed body and not an outage - the 409
branch of `route_action` in `dashboard/routes_loop_control.py`). The window
defaults to 60 s and is overridable with env `RC_MC_ARM_WINDOW_S` (a
non-finite or non-positive value takes the default; above 3600 s it is clamped
to 3600 s, `MAX_WINDOW_S` in `dashboard/_arm_confirm.py`). The other
six actions are not gated.

(`/api/loop-monitor` + `/loop-monitor` ARE on `:8888` - different module,
`dashboard/routes_loop_monitor.py`, registered in `_dispatch.py`.)

---

## NOT on `:8888` - Daemon Slayer (`:8860`)

The engine is its own server, `agents/daemon_slayer/server.py`: 34 routes plus
the `GET /` index page, bound to `127.0.0.1` by default, plain HTTP, not HTTPS,
with no auth token. Its Host gate answers 421 to a name this machine does not
answer to. This file does not list those routes: the docs list is the
`server.py` row of the module map in `docs/DAEMON_SLAYER.md`, and each POST
route's body keys are parsed in its `_route_*` handler. `/api/ds-preview` above
makes its ranking call over HTTP through `core/daemon_slayer_client.py`, but
computes its `capability_gap` field in the RC process
(`core/ds_capability_gap.py`), so an `:8860` restart does not reload that code.

---

## Authentication

`dashboard/server.py` binds `127.0.0.1` in every launcher profile, and no environment
variable changes it, so `:8888` answers this machine only
(`docs/rulings/2026-12-08-remote-lcu-control.md` R0). The Host gate below refuses a name this machine does not
answer to, but it is not a credential: the server's own gates ask no credential of
a GET or of a POST outside the control list. One route module adds its own check:
`dashboard/routes_recordings.py` asks for the same token when `RC_DASH_TOKEN` is set.

The control list (`is_control_endpoint`, `dashboard/_handler.py`) is `/api/command`,
`/api/input`, `/api/analyze`, `/api/lcu-cmd`, `/api/loadout/apply`,
`/api/sr-draft/apply`, `/api/lcu/auto-accept`, `/api/vision-reference`,
`/api/coach-choice`, and every POST under `/api/decisions/`. Each of those passes two
gates:

- The peer decides first (`control_peer_allowed`, `dashboard/server.py`).
  Loopback and this machine's own address pass; anything else gets 403, token or not.
  A local reverse proxy or tunnel connects from loopback, so everyone it forwards
  passes: run none in front of `:8888`.
- With `RC_DASH_TOKEN` set, every peer, loopback included, must send it as
  `X-RC-Token`, or the answer is 401.

## Error shapes

Refusals the server sends before a route answers. The first three rows run on every
method, before any route. The 404 answers a POST that no route matches, and a GET that
neither a route nor a proxy path matches. The others are POST only (`do_POST`,
`dashboard/_handler.py`; `dispatch_post`, `dashboard/_dispatch.py`, for
`bad_request_body`). All are JSON with the token under `error`, except the 404, which
is `text/plain`; a refused HEAD gets the headers alone.

| Status | Token | When |
|---|---|---|
| 400 | `bad_header_block` | The header parse lost lines of the block, so a `Host` could be hidden |
| 400 | `bad_request_target` | The target is not `/...` (or `*` with `OPTIONS`) |
| 421 | `misdirected_host` | A `Host` line names anything but loopback (`localhost`, `127.0.0.0/8`, `::1`), or carries an IPv6 zone id; a non-loopback IP literal is refused too (`is_allowed_host`, `core/http_host_gate.py`) |
| 403 | `cross_origin` | `Origin` or `Referer` is present and fails the same-origin rule (`_same_origin_ok`) |
| 411 | `length_required` | The body is chunked |
| 400 | `bad_body` | `Content-Length` is negative or not an integer, or the body is not a JSON object |
| 413 | `payload_too_large` | `Content-Length` is over 1 MiB |
| 408 | `body_read_timeout` | The declared body did not arrive within 10 s |
| 403 | `control_peer_refused` | Control POST, peer not admitted, token or not |
| 401 | `unauthorized` | Control POST, peer admitted, token set, `X-RC-Token` missing or wrong |
| 400 | `bad_request_body` | The body fails the route's request model; the reply adds a `fields` list |
| 404 | `not found` | No route matches, and for a GET no proxy path either |

A GET under `SUPERVISOR_PROXY_PATHS` (`dashboard/_handler.py`) that no route claims goes
to the `:8890` supervisor. Nothing answering there is 502 JSON
`supervisor_unreachable`; an upstream error keeps its status with a fixed JSON `error`
line, never the upstream body. `/api/minimap-crop` answers 204 in both cases.
A profile that runs no Phase 3 (`RC_PHASE3_SERVICE=off`, the packaged profile) forwards
nothing: every proxy path is answered in the dashboard process
(`dashboard/_phase3_local.py`). The `coaches.adaptation_hint` reads and
`/api/locked-champion` give the `:8890` reply, the paths that need the Phase 3
scheduler give its empty shape (`/api/task/<id>` is 404 `task not found`),
`/api/minimap-crop` is 204, and a path under a proxy prefix that names no route is 503
JSON `phase3_not_in_profile`.

The stdlib `http.server` answers some requests itself, with an HTML body, not JSON (a
HEAD gets the headers alone): 501 for a method with no handler (`PUT`, `DELETE`,
`OPTIONS`, `HEAD`; only GET and POST are served), 414 or 431 for a request line or
header line over its 64 KiB limit, 431 for 100 or more header lines, and 400 or 505
for a request line or HTTP version it cannot parse, which can arrive as bare HTML with
no status line. An HTTP/0.9 GET is closed with no reply. With the TLS pair (`ops/tls/rc.pem`, `ops/tls/rc-key.pem`) a
plain-HTTP connection to `:8888` gets a 301 to HTTPS (`dashboard/server.py`) and reaches
none of the above; without the pair the server speaks plain HTTP and all of it applies.

Past those gates a route answers for itself. A JSON failure usually carries an
`error` string, and some routes add keys beside it (`{"ok": false, "error": ...}`).
A failure sent through `send_error` (`dashboard/_errors.py`) is status 500 by default
with the line `internal error - see logs` unless the route passes its own, and the
exception itself is never in the body. An exception nothing catches (one that
leaves the route and its dispatcher) is answered by the handler itself, GET or POST: the
same 500 with the same line, and the connection is closed. If the route had already begun
its reply, nothing more is written and the connection closes. A success with nothing to report is usually `{"ok": true}`.

**Distribution build: LCU writes refused.** In a distribution build (the
`DISTRIBUTION_BUILD` marker, `is_distribution()` in `core/distribution.py`;
`docs/rulings/2026-12-08-remote-lcu-control.md` R1) the routes that write the League
client answer HTTP 403 with `{"ok": false, "error": "lcu_writes_disabled"}`, every peer,
loopback included, before the body is used: `POST /api/lcu-cmd` and
`POST /api/loadout/apply` (the `_lcu_queue_write` wrapper, `dashboard/routes_loadout.py`)
and `POST /api/lcu/auto-accept` (`dashboard/routes_auto_accept.py`). In the same build
`GET /api/lcu/auto-accept` answers 200 with `enabled` false. The own-box checkout (no
marker) is unchanged.

**rc-shell origin.** The desktop shell loads only a loopback origin: `validateOrigin`
in `rc-shell/src/config.js` accepts `localhost`, `127.0.0.0/8` and `::1` and refuses
every other host (`host-not-allowed`). There is no per-host allow-list any more; the
old `{localHosts}` argument is ignored, and a stale `ops/local_hosts.json` widens
nothing.
