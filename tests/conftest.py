"""Shared pytest fixtures for the RC test suite.

`reset_cs_retention_between_tests` - `dashboard._state_builder.build_state()`
holds a *process-global* last-champ_select across the fast no-draft
(ARAM / Mayhem / Arena) champ-select -> game transition (see
`dashboard/_cs_retention.py`). That persistence is correct in
production (the dashboard polls at 500ms and the view must survive the
transient loss) but it bleeds across `build_state()` test calls in a
single pytest process: a test that supplies a champ_select caches it,
then a later test expecting *no* champ_select gets the stale one
re-spliced. This autouse fixture resets the cache before every test so
isolation lives in exactly one place rather than scattered per-file
setUps. Lazy import keeps conftest collection dependency-free for
test runs that never touch the dashboard.

`redirect_shadow_paths_to_tmp` - the det-coach + HZ-C1/C2 shadow writers
default their jsonl target to a module-level `SHADOW_PATH` constant under
the repo's real data/ dir, and the dashboard state-builder calls them with
NO path argument. Any test that exercises `build_state()` therefore
appended junk rows (my_champion="Champ0", mode="client") to the PRODUCTION
shadow logs on every suite run (HZ-D4 root cause 2). Both writers read the
module global at call time (`target = path if path is not None else
SHADOW_PATH`), so monkeypatching the module attribute redirects every
default-path write to tmp_path. Explicit `path=` arguments (the normal
test seam) are unaffected. Modules that fail to import are skipped so
conftest collection stays dependency-free.
"""
from __future__ import annotations

import hashlib
import importlib
import itertools
import logging
import os
import sys
import tempfile
import threading
import types
from pathlib import Path
from unittest import mock

import pytest

# NOW-7 logger-leak GATE, ARMED: a test that leaves logging state changed gets
# a teardown error naming the leaker. Importing the hook names registers them
# on this conftest. RC_LOGGER_LEAK_REPORT=1 = report-only (rows, no failures);
# RC_LOGGER_LEAK_GATE=0 disarms one run; nested child pytests (outer pid a live
# ancestor) are inert, a stale inherited stamp is ignored, and any inert run
# prints a banner in the terminal summary.
# See tests/_logger_leak_report.py.
from tests._logger_leak_report import (  # noqa: F401,E402
    pytest_runtest_call,
    pytest_runtest_setup,
    pytest_runtest_teardown,
    pytest_terminal_summary,
)
from tests import _suite_tmp_cleanup  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[1]

# ===========================================================================
# RM-406 - IMPORT-TIME HERMETICITY
#
# Everything in this section runs when pytest IMPORTS this conftest, which is
# strictly before collection. A fixture cannot do this work, not even a
# session-scoped autouse one: both defects below are armed by a test module's
# IMPORT, and collection imports every test module in the worker before the
# first fixture runs. By the time a fixture executes, the logging handler is
# already attached to the live file and the watcher thread is already ticking.
#
# WHY THIS IS NOT PARANOIA - the census that produced this section was
# MEASURED on 2026-09-11 with `tools/live_write_tracer.py` over
# `pytest tests -n 8 --dist loadfile`, counting BYTES ACTUALLY WRITTEN and
# attributing each to the running nodeid. A before/after filesystem diff was
# deliberately NOT used: daemons and other sessions write these same trees
# concurrently on Legion, so a file that changes during a suite run attributes
# nothing to the suite.
# ===========================================================================

# One directory per worker PROCESS. `tmp_path_factory` does not exist at
# import time, and both pytest and the tracer already ignore the system temp
# tree, so plain `mkdtemp` is the right tool at this point in the lifecycle.
# RM-828 (d): removed again at `pytest_unconfigure` (below) and at interpreter
# exit, so a run leaves no `rc-suite-logs-*` dir behind in %TEMP%.
_SUITE_LOG_DIR = Path(tempfile.mkdtemp(prefix="rc-suite-logs-"))
_suite_tmp_cleanup.remove_dir_at_exit(_SUITE_LOG_DIR)


def pytest_unconfigure(config):
    _suite_tmp_cleanup.remove_dir(_SUITE_LOG_DIR)


# RM-451: `tools/rc_facts.py` appends every fire to the LIVE hook log unless
# `RC_HOOK_LOG` redirects it, and the responder dry cycle reads a null-session
# row there as a violation. Set in os.environ at IMPORT, unconditionally, so an
# in-process call AND every child process that inherits the environment
# resolves to this per-worker tmp file. A test that needs its own log still
# passes `path=` or its own env. Guarded by tests/test_hook_log_live_isolation.py.
os.environ["RC_HOOK_LOG"] = str(_SUITE_LOG_DIR / "hook_invocations.jsonl")

# RM-688: tools/sibling_name_sweep.py appends one run record per sweep run to the
# live ops/runtime/sibling_sweep_runs.jsonl unless this redirects it. Same reasoning
# as RC_HOOK_LOG. Guarded by tests/test_sibling_sweep_run_record_rm688.py.
os.environ["RC_SIBLING_SWEEP_RUN_LOG"] = str(_SUITE_LOG_DIR / "sibling_sweep_runs.jsonl")

# S144-Q-124: tools/cost_health_watchdog.py `_log_line` appends to logs/ unless
# this redirects it. The session-scoped redirect_spec_loaded_tool_logs_to_tmp
# below runs ONCE, so a copy made later (a lazy import or a spec-load inside a
# test body) kept the checkout path; the tool reads this when it executes, so
# every copy lands here. Same file the session redirect names. Guarded by
# tests/test_cost_health_watchdog_log_env_s144q124.py.
os.environ["RC_COST_HEALTH_WATCHDOG_LOG"] = str(_SUITE_LOG_DIR / "cost_health_watchdog.log")

# Y-02: core/operator_notify holds every notifier that reaches a person (the
# desktop toast, a later phone push) while RC_NOTIFY_HOLD=1, so no test - in
# process or in a child that inherits this env - can pop a toast on the
# operator's desktop. The jsonl floor still writes, so it is redirected to the
# per-worker tmp dir unconditionally (same reasoning as RC_HOOK_LOG above).
# Guarded by tests/test_operator_notify.py.
os.environ.setdefault("RC_NOTIFY_HOLD", "1")
os.environ["RC_NOTIFY_JSONL"] = str(_SUITE_LOG_DIR / "operator_notify.jsonl")

# RM-638: core/moment_marks resolves its jsonl + per-game pin dir from these at
# CALL time; the post-game collector attaches marks on every _capture, so any
# collector test would otherwise read / write the live ops/runtime tree.
os.environ["RC_MOMENT_MARKS_JSONL"] = str(_SUITE_LOG_DIR / "moment_marks.jsonl")
os.environ["RC_MOMENT_MARKS_DIR"] = str(_SUITE_LOG_DIR / "moment_marks_by_game")

# RM-812: agents/_supervisor_common.py binds LOG_ROOT (logs/agents/) from this
# at IMPORT, and test modules import it during collection, before any fixture
# runs - so a per-test ENV_ROOTS entry would arrive too late. The ephemeral
# spawn (agents/_supervisor_ephemeral.py) appends agent<N>.log / task-<id>.log
# there by plain file I/O, which the FileHandler redirect below cannot see:
# measured, tests/test_supervisor_ephemeral_auth_env.py and
# tests/test_headless_route_spawn_paths.py wrote 13+ live task logs a run.
# A supervisor child a test starts inherits it too.
# Guarded by tests/test_live_log_isolation_rm812.py.
os.environ["RC_PHASE3_LOG_DIR"] = str(_SUITE_LOG_DIR / "agents")

# RM-828 (c): vision_server/_config.py binds SYNC_DIR from this and mkdirs it at
# IMPORT, which is during collection - same reasoning as RC_PHASE3_LOG_DIR. Left
# unset, the import created <repo>/moon_sync_inbox/ (the live channel inbox in
# the main checkout) and tests/test_vision_server_http_hardening.py wrote its
# probe files into and beside it. Guarded by tests/test_vision_sync_dir_rm828c.py.
os.environ["RC_VISION_SYNC_DIR"] = str(_SUITE_LOG_DIR / "moon_sync_inbox")

# FLEET-KIT v14 (MAIN 2026-10-09 0930 step 4): RC tests acquire lanes through
# the kit (ops/loop/lanes.py -> fleet_lanes.try_acquire_lane -> worktree_path),
# which reads the user variable FLEET_SIDECAR_ROOT (process env first, then the
# registry). An EMPTY value turns it off, so the suite never depends on the
# machine variable. Set at IMPORT so child processes inherit it. Guarded by
# tests/test_fleet_kit_v14.py.
os.environ["FLEET_SIDECAR_ROOT"] = ""

