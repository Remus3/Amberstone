"""RC's configuration for the FLEET-KIT v12 test guard (FLEET-COMMON item 16 d;
MAIN 2026-10-08 2031 ORDER step 6). `tests/conftest.py` passes these to
`ops/fleet_kit/fleet_test_guard.install()`; `tests/test_fleet_kit_v12_race_guards.py`
pins them. Plain data, no imports, so the conftest and the test read one copy.

ENV_ROOTS - every env var RC code reads to locate a runtime root (a directory or
file it WRITES), except the ones `tests/conftest.py` already redirects. The kit's
function-scoped fixture sets each to tmp_path/<sub> for every test, so a call-time
reader, or a child process a test starts, writes under tmp instead of the live tree.
Already redirected by the conftest and left there on purpose (set in os.environ at
IMPORT, so a child process started before any fixture runs inherits them; or by a
dedicated per-test fixture): RC_HOOK_LOG, RC_SIBLING_SWEEP_RUN_LOG,
RC_NOTIFY_JSONL, RC_MOMENT_MARKS_JSONL, RC_MOMENT_MARKS_DIR,
RC_LANE_PROGRESS_ROOT, RC_FUSION_SHADOW_PATH, RC_PHASE3_LOG_DIR (RM-812: bound
into agents/_supervisor_common.LOG_ROOT at import, i.e. during collection, so a
per-test value would arrive too late), RC_VISION_SYNC_DIR (RM-828 (c): bound
into vision_server/_config.SYNC_DIR and created at import, same reason),
RC_COST_HEALTH_WATCHDOG_LOG (S144-Q-124: bound into the tool's `_LOG` when a
copy executes, which a test body may do after every fixture ran).
Not runtime roots, left out on purpose: RC_VISION_BASE and RC_PSEUDO_BASE (URLs),
RC_TRACER_ROOT (the tree the write tracer READS), RC_SELF_CAST_LOG (an on/off flag),
RC_TRACER_REPORT (its default is already the system temp dir, never the live tree).

EXTRA_IGNORE - files under the kit's watched dirs that RC's own scheduled inbox
tick (RC-InboxResponder, every 5 min) rewrites while a suite runs, added to the
kit's IGNORE for the same reason the kit ignores inbox_status.json: a change the
live tick made says nothing about a test. Kit v14 (MAIN 2026-10-09 0930 step 3):
passed as install(..., extra_ignore=EXTRA_IGNORE), which ADDS to the kit IGNORE;
the v14 IGNORE itself now holds every *.lock and headless_budget.json, so
inbox_tick.lock and headless_budget.json left this list. Kit v19 board files
(SS 2026-10-24 1525 FIX to MAIN): fleet_board render / pushed rewrite
board/status.json and board/state.json at every interactive board render, in
the main checkout (not env-routable). Kit v21 added both (v23 also board.html)
to the kit IGNORE, so they left this list (tests/test_fleet_kit_v14.py flags
any overlap). RM-874 (s133): the per-session lane driver
ops/loop/control/lane_prompts/s<NNN>_lane_driver.py (gitignored, main checkout,
not env-routable) rewrites two files of its own on its own cadence while suites
run - write_state() -> s<NNN>_<lane>_state.json at every claim / launch / wait,
and build_prompt() -> the rendered directive s<NNN>-<lane>.md once per cycle -
and three s133 batches ERRORED at the guard teardown on exactly those paths. Its
*.log / *.jsonl / *.tmp writes and the kit spawn writers (headless_budget.json,
inbox_status.json, progress/, lanes/) are in the kit IGNORE already. The two
globs carry the session tag as three digits because the driver is re-copied per
session under its session tag (s115 precedent); they stay inside lane_prompts/
and never match the driver's sources (*.py, *.tmpl) or any other control file.
RM-874 residual (s134 M1c gated run: 8 teardown ERRORs + the NOW-6 nested run,
all green in isolation): the s134 driver adds s<NNN>_<lane>_last.json (its
per-cycle result record) and s<NNN>_reports/<lane>_<run_id>.md (the headless
lane worker's report); the reports glob is the one sanctioned subdirectory.
s165 C11: the s144 driver's O2 back-off adds s<NNN>_<lane>_backoff.json
(lane_backoff.check state_path; teardown ERROR on s144_ds / s144_gated);
pinned by tests/test_fleet_guard_lane_backoff_ignore_s165.py.
s188 C2: tools/bot_merge_check.py write_state() advances
ops/loop/control/bot_merge_check.json whenever the landing / /done read-back
runs, and s187 ran one mid-suite (4 teardown ERRORs, one per xdist worker);
pinned by tests/test_fleet_guard_bot_merge_check_ignore_s188.py.
ASCII only.
"""

