"""S144-P-1226 - every field a health.json reader reads is a key the producer writes.

S144-P-1123 (``tests/test_health_mode_flag_contract_s144p1123.py``) pins the live-game FLAGS the readers branch on;
this pins every other field they read. The producer is the same: ``ops/rc_dev_runtime.py``
``DevRuntime._build_health_payload`` merged with ``app/_health_monitor.py`` ``HealthMonitor.get_health_state``,
both frozen, so a key renamed there reads as None in every reader below and nothing fails: the alive gauge
reads 0, the age gauges clear, the diagnostics row says "pid ?" and the cost-health watchdog reads a live app
as dead.

Each entry of ``_READERS`` names a function and the local name bound to the parsed health.json in it; the guard
reads every ``<name>.get("<key>")`` and ``<name>["<key>"]`` in that function. The only gap allowed is a flag in
S144-P-1123's baseline, so a fix there releases both guards at once. Measured 2026-12-16 on lane/repo: every
read key is written. ``tools/cost_health_watchdog.py`` ``detect_flap`` is not a reader: it reads the dict
``probe_health`` builds, whose own reads are pinned here.

S144-P-1227 widened it to the supervisor's two health.json readers, ``ops/rc_self_monitor.py``
``SelfMonitor._check_health`` (the remediation ladder: a renamed subsystem flag silently skips its check, a
renamed ``alive`` reads every tick as unhealthy) and ``ops/rc_transactional_deploy.py`` ``wait_for_heartbeat``
(a renamed ``alive`` times every deploy out into a rollback), and to the ``"k" in <name>`` membership test that
``_check_health`` gates each subsystem check on. Measured 2026-12-16 on lane/repo: every key both read is
written. ``do_deploy`` reads ``run_id`` off an unbound ``json.loads(...)`` chain, the same key
``wait_for_heartbeat`` reads, so it is not a separate entry.
"""

from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT
from tests.test_health_mode_flag_contract_s144p1123 import _BASELINE as _FLAG_BASELINE
from tests.test_health_mode_flag_contract_s144p1123 import _producer_keys

# (repo-relative path, function name, the local name bound to the parsed health.json in that function)
_READERS: tuple[tuple[str, str, str], ...] = (
    ("dashboard/_state_builder.py", "resolve_mode_key", "health"),
    ("dashboard/_state_builder.py", "build_state", "health"),
    ("dashboard/routes_metrics.py", "_refresh_health_gauges", "h"),
    ("dashboard/builders.py", "_build_diagnostics", "h"),
    ("agents/agent2_backend/file_ingest.py", "_compute_effective_mode", "health"),
    ("core/metrics_cache.py", "_read_health", "data"),
    ("core/vision_profiles.py", "_game_active", "d"),
    ("ops/rc_state_validator.py", "run_once", "health"),
    ("tools/rc_facts.py", "rc_health_alive", "health"),
    ("tools/rc_facts.py", "main", "health"),
    ("tools/cost_health_watchdog.py", "probe_health", "h"),
    ("scripts/repair_tft_match_rows.py", "live_game_reason", "h"),
    ("ops/rc_self_monitor.py", "_check_health", "payload"),
    ("ops/rc_transactional_deploy.py", "wait_for_heartbeat", "payload"),
)


def _keys_read(func: ast.AST, name: str) -> set[str]:
    """String keys read off ``name`` in ``func``: ``name.get("k", ...)``, ``name["k"]`` and ``"k" in name``."""
    keys: set[str] = set()
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == name
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            keys.add(node.args[0].value)
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Load)
            and isinstance(node.value, ast.Name)
            and node.value.id == name
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            keys.add(node.slice.value)
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.In, ast.NotIn))
            and isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, str)
            and isinstance(node.comparators[0], ast.Name)
            and node.comparators[0].id == name
        ):
            keys.add(node.left.value)
    return keys


def _reader_keys(source: str, func_name: str, name: str) -> set[str]:
    funcs = [
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func_name
    ]
    assert len(funcs) == 1, f"{func_name} is defined {len(funcs)} times, expected once"
    return _keys_read(funcs[0], name)


def _all_reads() -> dict[str, set[str]]:
    return {
        f"{rel}::{func}": _reader_keys((REPO_ROOT / rel).read_text(encoding="utf-8"), func, name)
        for rel, func, name in _READERS
    }


def test_every_read_key_is_written_bar_the_flag_baseline() -> None:
    written = _producer_keys()
    unwritten = {site: sorted(keys - written - set(_FLAG_BASELINE)) for site, keys in _all_reads().items()}
    unwritten = {site: keys for site, keys in unwritten.items() if keys}
    assert not unwritten, f"health.json readers read keys its producer never writes: {unwritten}"


def test_every_reader_reads_something() -> None:
    """An empty read set would pass the contract check, so each named binding must really be read."""
    empty = sorted(site for site, keys in _all_reads().items() if not keys)
    assert not empty, f"these readers read no health.json key (function or local name moved): {empty}"


def test_the_reads_are_anchored() -> None:
    reads = _all_reads()
    assert {"alive", "ui_pulse_age_s", "game_poll_worker_age_s"} <= reads[
        "dashboard/routes_metrics.py::_refresh_health_gauges"
    ]
    assert {"pid", "alive", "updated_at"} <= reads["tools/rc_facts.py::rc_health_alive"]
    assert {"pid", "alive", "last_reload_ok", "mode", "updated_at"} <= reads[
        "tools/cost_health_watchdog.py::probe_health"
    ]
    assert {"pid", "alive", "booting", "run_id", "session_id", "ui_loop_alive", "game_poll_worker_alive"} <= reads[
        "ops/rc_self_monitor.py::_check_health"
    ]
    assert {"alive", "run_id"} <= reads["ops/rc_transactional_deploy.py::wait_for_heartbeat"]
    assert {"ui_pulse_age_s", "game_poll_worker_age_s", "updated_at"} <= _producer_keys()


def test_a_read_of_an_unwritten_key_is_caught() -> None:
    """Positive control: all three read shapes are seen, and only on the named binding."""
    src = (
        "def reader(path):\n"
        "    h = load(path)\n"
        "    other = {}\n"
        "    gated = 'renamed_loop_flag' in h, 'pid' not in h, 'not_health' in other, key in h\n"
        "    return h.get('alive'), h['renamed_pulse_age'], other.get('not_health'), h.get(key), gated\n"
    )
    keys = _reader_keys(src, "reader", "h")
    assert keys == {"alive", "renamed_pulse_age", "renamed_loop_flag", "pid"}
    assert keys - _producer_keys() == {"renamed_pulse_age", "renamed_loop_flag"}