# FLEET-KIT v35 section 4a / v36 section 4 (MAIN 2026-12-03 1915, 2026-12-04
# 2105): the machine state the kit reads is pinned away from the suite, at
# IMPORT so child processes inherit it. A spawn test never sees tonight's real
# rollout claim (FLEET_ROLLOUT_CLAIMS_DIR -> a suite-private dir), a real
# ~/.fleet/quiet_window.json (FLEET_QUIET_WINDOW empty = no window), or the
# live session transcripts (FLEET_SESSION_ROOTS empty = the statusline never
# reads BUSYnn). Guarded by tests/test_fleet_kit_v36.py.
os.environ["FLEET_ROLLOUT_CLAIMS_DIR"] = str(_SUITE_LOG_DIR / "fleet_rollout_claims")
os.environ["FLEET_QUIET_WINDOW"] = ""
os.environ["FLEET_SESSION_ROOTS"] = ""

# WA9 (s185 C45a / C47): core/runtime_paths.py routes every runtime write to
# RC_STATE_ROOT, and the packaged profile falls back to the REAL per-user
# folder %APPDATA%\Amberstone\backend for an installed bundle when it is
# unset. C45a's early runs (a staged bundle in tmp carries the marker) wrote
# into the operator's real profile, a test config\vision_token.txt included.
# Pinned at IMPORT to a suite-private dir, before any RC module computes a
# state path, so in-process resolves AND every child that inherits the
# environment stay out of %APPDATA% (APPDATA itself is left alone: child
# interpreters read their user site-packages through it). A test that needs
# another root passes its own `environ`. Guarded by
# tests/test_state_root_isolation_s185c47.py.
_SUITE_STATE_ROOT = _SUITE_LOG_DIR / "rc_state_root"
os.environ["RC_STATE_ROOT"] = str(_SUITE_STATE_ROOT)

# s182 S1 (rulings R5): tft/tft_set.py reads a gitignored runtime set-data dir
# (default <repo>/data/tft/setdata) beside the tracked data/meta files. A real
# Set 19 file on the operator's box would otherwise change ingested_sets() and
# resolve_set() for every test that reads the repo-root defaults, so the dir is
# pinned at IMPORT to a path that never exists (child processes inherit it).
# Guarded by tests/test_tft_setdata_runtime_cache_s182.py.
os.environ["RC_TFT_SETDATA_DIR"] = str(_SUITE_LOG_DIR / "tft_setdata_absent")

# RM-383: `core/vision_token.py` raises at IMPORT when neither `RC_VISION_TOKEN`
# nor `config/vision_token.txt` exists, and that file is gitignored, so every
# worktree and hermetic checkout went red at collection. A throwaway default is
# applied ONLY when BOTH are absent. Never when the file exists: the env var
# BEATS the file in the resolver, so a default in the primary checkout would
# swap the operator's real token for a dummy. The value is deliberately not
# 32-hex shaped (same fence as tests/test_ci_vision_token_env.py). The resolver
# itself is untouched, so the real runtime path still fails loud.
# Guarded by tests/test_conftest_vision_token_default.py.
_VISION_TOKEN_TEST_DEFAULT = "pytest-dummy-not-a-real-token-loopback-only"
# WA9 (s185 C47): core/vision_token.py reads <state root>/config/vision_token.txt,
# and the state root is pinned above, so that (absent) file is the one checked.
_VISION_TOKEN_CONFIG_PATH = _SUITE_STATE_ROOT / "config" / "vision_token.txt"


def _apply_vision_token_test_default(environ, config_path) -> bool:
    """Set the test default in ``environ`` iff env AND file are both absent.

    A blank env value counts as absent, matching `core.vision_token._resolve`.
    Any config file that EXISTS blocks the default, whatever it holds: an empty
    or unreadable operator file is the operator's problem to see, not ours to
    paper over. Returns whether the default was applied. Never writes a file.
    """
    current = environ.get("RC_VISION_TOKEN")
    if current and current.strip():
        return False
    if Path(config_path).exists():
        return False
    environ["RC_VISION_TOKEN"] = _VISION_TOKEN_TEST_DEFAULT
    return True


_VISION_TOKEN_DEFAULT_APPLIED = _apply_vision_token_test_default(os.environ, _VISION_TOKEN_CONFIG_PATH)

# FLEET-KIT v12 RACE GUARDS (FLEET-COMMON item 16 d; MAIN 2026-10-08 2031 ORDER
# step 6): the kit's test guard. Its SESSION fixture fails a run that changed live
# tree state (ops/loop/control, moon_sync_inbox, moon_sync_outbox; the kit's
# ledger / progress / claims / locks / lanes / board ignores plus the live inbox
# tick's and lane drivers' (RM-874) own files, passed as extra_ignore since
# kit v14; new inbox files allowed). Its FUNCTION fixture points every env var
# in tests/_fleet_guard_config.ENV_ROOTS at tmp_path/<sub>. Loaded by file path
# so ops/fleet_kit never goes on sys.path. Pinned by
# tests/test_fleet_kit_v12_race_guards.py. Never set FLEET_TEST_GUARD=off in a
# gate run.
from tests import _fleet_guard_config  # noqa: E402


def _load_fleet_test_guard():
    import importlib.util as _ilu

    cached = sys.modules.get("fleet_test_guard")
    if cached is not None:
        return cached
    spec = _ilu.spec_from_file_location(
        "fleet_test_guard", _REPO_ROOT / "ops" / "fleet_kit" / "fleet_test_guard.py")
    mod = _ilu.module_from_spec(spec)
    sys.modules["fleet_test_guard"] = mod
    spec.loader.exec_module(mod)
    return mod


fleet_test_guard = _load_fleet_test_guard()
fleet_test_guard.install(
    globals(), root=_REPO_ROOT,
    env_roots=_fleet_guard_config.ENV_ROOTS,
    extra_ignore=_fleet_guard_config.EXTRA_IGNORE)

_REAL_LOG_DIR = _REPO_ROOT / "logs"
# RM-812: live log FILES outside logs/. vision_server/_config.py builds its
# FileHandler on <repo>/moon_vision_server.log at IMPORT, so a test module that
# imports it during collection (before the RC_VISION_SERVER_LOG fixture runs)
# opened - and in a fresh checkout created - the live file. Measured from
# tests/test_p2w1_app_a.py and tests/test_api_key_single_lookup_env_apikey.py.
_REAL_LOG_FILES = frozenset({_REPO_ROOT / "moon_vision_server.log"})


def _tmp_log_path(filename):
    """Map a path under the repo's real `logs/` (or one of `_REAL_LOG_FILES`)
    onto `_SUITE_LOG_DIR`.

    Anything else is returned byte-identical, so a test
    that hands a handler its own `tmp_path` keeps exactly the path it asked
    for and no assertion on that path can change meaning. That is the
    `ValueError` arm below and it is the only arm allowed to hand back the
    caller's own path.

    WHY `OSError` MUST NOT SHARE THAT ARM: `resolve()` can fail on Windows for
    a path the OS declines to canonicalise (a reserved device name, a bad
    reparse point, a dead network root). Returning `filename` there returns
    the LIVE path, so the handler opens the operator's real `logs/` file and
    the redirect becomes a silent no-op - which reinstates the exact defect
    this whole patch exists to prevent, with nothing anywhere reporting it.
    An undecidable path is therefore routed INTO tmp, never back out to the
    live tree: a stray file in a throwaway directory costs nothing, a stray
    append to the operator's log is the bug.
    """
    try:
        candidate = Path(filename)
    except TypeError:  # a file descriptor or an exotic path-like
        return filename
    try:
        resolved = candidate.resolve()
    except OSError:
        # Lexical absolutisation: no filesystem access, so it cannot raise the
        # way `resolve()` just did, and it still answers "under logs/?" for
        # every path that is not reached through a symlink.
        try:
            resolved = Path(os.path.abspath(str(candidate)))
        except (OSError, ValueError):
            digest = hashlib.sha256(
                str(filename).encode("utf-8", "replace")).hexdigest()[:16]
            return str(_SUITE_LOG_DIR / f"unresolvable-{digest}.log")
    if resolved in _REAL_LOG_FILES:
        return str(_SUITE_LOG_DIR / resolved.name)
    try:
        rel = resolved.relative_to(_REAL_LOG_DIR)
    except ValueError:  # not under logs/ - hand back exactly what was asked for
        return filename
    out = _SUITE_LOG_DIR / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    return str(out)


_orig_file_handler_init = logging.FileHandler.__init__