ENV_ROOTS = {
    "RC_INTENT_CONTROL_DIR": "intent_control",
    "RC_INTENT_BASE": "intent_base",
    "RC_OCR_SHADOW_PATH": "ocr_shadow.jsonl",
    "RC_VISION_MERGE_SHADOW_PATH": "vision_merge_shadow.jsonl",
    "RC_HEADLESS_ENV_LOG": "headless_route.log",
    "RC_LOGGER_CENSUS_REPORT_DIR": "logger_census",
    "RC_PHASE3_DB_DIR": "phase3_db",
    "RC_PHASE3_STATE_DIR": "phase3_state",
    "RC_LANE_WORKTREE_BASE": "lane_worktrees",
    "RC_AGENT_STATE_FILE": "rc_agent_state.json",
    "RC_MOON_SYNC_STATE": "moonsync_state",
    "RC_ROFL_ARCHIVE_DIR": "rofl_archive",
    # RM-776: agents/agent2_backend/ws_server.py logs/ws/{ingest,push}.log root;
    # a test's `python -m agents.agent2_backend.ws_server` child inherits it.
    "RC_WS_LOG_DIR": "ws_logs",
    # RM-788: tools/sibling_name_sweep.py BYPASS report log (default
    # ops/runtime/sibling_sweep_bypass.log beside the tool's own checkout).
    "RC_SIBLING_SWEEP_BYPASS_LOG": "sibling_sweep_bypass.log",
    # RM-812: tools/liveclient_relay.py logs/liveclient_relay.log (import-time
    # FileHandler); tests/test_agent_relay_audit.py imports it in a child.
    "RC_LIVECLIENT_RELAY_LOG": "liveclient_relay.log",
    # RM-812: vision_server/_config.py <repo>/moon_vision_server.log
    # (import-time basicConfig); a key-lookup test imports it in a child.
    "RC_VISION_SERVER_LOG": "moon_vision_server.log",
    # RM-812: modules/cache_engine.decisions_db_path() data/decisions.db, read
    # at call time (performance_tracker.save_rating -> coaches.feedback).
    "RC_DECISIONS_DB": "decisions.db",
    # RM-2092: agents/daemon_slayer/server.py logs/daemon_slayer.log, read at
    # call time by install_file_log (serve_forever); a child DS inherits it.
    "RC_DS_LOG_FILE": "daemon_slayer.log",
}

EXTRA_IGNORE = (
    "ops/loop/control/inbox_tick_last.json",
    "ops/loop/control/inbox_held/*",
    # RM-874: live lane driver state (write_state, tmp then replace).
    "ops/loop/control/lane_prompts/s[0-9][0-9][0-9]_*_state.json",
    # RM-874: live lane driver's rendered per-cycle directive (build_prompt).
    "ops/loop/control/lane_prompts/s[0-9][0-9][0-9]-*.md",
    # RM-874 residual (s134 M1c): the s134 driver's per-cycle result record
    # (s<NNN>_<lane>_last.json) and its headless lane workers' reports
    # (s<NNN>_reports/<lane>_<run_id>.md), both written mid-suite.
    "ops/loop/control/lane_prompts/s[0-9][0-9][0-9]_*_last.json",
    "ops/loop/control/lane_prompts/s[0-9][0-9][0-9]_reports/*.md",
    # s165 C11: the live driver's empty-cycle back-off state (MAIN ORDER
    # 2026-11-14 0930 O2): s<NNN>_lane_driver.backoff_state_path() ->
    # s<NNN>_<lane>_backoff.json, written / unlinked by
    # ops/loop/lane_backoff.check() on its own cadence while suites run.
    "ops/loop/control/lane_prompts/s[0-9][0-9][0-9]_*_backoff.json",
    # ops/loop/control/inbox_pending_orders.json left this list at kit v30: the
    # kit IGNORE now carries it (RM-2053, closed).
    # s188 C2: the bot-merge watermark, advanced by a live run of
    # tools/bot_merge_check.py (the landing / /done read-back) mid-suite; four
    # s187 teardown ERRORs, one per worker. Pinned by
    # tests/test_fleet_guard_bot_merge_check_ignore_s188.py.
    "ops/loop/control/bot_merge_check.json",
)
