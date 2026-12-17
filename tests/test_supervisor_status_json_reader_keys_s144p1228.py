"""S144-P-1228 - every field a supervisor status.json reader reads is a key the supervisor writes.

``ops/runtime/status.json`` is the control channel from the supervisor to its own self-monitor
and to the metrics cache. Its only producer is ``ops/rc_supervisor.py`` (frozen): the dict
``RCSupervisor.write_status`` builds, plus the fatal-crash payload its run loop writes to the same
file. A key renamed there reads as None in every reader below and nothing fails: the self-monitor
loses the supervisor's process identity, its startup grace and its process-running gate, so it
judges a booting app as unhealthy and walks the remediation ladder; the bootstrap guard rejects
every status file as stale; the metrics summary reports the supervisor state and process as
unknown.

Each entry of ``_READERS`` names a function and the local name bound to the parsed status.json in
it; the read shapes are those of S144-P-1226 (``tests/test_health_json_reader_keys_s144p1226.py``),
whose AST reader this reuses. The producer side is read by AST too, without importing the frozen
module: every ``atomic_write_json(self.status_file, ...)`` call, either a dict literal or a local
name bound to one in the same function. ``write_status`` also merges an optional ``extra`` dict;
no caller passes one, and a test pins that, so the literal is the whole key set.

Measured 2026-12-16 on lane/repo: every read key is written; no baseline.
``tools/run_phase2_perf.py`` writes a fake status.json for a benchmark and is not a reader.
"""

from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT
from tests.test_health_json_reader_keys_s144p1226 import _reader_keys

_PRODUCER = "ops/rc_supervisor.py"

# (repo-relative path, function name, the local name bound to the parsed status.json in that function)
_READERS: tuple[tuple[str, str, str], ...] = (
    ("ops/rc_self_monitor.py", "_check_health", "sup_status"),
    ("ops/rc_self_monitor.py", "_check_health", "_bs_status_raw"),
    ("core/metrics_cache.py", "_read_status", "data"),
)


def _is_status_file(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "status_file"
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _dict_keys(node: ast.Dict) -> set[str]:
    keys = set()
    for key in node.keys:
        assert isinstance(key, ast.Constant) and isinstance(key.value, str), (
            f"status.json payload at line {node.lineno} has a non-literal key or a ** spread"
        )
        keys.add(key.value)
    return keys


def _payloads(source: str) -> list[ast.Dict]:
    """The dict literal each ``atomic_write_json(self.status_file, <payload>)`` call writes."""
    found: list[ast.Dict] = []
    for func in ast.walk(ast.parse(source)):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        bound = {}
        for node in ast.walk(func):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
                bound.update({t.id: node.value for t in node.targets if isinstance(t, ast.Name)})
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and isinstance(node.value, ast.Dict)
            ):
                bound[node.target.id] = node.value
        for node in ast.walk(func):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "atomic_write_json"
                and len(node.args) == 2
                and _is_status_file(node.args[0])
            ):
                continue
            payload = node.args[1]
            if isinstance(payload, ast.Name):
                assert payload.id in bound, f"status.json payload {payload.id!r} is not bound to a dict literal"
                payload = bound[payload.id]
            assert isinstance(payload, ast.Dict), f"status.json payload at line {node.lineno} is not a dict literal"
            found.append(payload)
    return found


def _producer_keys(source: str | None = None) -> set[str]:
    src = (REPO_ROOT / _PRODUCER).read_text(encoding="utf-8") if source is None else source
    keys: set[str] = set()
    for payload in _payloads(src):
        keys |= _dict_keys(payload)
    return keys


def _all_reads() -> dict[str, set[str]]:
    return {
        f"{rel}::{func}::{name}": _reader_keys((REPO_ROOT / rel).read_text(encoding="utf-8"), func, name)
        for rel, func, name in _READERS
    }


def test_every_read_key_is_written() -> None:
    written = _producer_keys()
    unwritten = {site: sorted(keys - written) for site, keys in _all_reads().items() if keys - written}
    assert not unwritten, f"status.json readers read keys the supervisor never writes: {unwritten}"


def test_every_reader_reads_something() -> None:
    """An empty read set would pass the contract check, so each named binding must really be read."""
    empty = sorted(site for site, keys in _all_reads().items() if not keys)
    assert not empty, f"these readers read no status.json key (function or local name moved): {empty}"


def test_the_reads_and_the_writes_are_anchored() -> None:
    reads = _all_reads()
    assert {
        "expected_pid",
        "owned_run_id",
        "owned_session_id",
        "process_running",
        "awaiting_first_heartbeat",
        "supervisor_state",
    } <= reads["ops/rc_self_monitor.py::_check_health::sup_status"]
    assert reads["ops/rc_self_monitor.py::_check_health::_bs_status_raw"] == {"supervisor_run_id"}
    assert {"supervisor_state", "process_running", "awaiting_first_heartbeat"} <= reads[
        "core/metrics_cache.py::_read_status::data"
    ]
    src = (REPO_ROOT / _PRODUCER).read_text(encoding="utf-8")
    assert len(_payloads(src)) == 2, "expected write_status's payload and the fatal-crash payload"
    assert {"supervisor_run_id", "expected_pid", "awaiting_first_heartbeat", "fatal"} <= _producer_keys(src)


def test_no_caller_passes_write_status_an_extra_dict() -> None:
    """``write_status(extra=...)`` merges keys the literal does not name; the guard holds only while no one passes one."""
    tree = ast.parse((REPO_ROOT / _PRODUCER).read_text(encoding="utf-8"))
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "write_status"
    ]
    assert calls, "write_status is no longer called in the producer"
    with_extra = [n.lineno for n in calls if n.args or n.keywords]
    assert not with_extra, f"write_status called with an extra dict at lines {with_extra}; read its keys too"


def test_a_renamed_or_unbound_payload_is_caught() -> None:
    """Positive control: both payload shapes are read, other files are ignored, and a renamed key shows."""
    src = (
        "def write_status(self):\n"
        "    data: dict = {'supervisor_state': 1, 'expected_pidx': 2}\n"
        "    atomic_write_json(self.status_file, data)\n"
        "    atomic_write_json(self.other_file, {'not_status': 3})\n"
        "def run(self):\n"
        "    atomic_write_json(self.status_file, {'fatal': True})\n"
    )
    keys = _producer_keys(src)
    assert keys == {"supervisor_state", "expected_pidx", "fatal"}
    read = _all_reads()["ops/rc_self_monitor.py::_check_health::sup_status"]
    assert "expected_pid" in read - keys