def _hermetic_file_handler_init(self, filename, *args, **kwargs):
    """Every file-logging handler the suite builds lands in tmp, not `logs/`.

    ROOT CAUSE, and why the fix is here rather than in one module:
    `agents/_supervisor_common.py` runs `log = _build_logger()` at IMPORT,
    and `_build_logger` then attached its RotatingFileHandler to BOTH the
    "supervisor" logger and the "rc" logger. Every RC module logs under
    `rc.*`, so the instant any test imports anything that reaches
    `agents._supervisor_common`, the whole worker's `rc.*` traffic was teed
    into the operator's live `logs/agents/supervisor.log`. (RM-909 (d) moved
    the "rc" tee into `_install_rc_log_tee()`, called only by
    `agents.supervisor.main()`; the "supervisor" logger's own file handler is
    still built at import, so this redirect still applies.) MEASURED: 182940
    bytes across 850 distinct tests in one run - by a wide margin the largest
    single leak in the census, and NOT attributable to any of those 850 tests,
    which is exactly why a per-test fix was never going to find it.

    Patching the class constructor rather than that one module is deliberate.
    `_build_logger` early-returns when `lg.handlers` is truthy, so a redirect
    that arrives after the logger is built does nothing at all; and six other
    live logs (phase_watcher, lcu_agent, liveclient_relay, data_pipeline,
    daemon_slayer_extract, hotkey_listener) were opened by the same run
    through the same mechanism in their own modules. One constructor covers
    every one of them, plus the module that has not been written yet.
    `logging.handlers.RotatingFileHandler` and the Timed/Watched variants all
    funnel through `logging.FileHandler.__init__`, so rotation targets move
    with the base file.

    What this CANNOT catch: a module that writes a log with plain file I/O
    instead of the logging package (`tools/cost_health_watchdog.py` `_log_line` does
    exactly that - see `redirect_spec_loaded_tool_logs_to_tmp`), a handler
    constructed before this conftest is imported (swept below), and anything
    written by a SUBPROCESS, which has its own interpreter and never sees
    this patch.
    """
    return _orig_file_handler_init(self, _tmp_log_path(filename), *args, **kwargs)


logging.FileHandler.__init__ = _hermetic_file_handler_init


def _repoint_existing_live_log_handlers():
    """Relocate handlers that were built BEFORE this module was imported.

    The constructor patch above only governs handlers created from here on.
    The repo-root `conftest.py` and any `-p` plugin are imported first, so a
    handler on the live tree can already exist by now. Replacing the handler
    object (rather than mutating `baseFilename` and reopening the stream) is
    the conservative move: the stream lifecycle stays entirely inside the
    logging package. One replacement per ORIGINAL handler, because
    `_install_rc_log_tee` shares a single handler instance between two loggers and
    swapping per-logger would leave the second one pointed at the live file.

    RM-1030: the originals are closed once EVERY logger has been swept, and
    so is a live-log handler that no logger holds. Measured 2026-10-27:
    `python tests/test_hotkey_lowlevel_decoder.py` imports
    tools.hotkey_listener before its `pytest.main([__file__])` loads this
    conftest, so the "rc.hotkey" original stayed open on the live
    logs/hotkey_listener.log for the whole run.
    """
    replacements = {}
    originals = {}
    loggers = [logging.getLogger()]
    loggers += [lg for lg in logging.Logger.manager.loggerDict.values()
                if isinstance(lg, logging.Logger)]
    for lg in loggers:
        for handler in list(lg.handlers):
            base = getattr(handler, "baseFilename", None)
            if not base:
                continue
            moved = _tmp_log_path(base)
            if moved == base:
                continue
            repl = replacements.get(id(handler))
            if repl is None:
                repl = logging.FileHandler(moved, encoding="utf-8", delay=True)
                repl.setFormatter(handler.formatter)
                repl.setLevel(handler.level)
                replacements[id(handler)] = repl
                originals[id(handler)] = handler
            lg.removeHandler(handler)
            lg.addHandler(repl)
    # Closed only AFTER the loop: a shared original is still held by a logger
    # the loop has not reached yet, so closing it mid-sweep is premature. Past
    # this point no logger in the manager holds an original. A FileHandler in
    # append mode that is emitted to after close() reopens its file, so a
    # stray direct reference degrades to the old behaviour, never to a raise.
    attached = {id(h) for lg in loggers for h in lg.handlers}
    for ref in list(logging._handlerList):
        handler = ref()
        if handler is None or id(handler) in attached:
            continue
        base = getattr(handler, "baseFilename", None)
        if base and _tmp_log_path(base) != base:
            originals.setdefault(id(handler), handler)
    for handler in originals.values():
        handler.close()


_repoint_existing_live_log_handlers()


def _disabled_hot_reload_watcher(project_root):
    """Stand-in for `core.hot_reload.start_watcher` - starts nothing.

    THE MOST DAMAGING ROW IN THE CENSUS, and the one that is not about bytes.
    `web_dashboard._start_hot_reload_watcher` calls `start_watcher(_APP_DIR)`
    at MODULE level (import time). So merely importing
    `web_dashboard` - which several test modules do at collection - starts a
    daemon thread that polls every non-frozen `.py` in the repo every 2
    seconds and, on any change, writes `restart_trigger.txt`
    (`HotReloadWatcher` in `core/hot_reload.py`, via `atomic_write_text(self.trigger, ...)`). That file is the supervisor's reload signal -
    writing it is how an operator asks for a restart - so the suite hands the
    live stack a restart request as a side effect. It fired for real during
    the 2026-09-11 baseline run: 15 bytes, credited to
    `tests/test_replay_build_order_validate.py::test_first_purchase_min_earliest`,
    which has nothing whatever to do with hot reload. The thread also wrote
    `ops/runtime/hot_reload.json` from two separate workers.

    Stated precisely, because the obvious stronger claim is not supported:
    the tracer proves the PYTEST process wrote the signal. It does NOT prove
    that write is the one a given supervisor restart consumed, and it cannot -
    the PRODUCTION watcher writes the same file whenever any non-frozen .py
    changes, so editing this very conftest also triggers one. Two plausible
    authors for one observed restart is exactly the attribution problem the
    in-process tracer exists to avoid; do not close the gap by assuming.

    Attribution is meaningless for a defect like this and that is the lesson:
    the writes land on whichever test happens to be running when the 2-second
    tick comes round, so every nodeid in the report is an innocent bystander
    and no amount of reading those three tests would ever have found the
    cause. Nothing joins the thread either, so it outlives the test that made
    it - the same shape as `_no_live_tft_ocr` below.

    A never-started Thread is returned rather than None because the real
    function's contract is to return one; a caller that stores it or checks
    `.is_alive()` keeps working.
    """
    return threading.Thread(target=lambda: None, daemon=True,
                            name="hot-reload-watcher-disabled")


try:
    from core import hot_reload as _hot_reload_mod
except Exception:  # noqa: BLE001 - keep conftest collection dependency-free
    _hot_reload_mod = None
else:
    _hot_reload_mod.start_watcher = _disabled_hot_reload_watcher


# Every `core.*_shadow` module that owns a module-global `SHADOW_PATH`,
# enumerated rather than sampled. Four of these were listed here before
# RM-406; the 2026-09-11 census caught four MORE appending to the live corpora
# (aram_coach 2946 bytes, objective_playbook 1260, macro_response 960,
# anvil 541), which is the signature of a hand-maintained list rather than a
# missing mechanism - the mechanism worked perfectly for the rows it knew
# about. The remaining five are listed for the same reason: a shadow writer
# that has not leaked YET differs from one that has only in which test got
# written first. Pinned by `tests/test_suite_does_not_write_live_tree.py`,
# which fails if the tree grows a `SHADOW_PATH` this tuple does not carry.
# `tools.anvil_shadow_probe` (RM-873) only READS the corpus core.anvil_shadow
# writes, but its default is the same live file, so it is redirected too.
_SHADOW_MODULES = (
    "core.anvil_shadow",
    "core.aram_coach_shadow",
    "core.arena_coach_shadow",
    "core.augment_shadow",
    "core.champ_select_shadow",
    "core.det_coach_shadow",
    "core.ds_coach_shadow",
    "core.hz_build_shadow",
    "core.hz_choice_shadow",
    "core.live_benchmark_band_shadow",
    "core.macro_response_shadow",
    "core.objective_playbook_shadow",
    "core.replay_narrative_shadow",
    "tools.anvil_shadow_probe",
)


@pytest.fixture(autouse=True)
def reset_cs_retention_between_tests():
    try:
        from dashboard._cs_retention import reset_cs_retention
    except Exception:  # noqa: BLE001
        yield
        return
    reset_cs_retention()
    yield


@pytest.fixture(autouse=True)
def reset_rewind_live_writer_staging_between_tests():
    """`lib/rewind_live_writer.py` keeps its staged-Timer cap and in-flight
    target claims process-global (correct in production: one process, one
    game end at a time). Between tests a Timer still pending from one test
    holds a cap slot and a claim in the next, so a later test reads
    `staged_cap_reached` / `duplicate_target` (CI run 37183631213). Only
    touched when the module is already imported; pending real Timers are
    cancelled so none fires into a later test."""
    yield
    rlw = sys.modules.get("lib.rewind_live_writer")
    if rlw is None:
        return
    for t in list(getattr(rlw, "_STAGED_TIMERS", [])):
        cancel = getattr(t, "cancel", None)
        if isinstance(t, threading.Thread) and callable(cancel):
            try:
                cancel()
            except Exception:  # noqa: BLE001
                pass
    reset = getattr(rlw, "_reset_staging_for_tests", None)
    if callable(reset):
        reset()


