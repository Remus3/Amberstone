"""S144-P-1229 - every field a monitor_state.json reader reads is a key the self-monitor writes.

``ops/runtime/monitor_state.json`` is the self-monitor's persisted state. Its only producer is
``ops/rc_self_monitor.py``: ``SelfMonitor._write_state`` writes ``self._build_state_dict(...)``
to ``self._state_path``, and that dict nests ``self.circuit_breaker.to_dict()`` (the self-monitor's
own ``CircuitBreaker``, not the supervisor's class of the same name) under ``circuit_breaker``. A
key renamed there reads as None, or as the ``.get`` default, in every reader below and nothing
fails: the metrics summary reports the fail count, the ladder index and the breaker as unknown,
and a restarted self-monitor restores ladder index 0, zero fails and an untripped breaker, so it
walks the remediation ladder from the bottom again after every restart.

Each entry of ``_READERS`` names a function and the local name bound to the parsed file (or to
its ``circuit_breaker`` sub-dict) in it; the read shapes are those of S144-P-1226
(``tests/test_health_json_reader_keys_s144p1226.py``), whose AST reader this reuses. The producer
side is read by AST without importing the module: the dict literal each producer method returns.
A test pins that the file's only write passes ``self._build_state_dict(...)`` and that the
``circuit_breaker`` value is ``self.circuit_breaker.to_dict()``, so the literals are the whole
key sets.

Measured 2026-12-16 on lane/repo: every read key is written; no baseline.
``ops/rc_dev_runtime.py`` (frozen) passes the parsed file through whole as a monitor-control
``status`` reply and reads no key of it; ``tools/run_phase2_perf.py`` writes a fake copy for a
benchmark. Neither is a reader here.
"""

from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT
from tests.test_health_json_reader_keys_s144p1226 import _reader_keys

_PRODUCER = "ops/rc_self_monitor.py"

# (repo-relative path, function name, the local name bound in that function, which payload it reads)
_READERS: tuple[tuple[str, str, str, str], ...] = (
    ("core/metrics_cache.py", "_read_monitor_state", "data", "state"),
    ("core/metrics_cache.py", "_read_monitor_state", "cb", "circuit_breaker"),
    ("ops/rc_self_monitor.py", "_restore_state", "prev", "state"),
    ("ops/rc_self_monitor.py", "_restore_state", "cb", "circuit_breaker"),
)

# payload -> (class name, method name) whose single returned dict literal is that payload
_PRODUCERS: dict[str, tuple[str, str]] = {
    "state": ("SelfMonitor", "_build_state_dict"),
    "circuit_breaker": ("CircuitBreaker", "to_dict"),
}

# Path methods that write, rename or remove the file they are called on.
_PATH_WRITE_METHODS = frozenset({"write_text", "write_bytes", "open", "replace", "rename", "unlink", "touch"})


def _method(tree: ast.Module, cls_name: str, meth_name: str) -> ast.FunctionDef:
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name]
    assert len(classes) == 1, f"class {cls_name} is defined {len(classes)} times at top level, expected once"
    meths = [n for n in classes[0].body if isinstance(n, ast.FunctionDef) and n.name == meth_name]
    assert len(meths) == 1, f"{cls_name}.{meth_name} is defined {len(meths)} times, expected once"
    return meths[0]


def _returned_dict(func: ast.FunctionDef) -> ast.Dict:
    returns = [n for n in ast.walk(func) if isinstance(n, ast.Return)]
    assert len(returns) == 1, f"{func.name} has {len(returns)} return statements, expected one"
    value = returns[0].value
    assert isinstance(value, ast.Dict), f"{func.name} at line {func.lineno} no longer returns a dict literal"
    return value


def _dict_keys(node: ast.Dict) -> set[str]:
    keys = set()
    for key in node.keys:
        is_literal = isinstance(key, ast.Constant) and isinstance(key.value, str)
        assert is_literal, f"monitor_state payload at line {node.lineno} has a non-literal key or a ** spread"
        keys.add(key.value)
    return keys


def _producer_keys(source: str | None = None) -> dict[str, set[str]]:
    src = (REPO_ROOT / _PRODUCER).read_text(encoding="utf-8") if source is None else source
    tree = ast.parse(src)
    return {
        payload: _dict_keys(_returned_dict(_method(tree, cls_name, meth_name)))
        for payload, (cls_name, meth_name) in _PRODUCERS.items()
    }


def _all_reads() -> dict[str, tuple[str, set[str]]]:
    return {
        f"{rel}::{func}::{name}": (payload, _reader_keys((REPO_ROOT / rel).read_text(encoding="utf-8"), func, name))
        for rel, func, name, payload in _READERS
    }


def _unwritten(written: dict[str, set[str]]) -> dict[str, list[str]]:
    return {
        site: sorted(keys - written[payload])
        for site, (payload, keys) in _all_reads().items()
        if keys - written[payload]
    }


def test_every_read_key_is_written() -> None:
    unwritten = _unwritten(_producer_keys())
    assert not unwritten, f"monitor_state.json readers read keys the self-monitor never writes: {unwritten}"