@pytest.fixture(autouse=True)
def no_live_game_window(monkeypatch):
    """S156 S7: ``vision_server._frame._game_window`` reads the live desktop's
    League / TFT window (read-only Win32) on every GDI grab, so a frame test
    would change with whatever is open on the box running the suite. Stub it
    to "no window" for every test; a test that wants a window injects one.
    Only touched when the module is already imported (test modules import it
    at collection). It rides the shared ``monkeypatch`` instance, so a test's
    own ``monkeypatch.undo()`` reaches the real seam."""
    frame = sys.modules.get("vision_server._frame")
    if frame is not None and hasattr(frame, "_game_window"):
        monkeypatch.setattr(frame, "_game_window", lambda: None)


@pytest.fixture(autouse=True)
def reset_lockfile_notice_between_tests():
    """`lcu/lockfile_notice.py` dedupes the LCU lockfile-missing notice across
    every client in the process, so its episode state is process-global for the
    same reason the cache above is: correct in production, cross-contaminating
    between tests. Without this, one test's open gap episode suppresses the
    next test's first notice and the failure reads as "no logs triggered"."""
    try:
        from lcu.lockfile_notice import current
    except Exception:  # noqa: BLE001
        yield
        return
    attached = current()
    if attached is not None:
        attached.reset()
    yield


@pytest.fixture(scope="module", autouse=True)
def no_lcu_poller_outlives_its_module():
    """RM-909: a thread that can reach a live LcuClient must not outlive the
    test module that started it. The reset above cannot help against one: it
    keeps calling `connect()` on the real clock and re-arms the process-wide
    notice filter inside whatever test runs next (the kit v24 gated-suite
    red, LEDGER 1919). Measured source: 6 TftWorker poll threads from
    tests/snapshot_regressions/test_app_authority.py. tests/_lcu_poller_guard.py
    says what "can reach" means; anything found is stopped first, so the
    failure here cannot cascade into later modules."""
    from tests import _lcu_poller_guard
    before = set(threading.enumerate())
    yield
    leaked = _lcu_poller_guard.check_module(before)
    if leaked:
        pytest.fail(
            "RM-909: this test module left thread(s) that can reach a live "
            "LcuClient (stopped now): " + "; ".join(leaked)
            + ". Stop or shut down every worker / poller the module starts.",
            pytrace=False)


@pytest.fixture(autouse=True)
def no_scheduler_compactor_outlives_its_test(monkeypatch):
    """RM-983 (RM-909 follow-up (c)): every agent1 Scheduler built with the
    default `compact_interval_s` starts an hourly daemon "agent1-compact"
    thread. Measured: 30 left alive by test_rm853_task_last_error_scrub.py,
    21 and 20 by the two task-queue reconciler files. tests/_scheduler_compactor_guard.py
    records each one a test starts and stops it at the test's teardown."""
    from tests import _scheduler_compactor_guard
    started = _scheduler_compactor_guard.track(monkeypatch)
    yield
    _scheduler_compactor_guard.stop(started)


@pytest.fixture(autouse=True)
def reset_idempotency_table_between_tests():
    """`dashboard/_idempotency.py` holds the operator-intent replay table in a
    process-global OrderedDict with a 900 s TTL, so a key remembered by one
    test is still remembered by every later test in the same worker.

    LANE 8 CYCLE 29. That leak produced a CI failure which read as a platform
    bug and was not one. `test_session_intents.py` and
    `test_loop_control_contention.py` share the literal key
    a1b2c3d4-0000-4000-8000-000000000001; when xdist put both files on one
    worker, the second file's halt_save POST replayed the first file's answer,
    performed NO side effect, and the contention test failed with
    "replace_fails(...) never fired: 0 matching attempts" - which looks exactly
    like the win32-only fault injector this lane fixed in cycle 26, and is
    instead ordinary cross-file state leakage. It reproduces on Windows in
    under two seconds by running those two files in one process.

    Isolating here rather than per-file on purpose: the correct fixture already
    existed as the autouse `clean_table` fixture of test_loop_control_idempotency.py and had done since S2, which
    is precisely why the class stayed open - a guard that one file opts into
    does not cover the file that has not been written yet."""
    try:
        from dashboard import _idempotency
    except Exception:  # noqa: BLE001
        yield
        return
    _idempotency.clear()
    yield
    _idempotency.clear()


@pytest.fixture(autouse=True)
def redirect_shadow_paths_to_tmp(monkeypatch, tmp_path):
    """Suite hermeticity: no test may append to the repo's real shadow logs
    (data/det_coach_shadow.jsonl / hz_choice_shadow.jsonl /
    hz_build_shadow.jsonl). See the module docstring for the HZ-D4 root
    cause. monkeypatch restores the real SHADOW_PATH after each test."""
    for mod_name in _SHADOW_MODULES:
        try:
            mod = importlib.import_module(mod_name)
        except Exception:  # noqa: BLE001
            continue
        current = getattr(mod, "SHADOW_PATH", None)
        if current is not None:
            # The real basename, not the module stem. `core.ds_coach_shadow`
            # writes `ds_coach_hints_shadow.jsonl`, so deriving the name from
            # the module would silently rename the corpus under a test's feet
            # and any assertion on `SHADOW_PATH.name` would flip.
            monkeypatch.setattr(mod, "SHADOW_PATH",
                                tmp_path / "shadow" / Path(current).name)


# RF5 (test hermeticity sibling sweep). Two production writers hardcode a
# module-global prod path and take NO ``path`` argument, so a caller has no tmp
# seam at all - the only defense against pollution is redirecting the global:
#   core.coach_trace.append()    -> _TRACE_FILE = data/coach_trace.jsonl
#   core.ds_calibration.log_ds_run() -> _LOG_PATH = data/ds_calibration.jsonl
# Both read the global at call time, so setattr redirects the write itself.
# (The shadow writers are handled above; ds_coach_shadow / decision_detector /
# loop_controller are already driven with an explicit path= or per-test
# monkeypatch by every caller.) monkeypatch restores the real globals after
# each test. Mirrors the SHADOW_PATH precedent (item 386) + the loop_controller
# Headless account routing (operator contract 2026-10-02). Every headless
# `claude` spawn path now asks `ops/loop/headless_env.py` for a proxy route and
# REFUSES without one. Tests drive those paths with stub binaries, so this net
# installs a FAKE open route (never the live URL, never a real probe or registry
# read) and points the refusal log at tmp. `tests/test_headless_env.py` and
# `tests/test_headless_route_spawn_paths.py` override it explicitly to prove the
# fail-closed half.
_FAKE_HEADLESS_URL = "http://127.0.0.1:65530"
_FLEET_ROOT_SEQ = itertools.count()


@pytest.fixture(autouse=True)
def fake_headless_route(monkeypatch, _live_state_base):
    try:
        from ops.loop import headless_env
    except Exception:  # noqa: BLE001 - conftest stays dependency-free
        yield
        return
    monkeypatch.setattr(headless_env, "_read_user_var", lambda name: _FAKE_HEADLESS_URL)
    monkeypatch.setattr(headless_env, "_probe", lambda host, port, timeout: None)
    # Session-shared dir (see `_live_state_base`): content-asserting tests
    # point REFUSAL_LOG at their own tmp_path.
    monkeypatch.setattr(headless_env, "REFUSAL_LOG", _live_state_base / "headless_route.log")
    # FLEET-KIT-v1: routed spawns go through ops/loop/fleet_route.py into the
    # vendored kit, which writes its budget / status / usage files under its
    # root. Point that root at tmp so no test writes the live
    # ops/loop/control/, and give the kit a fake exe so no PATH lookup decides
    # a test. The process seam (subprocess.run) stays each test's own stub.
    try:
        from ops.loop import fleet_route
    except Exception:  # noqa: BLE001 - conftest stays dependency-free
        yield
        return
    # One fresh root per test (created lazily by the kit's own writes), so the
    # kit's 120-runs-per-24h budget can never carry from one test to the next.
    kit_root = _live_state_base / "fleet_kit_root" / str(next(_FLEET_ROOT_SEQ))
    monkeypatch.setattr(fleet_route, "ROOT", kit_root)
    monkeypatch.setattr(fleet_route, "_exe_source", lambda: "claude-fake.exe")
    # MAIN 1327 item 1.1: production launches through the kit's own `_run`
    # (Popen + process-tree kill on timeout). Caller-shape tests stub
    # `subprocess.run`, so the launch is forwarded to whatever fleet_route's
    # OWN `subprocess.run` is at CALL time - a test scopes its fake there with
    # tests/_module_view.py bind_subprocess(monkeypatch, fleet_route, run=...)
    # (RM-801: never on the shared subprocess module). tests/test_fleet_route.py
    # puts the production default (None -> the kit's `_run`) back to pin the
    # tree kill.
    monkeypatch.setattr(fleet_route, "_launch",
                        lambda argv, **kw: fleet_route.subprocess.run(argv, **kw))
    yield


@pytest.fixture(autouse=True)
def redirect_lane_progress_root(monkeypatch, _live_state_base):
    """FLEET-KIT v7 item 13 d: every lane fire writes progress/lane-<i>.json in
    the MAIN checkout. Without this, any test that drives launch_lane or the
    loop controller writes the operator's live ops/loop/control/progress/
    (measured: the first run of this slice left a lane-0.json there). The env
    var reaches a controller the suite starts as a SUBPROCESS (a dry-run cycle
    otherwise wrote the live progress/loop.json - measured)."""
    monkeypatch.setenv("RC_LANE_PROGRESS_ROOT",
                       str(_live_state_base / "lane_progress_root"))
    try:
        from ops.loop import lane_progress
    except Exception:  # noqa: BLE001 - conftest stays dependency-free
        yield
        return
    monkeypatch.setattr(lane_progress, "ROOT_OVERRIDE",
                        _live_state_base / "lane_progress_root")
    yield


# CTL redirect (test_p2w4_hw2_b, OPEN2).
_PROD_WRITE_GLOBALS = (
    ("core.coach_trace", "_TRACE_FILE", "coach_trace.jsonl"),
    ("core.ds_calibration", "_LOG_PATH", "ds_calibration.jsonl"),
    # Y-08: every staged live-writer chain that ENDS in a test appends a
    # receipt; without this the Y-01 suite would write ops/runtime/.
    ("lib.ingest_receipt", "RECEIPT_PATH", "rewind_ingest_receipts.jsonl"),
)


@pytest.fixture(autouse=True)
def redirect_prod_write_paths_to_tmp(monkeypatch, tmp_path_factory):
    # Mint an ISOLATED temp dir (not the test's own tmp_path) so this autouse
    # net never leaves a stray "prodwrite" entry inside a test's tmp_path - the
    # cache-prune tests scan tmp_path.iterdir() and a shared subdir breaks them.
    base = tmp_path_factory.mktemp("prodwrite")
    for mod_name, attr, fname in _PROD_WRITE_GLOBALS:
        try:
            mod = importlib.import_module(mod_name)
        except Exception:  # noqa: BLE001
            continue
        if hasattr(mod, attr):
            monkeypatch.setattr(mod, attr, base / fname)


# RM-406. Module-level PATH constants that resolve a repo subtree at IMPORT
# and are then read at CALL time. That second half is what makes them
# patchable at all: a constant baked into a default ARGUMENT is bound at
# `def` time and no amount of setattr will move it.
#
# Each row below was traced to a real leak in the 2026-09-11 census, with the
# producing line cited so a future reader can re-derive it rather than trust
# this comment:
#   core/coaching_timestamps.py     _RUNTIME_DIR  -> ops/runtime/coaching_ts_<mode>.json
#                                   (aram 9 tests, arena 9, tft 6)
#   core/feature_policy.py          _DATA_DIR     -> data/tft_{coaching,live}_data.json
#                                   via write_disabled_placeholder
#   tft/placement_aggregator.py     _RATINGS_DIR  -> mkdir target of update_heatmap
#   tft/placement_aggregator.py     _HEATMAP_FILE -> data/placement_heatmap.json (9 tests)
#   app/_game_lifecycle.py          SCRIPT_DIR    -> data/tft_live_data.json +
#                                   data/tft_coaching_data.json, reached through
#                                   `data_dir=SCRIPT_DIR / "data"` handed to
#                                   TftWorker, which writes both through
#                                   `tft_data_file` / `live_data_file` in core/tft_worker.py
#
# `app/_game_lifecycle.py` is on the FROZEN list. Nothing here edits it - this
# rebinds a module ATTRIBUTE at runtime, exactly as the existing SHADOW_PATH
# and _SPEND_DIR redirects do, and the file on disk is untouched.
#
# What this CANNOT catch: a writer whose destination arrives as a constructor
# argument with no module-level origin at all (core/tft_worker.py's
# `self._data_dir` is only reachable here because the App hands it
# SCRIPT_DIR), and any test that passes a production path EXPLICITLY - the
# override arguments these modules expose for tests are honoured ahead of the
# global, which is correct, and means an explicit prod path still lands on
# the live tree.
_PROD_PATH_GLOBALS = (
    # (module, attribute, leaf under the shared base, target is a directory)
    ("core.coaching_timestamps", "_RUNTIME_DIR", "coaching_ts", True),
    ("core.feature_policy", "_DATA_DIR", "feature_policy_data", True),
    # RM-812 sibling sweep: the SR disabled placeholder goes to _SR_ARTIFACT
    # (<repo>/coaching_data.json, the live SR coach output), not _DATA_DIR;
    # tests/phase2_smoke/test_sr_aram_worker.py's gate-disabled test wrote it.
    ("core.feature_policy", "_SR_ARTIFACT", "feature_policy_sr/coaching_data.json", False),
    # RM-812 sibling sweep: _get_conn() opens _DB_PATH (data/postgame_stats.db)
    # at call time; tests/test_p2w1_app_b.py's timeline tests created it.
    ("lcu.lcu_postgame_collector", "_DB_PATH", "postgame_stats/postgame_stats.db", False),
    # RM-828 (a): _LOCK_FILE (ops/runtime/coaching_data.lock) is fixed at
    # import and opened at call time (core/coaching_data_lock.py `_CombinedLock`);
    # every test reaching coaching_data_lock() through a production writer
    # (CoachIntegration.reset_state in tests/test_p2w1_app_b.py, the App write
    # in tests/test_rm277_app_write_data_lock.py) contended with the live app.
    ("core.coaching_data_lock", "_LOCK_FILE", "coaching_data_lock/coaching_data.lock", False),
    # s144 true-audit: core.live_metrics.stream() writes here through the
    # process-wide recorder, which reads DB_PATH at flush time. The coach tests
    # enable no switch themselves, but the operator's coach_settings.json does,
    # so in that checkout every suite run added fixture games to the live store.
    ("core.match_metrics", "DB_PATH", "match_metrics/match_metrics.db", False),
    ("tft.placement_aggregator", "_RATINGS_DIR", "placement_ratings", True),
    ("tft.placement_aggregator", "_HEATMAP_FILE", "placement_heatmap.json", False),
    # RM-616: the append-only TFT post-game store (data/tft_matches/), written
    # by tft.tft_placement.persist() from the postgame collector and read by
    # the Post Game Review builder - both reach it through this default.
    ("tft.tft_placement", "_STORE_DIR", "tft_matches", True),
    # s134 N8: the collector re-rates a TFT game when its store record lands,
    # under this root (data/ratings/last_tft.json + data/match_history.db).
    ("lcu.lcu_postgame_collector", "_RATING_ROOT", "postgame_rating_root", True),
    # S135 TFT-09: the :8888 TFT routes resolve the rounds store and the
    # export dir at call time; None means the live data/tft/ defaults
    # (export_match WRITES <exports>/<name>.json, the store is a live read).
    ("dashboard.routes_tft", "EXPORTS_DIR", "tft_exports", True),
    ("dashboard.routes_tft", "ROUNDS_DB_PATH", "tft_rounds/tft_rounds.db", False),
    ("app._game_lifecycle", "SCRIPT_DIR", "app_root", True),
    ("coaches._base_coach", "_APP_DIR", "base_coach_root", True),
    # ENV-APIKEY (s112): a READ, not a write leak. The one shared Anthropic
    # key lookup defaults to <repo>/API-Key-Claude.txt; once that real file
    # exists, any test resolving by default would pick up the live key.
    # Pinned by tests/test_api_key_single_lookup_env_apikey.py.
    ("core.anthropic_key", "_KEY_ROOT", "anthropic_key_root", True),
    # s181 C13b: another READ. tft/tft_coach_engine.py `_LIVE_DATA_FILE`
    # (data/tft_live_data.json, the live vision feed) is read at call time
    # by `_live_data()`, and its "augments" list replaces the state's
    # items_str in `_build_prompt`. A live file on Legion turned
    # tests/test_tft_coach_prompt_rm845.py's positive control red in the
    # main checkout only. Absent under the redirect = a fresh clone's state.
    ("tft.tft_coach_engine", "_LIVE_DATA_FILE", "tft_live_data/tft_live_data.json", False),
)


@pytest.fixture(scope="session")
def _live_state_base(tmp_path_factory):
    """One directory per worker for the redirects below.

    Session-scoped for the reason `_fusion_shadow_base` gives: the consumer
    is autouse, so a function-scoped `mktemp` would mint ~18k directories per
    run for no benefit. The cost of sharing is that state written by one test
    is visible to the next, which is acceptable here because every test that
    asserts on CONTENT passes its own explicit path - these globals only ever
    serve the default, i.e. the production, case.
    """
    return tmp_path_factory.mktemp("livestate")