def test_every_reader_reads_something() -> None:
    """An empty read set would pass the contract check, so each named binding must really be read."""
    empty = sorted(site for site, (_, keys) in _all_reads().items() if not keys)
    assert not empty, f"these readers read no monitor_state.json key (function or local name moved): {empty}"


def test_the_reads_and_the_writes_are_anchored() -> None:
    reads = {site: keys for site, (_, keys) in _all_reads().items()}
    assert reads["core/metrics_cache.py::_read_monitor_state::data"] == {
        "consecutive_fails",
        "ladder_index",
        "circuit_breaker",
    }
    assert reads["core/metrics_cache.py::_read_monitor_state::cb"] == {"tripped"}
    assert {
        "ladder_index",
        "consecutive_fails",
        "hot_reload_count",
        "last_action",
        "last_result",
        "last_success_ts",
        "last_failure_ts",
        "circuit_breaker",
    } <= reads["ops/rc_self_monitor.py::_restore_state::prev"]
    assert reads["ops/rc_self_monitor.py::_restore_state::cb"] == {"tripped"}
    written = _producer_keys()
    assert {"ladder_index", "consecutive_fails", "circuit_breaker", "updated_at"} <= written["state"]
    assert {"tripped", "restart_count"} <= written["circuit_breaker"]


def _is_state_path(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "_state_path"
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _is_self_call(node: ast.AST, attr: str, owner: str | None = None) -> bool:
    """``self.<attr>(...)``, or ``self.<owner>.<attr>(...)`` when ``owner`` is given."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == attr):
        return False
    base = node.func.value
    if owner is not None:
        if not (isinstance(base, ast.Attribute) and base.attr == owner):
            return False
        base = base.value
    return isinstance(base, ast.Name) and base.id == "self"


def _state_path_writes(tree: ast.AST) -> list[ast.Call]:
    """Every call handed ``self._state_path`` first, but ``_read_json``, plus every write-ish method called on it."""
    writes = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func_name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        handed = bool(node.args) and _is_state_path(node.args[0]) and func_name != "_read_json"
        called_on = (
            isinstance(node.func, ast.Attribute)
            and _is_state_path(node.func.value)
            and node.func.attr in _PATH_WRITE_METHODS
        )
        if handed or called_on:
            writes.append(node)
    return writes


def test_the_file_is_written_only_from_the_state_dict() -> None:
    """The literals are the whole key set only while the one write passes the state dict and it nests the breaker."""
    tree = ast.parse((REPO_ROOT / _PRODUCER).read_text(encoding="utf-8"))
    writes = _state_path_writes(tree)
    assert len(writes) == 1, f"expected one write to self._state_path, found {[n.lineno for n in writes]}"
    payload = writes[0].args[1] if len(writes[0].args) > 1 else None
    assert _is_self_call(payload, "_build_state_dict"), (
        f"the write at line {writes[0].lineno} no longer passes self._build_state_dict(...)"
    )
    state = _returned_dict(_method(tree, "SelfMonitor", "_build_state_dict"))
    by_key = {k.value: v for k, v in zip(state.keys, state.values, strict=True) if isinstance(k, ast.Constant)}
    assert _is_self_call(by_key.get("circuit_breaker"), "to_dict", owner="circuit_breaker"), (
        "circuit_breaker is no longer self.circuit_breaker.to_dict()"
    )


def test_the_write_scan_is_live() -> None:
    """Positive control: a second write, a Path write and a different payload are each seen; the read is not."""
    src = (
        "def a(self):\n"
        "    _atomic_write(self._state_path, self._build_state_dict(p))\n"
        "    self._writer(self._state_path, {})\n"
        "    self._state_path.write_text('x')\n"
        "    _read_json(self._state_path)\n"
        "    sweep(self._other_path)\n"
    )
    writes = _state_path_writes(ast.parse(src))
    assert [n.lineno for n in writes] == [2, 3, 4]
    assert _is_self_call(writes[0].args[1], "_build_state_dict")
    assert not _is_self_call(writes[1].args[1], "_build_state_dict")


def test_a_renamed_key_is_caught() -> None:
    """Positive control: the producer literals are read per class, and a renamed key shows in its reader."""
    src = (
        "class CircuitBreaker:\n"
        "    def to_dict(self):\n"
        "        return {'trippedx': 1, 'restart_count': 2}\n"
        "class SelfMonitor:\n"
        "    def _build_state_dict(self, profile=None):\n"
        "        return {'ladder_index': 0, 'consecutive_failsx': 0, 'circuit_breaker': 1}\n"
    )
    written = _producer_keys(src)
    assert written == {
        "state": {"ladder_index", "consecutive_failsx", "circuit_breaker"},
        "circuit_breaker": {"trippedx", "restart_count"},
    }
    unwritten = _unwritten(written)
    assert unwritten["core/metrics_cache.py::_read_monitor_state::data"] == ["consecutive_fails"]
    assert unwritten["core/metrics_cache.py::_read_monitor_state::cb"] == ["tripped"]
    assert unwritten["ops/rc_self_monitor.py::_restore_state::cb"] == ["tripped"]