@pytest.fixture(autouse=True)
def redirect_prod_path_globals_to_tmp(monkeypatch, _live_state_base):
    """Point every import-time production path constant at tmp.

    `coaches._base_coach._APP_DIR` deserves its own note, because redirecting
    it changes more than one line. Besides `data/coach_tick_trace.jsonl`
    (`_trace_coach_tick`, the measured leak) it also feeds `read_api_key(_APP_DIR)`
    (in `__init__`) and `data/force_scan.json` (the `_force_file` read). The api-key read is the only one with
    behavioural weight: under the redirect the file is absent, so the key
    falls back to `ANTHROPIC_API_KEY` and `self._client` stays None. That is
    not a new state - it is EXACTLY what every CI runner already does, since
    no runner carries `API-Key-Claude.txt`. A test that depended on a live
    client could therefore never have been green on push, so nothing here
    depends on it. Redirecting `force_scan.json` is a bonus: reading the
    operator's live scan-force flag is its own hermeticity defect.
    """
    for mod_name, attr, leaf, is_dir in _PROD_PATH_GLOBALS:
        try:
            mod = importlib.import_module(mod_name)
        except Exception:  # noqa: BLE001 - a missing subsystem is not a failure
            continue
        if not hasattr(mod, attr):
            continue
        target = _live_state_base / leaf
        # Producers mkdir their own leaf dirs but not always their parents,
        # and a file target's parent is nobody's job at all.
        (target if is_dir else target.parent).mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(mod, attr, target)


@pytest.fixture(autouse=True)
def redirect_performance_tracker_ratings_to_tmp(monkeypatch, _live_state_base):
    """`performance_tracker` takes its root as an ARGUMENT, so wrap, not patch.

    `_ratings_dir(sd)` (performance_tracker.py) builds
    `Path(sd) / RATINGS_DIR`, and `save_tft_rating` / `save_rating` receive
    `sd` from their caller - the `save_tft_rating(SCRIPT_DIR, ...)` call in `app/_game_lifecycle.py` passes the live
    `SCRIPT_DIR`. There is no module global to move, and rebinding
    `RATINGS_DIR` to an absolute tmp path would break the legitimate seam:
    pathlib lets an absolute right-hand operand win, so every test that
    passes its OWN tmp root and then asserts on
    `<root>/data/ratings/last_sr.json` would start failing.
    Substituting only when the caller hands over the REAL repo root keeps
    that seam exact and closes the leak (data/ratings/last_tft.json, 2736
    bytes over 3 tests, plus 3 orphaned `.tmp` files the atomic writer left
    behind when the rename raced).
    """
    try:
        import performance_tracker as _pt
    except Exception:  # noqa: BLE001
        return
    original = getattr(_pt, "_ratings_dir", None)
    if original is None:
        return

    def _hermetic_ratings_dir(script_dir, _orig=original):
        try:
            is_prod_root = Path(script_dir).resolve() == _REPO_ROOT
        except (OSError, TypeError, ValueError):
            is_prod_root = False
        if not is_prod_root:
            return _orig(script_dir)
        target = _live_state_base / "perf_tracker_ratings"
        target.mkdir(parents=True, exist_ok=True)
        return target

    monkeypatch.setattr(_pt, "_ratings_dir", _hermetic_ratings_dir)

    # RM-888: the same leak through the DB. `_get_db(sd)` opens
    # `<sd>/data/match_history.db`, and `tools/live_write_tracer.py` wraps
    # file I/O only, so a SQLite write into the live history was invisible.
    # Same real-root test, same substitution.
    original_db = getattr(_pt, "_get_db", None)
    if original_db is None:
        return

    def _hermetic_get_db(script_dir, _orig=original_db):
        try:
            is_prod_root = Path(script_dir).resolve() == _REPO_ROOT
        except (OSError, TypeError, ValueError):
            is_prod_root = False
        if not is_prod_root:
            return _orig(script_dir)
        target = _live_state_base / "perf_tracker_root"
        target.mkdir(parents=True, exist_ok=True)
        return _orig(target)

    monkeypatch.setattr(_pt, "_get_db", _hermetic_get_db)


# RM-406. Tools that a test loads by FILE PATH rather than by import name,
# and that write a live log with plain file I/O instead of the logging
# package. Both halves matter, and each defeats a different fix:
#   - plain file I/O walks straight past `_hermetic_file_handler_init`
#     (tools/cost_health_watchdog.py `_log_line` does `_LOG.open("a")`);
#   - `importlib.util.spec_from_file_location` (tests/test_cost_health_watchdog.py
#     and tests/test_cost_health_watchdog_glob_rm165.py `_SPEC`) mints a module
#     object that is NOT registered under its dotted name, so
#     `importlib.import_module("tools.cost_health_watchdog")` returns a
#     DIFFERENT object and patching that one reaches nothing.
# Measured leak: logs/cost_health_watchdog.log, 2035 bytes over 3 tests.
#
# The sweep below looks for the copy in TWO places, and the second one is the
# whole trick. `module_from_spec` does not register anything: a first cut of
# this fixture scanned `sys.modules` for a module whose `__file__` is the
# tool, found nothing, and left the full 2035 bytes still landing on the live
# log - green fixture, zero effect. The loaded copy only ever exists as an
# ATTRIBUTE of the test module that made it, so the attribute scan is the arm
# that actually works; the `sys.modules` arm is kept for a loader that does
# register its copy.
_SPEC_LOADED_TOOL_LOGS = (
    ("tools/cost_health_watchdog.py", "_LOG", "cost_health_watchdog.log"),
)


def _module_file_matches(mod, tool_path) -> bool:
    mod_file = getattr(mod, "__file__", None)
    if not mod_file:
        return False
    try:
        return Path(mod_file).resolve() == tool_path
    except OSError:
        return False


def _iter_loaded_copies(tool_path):
    """Every live module object whose source file is ``tool_path``."""
    seen = set()
    for mod in list(sys.modules.values()):
        if mod is None:
            continue
        if _module_file_matches(mod, tool_path) and id(mod) not in seen:
            seen.add(id(mod))
            yield mod
        try:
            members = list(vars(mod).values())
        except TypeError:  # a module with no __dict__ (namespace shims)
            continue
        for member in members:
            if not isinstance(member, types.ModuleType):
                continue
            if id(member) in seen or not _module_file_matches(member, tool_path):
                continue
            seen.add(id(member))
            yield member


@pytest.fixture(scope="session", autouse=True)
def redirect_spec_loaded_tool_logs_to_tmp():
    """Repoint `_LOG`-style globals on file-path-loaded tool modules.

    SESSION scope is required and is not a performance choice: the modules in
    question are executed at test-module import, i.e. during collection, so
    they exist by the time the first test runs - but scanning `sys.modules`
    on every one of ~18k tests would cost more than the leak does. Running
    once, after collection, is both sufficient and cheap.

    Not restored afterwards, deliberately: the module objects are private to
    the test files that loaded them and the process is ending anyway.
    """
    for rel, attr, fname in _SPEC_LOADED_TOOL_LOGS:
        tool_path = (_REPO_ROOT / rel).resolve()
        for mod in _iter_loaded_copies(tool_path):
            if hasattr(mod, attr):
                setattr(mod, attr, _SUITE_LOG_DIR / fname)


@pytest.fixture(autouse=True)
def redirect_cost_tracker_spend_dir_to_tmp(monkeypatch, tmp_path_factory):
    """S5: no test may book synthetic spend into the operator's real ledger.

    `core/cost_tracker.py` resolves `_SPEND_DIR` to `data/spend/` at
    import time, and `get_tracker()` memoizes ONE process-global
    `CostTracker` bound to it. Every coach reaches that singleton through
    `coaches/_base_coach.py` `_record_coach_call` and every non-coach call
    site through `core.cost_tracker.record_anthropic_response`, so any
    test that drives a real coach with a mocked Anthropic client writes real
    financial telemetry. MEASURED 2026-08-06 by instrumenting `record_call`
    over the whole `tests/` suite: 32 leaked calls per run, all 10-in / 20-out
    under aram_coach / arena_coach, from exactly two files
    (`test_aram_state_debounce.py`, `test_arena_state_debounce.py`). On disk
    that had accumulated to 40 of 84 day-files carrying 13141 synthetic calls
    worth $1.156408, plus a phantom `1970-01-12.json` minted by the debounce
    ceiling test patching `time.time` (which `date.today()` reads through).
    A SECOND, DISTINCT write reached the per-match sidecars rather than a
    day-file, and its producer is UNIDENTIFIED. `MatchDB._note_match_boundary` in `core/match_db.py` fires
    `get_tracker().note_match_boundary()` on every saved match, which is the
    only route to those files, and the production ledger held two all-zero
    `by_gate` records 41 MILLISECONDS apart at 2026-08-04 22:16:28 - not two
    real matches. Ruled out, each by probe rather than by reading: no test in
    `tests/` calls `save_match` at all (the only match in
    `test_last_match_ingest_gameid.py` is a module-docstring mention; the file
    does raw sqlite3 INSERTs, and an instrumented run records zero
    `note_match_boundary` calls); `test_spend_gates_cutoff.py` calls it four
    times but always on a `CostTracker(spend_dir=tmp_path)` (the `_tracker` helper); nothing
    under `agents/`, `scripts/`, `ops/` or `tools/` calls either function; and
    the live RC process is excluded because `MatchDB.save_match` in `core/match_db.py` logs "Match
    saved" at INFO on every save and `logs/2026-08-04.log` has no such line -
    at 22:16:28 it shows a 57-second heartbeat-only gap with "LCU lockfile not
    found" either side, so no game was running. That leaves an out-of-process
    run that does not write `logs/YYYY-MM-DD.log`. Do not guess which; the
    redirect below closes the route regardless of the caller, which is why the
    unknown does not block the fix. `tools/repair_spend_ledger.py` recovered
    the rows already written.

    PREVENTION, not detection: re-pointing the module global and clearing the
    memoized singleton means a future test cannot reintroduce the leak by
    forgetting to isolate - there is nothing to forget. Isolation lives in one
    place rather than in each `setUp`, matching the SHADOW_PATH precedent
    above. `monkeypatch` restores both after each test.

    What it CANNOT catch: a test that constructs `CostTracker(spend_dir=...)`
    with an explicit production path, or one that writes `data/spend/*.json`
    with plain file I/O instead of going through the tracker. The session
    guard in `assert_prod_artifacts_unchanged` is the backstop for those.
    """
    try:
        from core import cost_tracker as _ct
    except Exception:  # noqa: BLE001 - keep conftest collection dependency-free
        yield
        return
    base = tmp_path_factory.mktemp("spend")
    monkeypatch.setattr(_ct, "_SPEND_DIR", base, raising=False)
    monkeypatch.setattr(_ct, "_MATCH_OPEN_PATH",
                        base / "_match_open.json", raising=False)
    monkeypatch.setattr(_ct, "_RECENT_MATCHES_PATH",
                        base / "recent_matches.json", raising=False)
    # The singleton may already hold a production-bound tracker from an
    # earlier import; clearing it forces the next get_tracker() to rebuild
    # against the redirected dir.
    monkeypatch.setattr(_ct, "_singleton", None, raising=False)
    yield


@pytest.fixture(scope="session")
def _fusion_shadow_base(tmp_path_factory):
    """One temp dir per worker for the fusion-shadow redirect below.

    Session-scoped on purpose: the redirect is autouse, so a function-scoped
    `mktemp` would create a directory for every one of the ~18k tests. Measured
    at 1.4s for bare mkdirs locally, but it is pure waste on a slower CI disk
    and the push job runs against a 40-minute ceiling it has already touched.
    Tests that assert on shadow CONTENT set their own `RC_FUSION_SHADOW_PATH`
    to a per-test tmp_path, so sharing this directory is safe for the net.
    """
    return tmp_path_factory.mktemp("fusionshadow")


@pytest.fixture(autouse=True)
def redirect_fusion_shadow_to_tmp(monkeypatch, _fusion_shadow_base):
    """RM-155: keep the suite from writing `data/fusion_shadow.jsonl`.

    `modes.shared_vision._fusion_shadow_path()` resolves its target through the
    `RC_FUSION_SHADOW_PATH` env var at CALL time and falls back to the
    production path, so the module-global redirects above cannot reach it - it
    is a function, not a `SHADOW_PATH` constant. Individual tests set the env
    var, but any test that drives `read_tiered()` without doing so appended a
    real record to the production corpus.

    That made the suite NON-IDEMPOTENT in a fresh tree: the corpus is
    gitignored, so run 1 skipped `test_real_fusion_shadow_corpus_invariants`
    and passed while writing one record; run 2 then found a 1-record corpus,
    no longer skipped, and failed `assert narrowed > 0`. Setting the env var
    for EVERY test closes it at the root rather than per-test.
    """
    monkeypatch.setenv(
        "RC_FUSION_SHADOW_PATH",
        str(_fusion_shadow_base / "fusion_shadow.jsonl"),
    )


# RF5 suite-wide regression assert: no test may mutate a production
# coaching / loop / in-game artifact across the whole session. These paths are
# written ONLY by a live coach, the headless loop, or an in-game detector, so
# they stay byte-stable during an offline test run; any size change means a
# test wrote a prod path instead of tmp (the exact OPEN2 / RF5 regression).
# Scoped to artifacts the idle-client daemon never touches - health.json,
# logs/, lessons_*, and bridge_monitor are excluded because the live supervisor
# + cross-Claude bridge legitimately tick those during a run.
# NOTE 2026-07-28: `ops/loop/control/controller.log` was REMOVED from this
# tuple. It is not written by tests - it is written by the LIVE loop
# controller, a long-running production process that is up whenever the loop
# is running, which on Legion is most of the time. The guard cannot tell "a
# test wrote a prod path" from "a daemon appended to its own log", so it fired
# on a clean run (520607 -> 521318 bytes during a 191s suite) and reported a
# hermeticity regression that no test caused. A guard that fires on correct
# behaviour is one people learn to ignore, which costs more than the coverage
# it provided over a file no test should be touching anyway.
_PROD_ARTIFACT_GUARD = (
    "data/det_coach_shadow.jsonl",
    "data/hz_choice_shadow.jsonl",
    "data/hz_build_shadow.jsonl",
    "data/ds_coach_hints_shadow.jsonl",
    "data/live_benchmark_band_shadow.jsonl",
    "data/coach_trace.jsonl",
    "data/ds_calibration.jsonl",
    "data/decisions_log.jsonl",
    "data/decisions_pending.json",
    "data/decisions_heartbeat.json",
    "data/vision_state.json",
    # RM-173 (2026-08-06). The Phase 3 supervisor's singleton claim. A test
    # that constructs a Supervisor and calls stop() without relocating
    # STATE_DIR deletes the LIVE daemon's lock pair, and the damage is
    # invisible: the lockfile is rewritten within 5s by the next heartbeat,
    # the sentinel is not, and every health signal keeps reading green while
    # the singleton is disarmed. Measured 2026-08-06 - absent 02:54 to 20:44,
    # then again the same evening. Two known callers were relocated; this
    # entry is the MECHANISM that catches the third. It is quiet in normal
    # operation because the file is written exactly once per daemon start and
    # never touched again, and a supervisor restart mid-suite only changes its
    # size if the pid's digit count changes.
    "agents/state/lockfile.sentinel",
)

# S5 backstop for the cost ledger. `data/spend/` is a DIRECTORY of day-files,
# so a single size check cannot cover it: the set membership matters as much as
# the bytes (the leak minted a whole phantom `1970-01-12.json`). Three files are
# deliberately EXCLUDED because a live coach legitimately writes them mid-run on
# Legion, where RC-Supervisor is up most of the time - the same false-positive
# that got `ops/loop/control/controller.log` removed from the tuple above:
#   <today>.json           - today's ledger, written on every live API call
#   _match_open.json       - re-snapshotted by note_match_boundary on match save
#   recent_matches.json    - ditto
# Everything older than today is immutable in production, so any change there is
# a test writing a prod path. Prevention for today's file is the autouse
# `redirect_cost_tracker_spend_dir_to_tmp` fixture; this guard catches what a
# redirect cannot (raw file I/O, or an explicit production `spend_dir=`).
_SPEND_DIR_GUARD = _REPO_ROOT / "data" / "spend"
_SPEND_ALWAYS_EXEMPT = frozenset({"_match_open.json", "recent_matches.json"})


def _today_iso() -> str:
    """The date source for the spend exemption (a seam the tests patch)."""
    from datetime import date as _date
    return _date.today().isoformat()


def _spend_ledger_snapshot(exempt: frozenset) -> dict:
    """{filename -> size} for every non-exempt day-file in data/spend/."""
    if not _SPEND_DIR_GUARD.is_dir():
        return {}
    return {p.name: p.stat().st_size
            for p in _SPEND_DIR_GUARD.iterdir()
            if p.is_file() and p.name not in exempt}


# s181 C15: "today" used to be decided separately at snapshot and at check,
# so a suite running past midnight compared yesterday's file (exempt at
# snapshot, written by the live coach before midnight) with no baseline:
# `None->753` on every worker's teardown, no test at fault. The exemption is
# now the day at snapshot time PLUS the day at check time, applied to BOTH
# sides, so a name exempt at either end is never compared. Every other day
# stays strictly guarded.
def _spend_guard_begin() -> tuple:
    exempt = _SPEND_ALWAYS_EXEMPT | {_today_iso() + ".json"}
    return exempt, _spend_ledger_snapshot(exempt)


def _spend_guard_end(state: tuple) -> list:
    exempt_start, before = state
    exempt = exempt_start | {_today_iso() + ".json"}
    after = _spend_ledger_snapshot(exempt)
    changed = []
    for name in sorted((set(before) | set(after)) - exempt):
        b = before.get(name)
        a = after.get(name)
        if b != a:
            changed.append("data/spend/" + name + " " + str(b) + "->" + str(a))
    return changed


def _prod_artifact_sizes() -> dict:
    out = {}
    for rel in _PROD_ARTIFACT_GUARD:
        p = _REPO_ROOT / rel
        out[rel] = p.stat().st_size if p.exists() else None
    return out


# RM-148. The size snapshot cannot tell a TEST writing a prod path from the
# LIVE RC doing its job: RC rewrites `data/vision_state.json` every 1-2 s and
# appends the shadow logs on its own cadence, so on Legion the guard reddened
# the /done gate with no test at fault (2051->2039 with RC pid 2228 live), and
# the false positive scaled with suite runtime. Do NOT drop entries to silence
# it - the guard exists because a test once really wrote a prod path (RF5).
#
# Fix: distinguish the WRITER. A process-wide audit hook records every
# open-for-write / rename / replace / unlink of a guarded path made BY THIS
# PROCESS (each xdist worker runs its own session fixture, so each worker
# watches itself). At teardown a changed artifact FAILS if this process wrote
# it; it is EXCUSED only if it is one the live RC owns AND a live RC was seen
# at session start or end AND no in-process write was recorded. With no live
# RC (CI, a box with RC down) every change still fails, exactly as before.
# Residual gap, stated: a test that spawns a SUBPROCESS to write a guarded RC
# artifact while RC is live is not attributable and is excused.
_LIVE_RC_OWNED = frozenset(
    rel for rel in _PROD_ARTIFACT_GUARD if rel.startswith("data/")
)
_WRITE_FLAGS = (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT
                | os.O_TRUNC)


def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(os.fsdecode(p)))


class _ProdWriteRecorder:
    """Collects in-process writes to watched paths from audit events."""

    _EVENTS = frozenset({"open", "os.rename", "os.replace", "os.remove",
                         "os.truncate", "shutil.copyfile", "shutil.move"})

    def __init__(self, watched=()):
        self.watched = {_norm(_REPO_ROOT / r): r for r in watched}
        self.written: set = set()
        self.active = False

    def _hit(self, p) -> None:
        if isinstance(p, (str, bytes, os.PathLike)):
            rel = self.watched.get(_norm(p))
            if rel is not None:
                self.written.add(rel)

    def on_event(self, event, args) -> None:
        if not self.active or event not in self._EVENTS:
            return
        try:
            if event == "open":
                path, mode, flags = (tuple(args) + (None, None, None))[:3]
                if isinstance(mode, str):
                    if not any(c in mode for c in "wax+"):
                        return
                elif not (isinstance(flags, int) and flags & _WRITE_FLAGS):
                    return
                self._hit(path)
            elif event in ("os.truncate", "os.remove"):
                self._hit(args[0])
            else:  # rename / replace / copyfile / move: destination matters
                if len(args) > 1:
                    self._hit(args[1])
        except Exception:  # noqa: BLE001 - an audit hook must never raise
            pass


_PROD_WRITES = _ProdWriteRecorder(_PROD_ARTIFACT_GUARD)
sys.addaudithook(_PROD_WRITES.on_event)


def _live_rc_pid():
    """PID of a live RC per ops/runtime/health.json, else None.

    Liveness is probed with psutil, never `os.kill(pid, 0)`, which on Windows
    TERMINATES the target. The pytest process itself is never "the live RC".
    """
    try:
        import json as _json
        h = _json.loads((_REPO_ROOT / "ops" / "runtime" / "health.json")
                        .read_text(encoding="utf-8"))
        pid = int(h.get("pid") or 0)
    except Exception:  # noqa: BLE001
        return None
    if pid <= 0 or pid == os.getpid():
        return None
    try:
        import psutil
        return pid if psutil.pid_exists(pid) else None
    except Exception:  # noqa: BLE001
        return None


def _classify_prod_changes(before, after, written, live_rc) -> list:
    """Changed guarded artifacts that a TEST must be blamed for (RM-148)."""
    out = []
    for rel in _PROD_ARTIFACT_GUARD:
        if before.get(rel) == after.get(rel):
            continue
        if rel in written or not (live_rc and rel in _LIVE_RC_OWNED):
            out.append(rel + " " + str(before.get(rel)) + "->"
                       + str(after.get(rel)))
    return out


@pytest.fixture(scope="session", autouse=True)
def _no_live_tft_ocr():
    """No test may start the live TFT OCR capture thread.

    SESSION-scoped deliberately. The first version of this fixture was
    function-scoped, and a TftOcr thread still leaked - caught by
    ``tests/test_no_live_ocr_thread_in_suite.py`` on the very next run. A
    function-scoped patch is not in force while MODULE- or SESSION-scoped
    fixtures build their objects, so any reader constructed in a broader-scoped
    fixture slipped straight past it. Session scope closes that window.

    the `TftOcr` thread start in `tft/tft_state_reader.py` starts a daemon thread in
    ``TftStateReader.__init__`` whenever ``TftOcrReader().available`` is true,
    and that thread does REAL screen capture plus REAL HTTP to ``:8889`` every
    2 seconds, forever - nothing joins it, so it outlives the test that made
    it. ``available`` is true on any host with pytesseract, i.e. Legion, and
    false on the CI runner, which is why this never showed up on push.

    MEASURED 2026-07-28: a full dual suite under ``-n 8 --dist loadfile`` hung
    for 2h29m rather than the noted 145s - worker ``gw6`` went down and the
    controller then wedged in ``pytest_sessionfinish`` with ``OSError: cannot
    send (already closed?)``. ``--timeout=600`` never fired because the hang is
    outside any test. That the thread caused the crash is SUSPECTED, not
    proven; that the suite spawns unjoined real-capture threads is proven, and
    is a hermeticity defect regardless.

    Gating on the class property rather than on each construction site is
    deliberate: patching the three known callers in
    ``tests/phase2_smoke/test_snapshot_translation.py`` would leave the next
    one to reintroduce it silently. Pinned by
    ``tests/test_no_live_ocr_thread_in_suite.py``, which also asserts this
    fixture is in force so the pin cannot pass vacuously.

    A test that genuinely needs the real reader must undo this itself AND stop
    what it starts.
    """
    try:
        from tft.tft_ocr_reader import TftOcrReader
    except Exception:  # noqa: BLE001 - no TFT stack present is not a failure
        yield
        return
    # mock.patch rather than monkeypatch: monkeypatch is function-scoped and
    # pytest refuses to use it from a session-scoped fixture.
    patcher = mock.patch.object(
        TftOcrReader, "available", property(lambda self: False))
    patcher.start()
    try:
        yield
    finally:
        patcher.stop()


@pytest.fixture(scope="session", autouse=True)
def _no_live_standalone_tft():
    """No test may see the operator's REAL standalone TFT client (S134 P0).

    ``tft.tft_standalone`` scans the live process table for
    ``TFTClient-Win64-Shipping.exe``, and ``game_reader.poller.read_game`` /
    ``TftStateReader._fetch`` fall back to it whenever :2999 is down - which is
    every test. Unpatched, a suite run while the operator plays TFT would turn
    "relay 404 -> no game" tests into live TFT reads. All three live inputs
    are closed: the process walk (``_process_snapshot``, the module's only
    one), the real HTTP GET to the :8889 LCU relay (``relay_lcu_snapshot``)
    and the operator's real per-round file (``eog_stats_path`` -> a path that
    never exists). Session-scoped for the same reason as ``_no_live_tft_ocr``
    above; tests that need a live input inject ``running=`` / ``names=`` /
    ``lcu=`` or monkeypatch the seam themselves.
    """
    try:
        from tft import tft_standalone
    except Exception:  # noqa: BLE001 - no TFT stack present is not a failure
        yield
        return
    _absent = Path(__file__).resolve().parent / "_no_such_tft_eog_stats.json"
    patchers = [
        mock.patch.object(tft_standalone, "_process_snapshot", dict),
        mock.patch.object(tft_standalone, "relay_lcu_snapshot", lambda: None),
        mock.patch.object(tft_standalone, "eog_stats_path", lambda: _absent),
    ]
    for p in patchers:
        p.start()
    tft_standalone._reset_caches_for_tests()
    # The patches are deliberately NOT stopped at session end. Some tests
    # leave TftWorker daemon threads running (measured by the S134 verifier:
    # tests/snapshot_regressions/test_app_authority.py), and those threads
    # poll TftStateReader -> the standalone fallback AFTER the session ends;
    # with the patches stopped they made real GETs to :8889/latest-lcu. The
    # pytest process exits right after, so leaving the stubs in force costs
    # nothing and means no leaked thread can ever reach a live input.
    yield


@pytest.fixture(scope="session", autouse=True)
def assert_prod_artifacts_unchanged():
    before = _prod_artifact_sizes()
    spend_state = _spend_guard_begin()
    live_at_start = _live_rc_pid()
    _PROD_WRITES.written.clear()
    _PROD_WRITES.active = True
    try:
        yield
    finally:
        _PROD_WRITES.active = False
    after = _prod_artifact_sizes()
    live_rc = live_at_start or _live_rc_pid()
    changed = _classify_prod_changes(before, after, _PROD_WRITES.written,
                                     live_rc)
    changed.extend(_spend_guard_end(spend_state))
    assert not changed, (
        "suite mutated a production artifact - a test wrote a prod path "
        "instead of tmp (RF5 hermeticity regression): " + "; ".join(changed)
    )
