"""S144-P-1275: the loop controller refuses an unusable config by name, and reads a BOM one.

Measured 2026-12-17 at lane/repo HEAD 0b51798f74 (ops/loop/loop_controller.py).
The module loads its config at import:

    CFG = json.loads(Path(_CFG_ARG).read_text(encoding="utf-8"))

with only FileNotFoundError / OSError caught. So:

- a config saved with a UTF-8 BOM (PowerShell 5.1 ``Set-Content -Encoding
  UTF8`` writes one) raised JSONDecodeError at import;
- a config that is not JSON, or not UTF-8, raised the same way;
- a config whose top level is a JSON list / string / number / null loaded, and
  the first ``CFG.get`` in ``_cfg_path`` raised AttributeError at import.

``ops/loop/launch_loop.ps1`` starts the controller with ``-WindowStyle Hidden``,
so every one of those died with a traceback nobody sees and no line in
controller.log (``log()`` needs CTL, which needs CFG).

Decision (recorded in the commit): an undecodable or non-object config stays
FATAL - fail closed. Running it as ``{}`` (the missing-file behaviour) would
silently use every default, and ``dry_run`` defaults to False, so a broken
``config.dry.json`` would turn a dry launch into a live one. What changes is
that the refusal is NAMED: ``_load_cfg`` returns ``({}, reason)`` with a reason
naming the path and the error TYPE (never file content), and the module level
appends that line to the default control dir's controller.log through
``_refuse_config`` before exiting non-zero. A BOM is accepted (``utf-8-sig``).
A missing / unreadable file still reads as ``({}, "")``.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"

_SECRET = "sk-not-a-real-key-s144p1275"  # rc-credential-scan: allow-fixture


def _load():
    name = "loop_controller_uut_s144p1275"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def lc():
    return _load()


def test_a_bom_config_loads_as_its_object(lc, tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b'\xef\xbb\xbf{"dry_run": true, "channel": "sdk"}\n')
    assert lc._load_cfg(p) == ({"dry_run": True, "channel": "sdk"}, "")


def test_a_plain_object_config_loads_unchanged(lc, tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b'{"max_cycles": 3}\n')
    assert lc._load_cfg(p) == ({"max_cycles": 3}, "")


def test_an_empty_object_config_is_not_a_refusal(lc, tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b"{}")
    assert lc._load_cfg(p) == ({}, "")


def test_a_missing_config_still_reads_as_empty(lc, tmp_path):
    assert lc._load_cfg(tmp_path / "absent.json") == ({}, "")


def test_a_directory_path_still_reads_as_empty(lc, tmp_path):
    # OSError (IsADirectoryError / PermissionError on Windows) keeps the old branch.
    assert lc._load_cfg(tmp_path) == ({}, "")


@pytest.mark.parametrize(("raw", "kind"), [
    (b'["a", "b"]', "list"),
    (b'"just a string"', "str"),
    (b"42", "int"),
    (b"1.5", "float"),
    (b"true", "bool"),
    (b"null", "NoneType"),
], ids=["list", "str", "int", "float", "bool", "null"])
def test_a_non_object_config_is_refused_by_type(lc, tmp_path, raw, kind):
    p = tmp_path / "config.json"
    p.write_bytes(raw)
    cfg, reason = lc._load_cfg(p)
    assert cfg == {}
    assert kind in reason
    assert str(p) in reason
    assert "not an object" in reason


def test_an_undecodable_config_is_refused_without_its_content(lc, tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(('{"api_key": "' + _SECRET + '", oops}').encode("ascii"))
    cfg, reason = lc._load_cfg(p)
    assert cfg == {}
    assert "JSONDecodeError" in reason
    assert str(p) in reason
    assert _SECRET not in reason
    assert "oops" not in reason


def test_an_empty_file_is_refused(lc, tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b"")
    cfg, reason = lc._load_cfg(p)
    assert cfg == {}
    assert "not JSON" in reason


def test_a_non_utf8_config_is_refused(lc, tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b'{"k": "\xff\xfe"}')
    cfg, reason = lc._load_cfg(p)
    assert cfg == {}
    assert "UnicodeDecodeError" in reason


def test_refuse_config_logs_one_lf_line_and_returns_a_nonzero_exit(lc, tmp_path):
    exc = lc._refuse_config("refusing config X: top-level JSON is list, not an object",
                            tmp_path)
    assert isinstance(exc, SystemExit)
    assert exc.code not in (0, None)
    assert "refusing config X" in str(exc.code)
    data = (tmp_path / "controller.log").read_bytes()
    assert data.count(b"\n") == 1
    assert b"\r" not in data
    assert b"refusing config X" in data


def test_refuse_config_appends_and_never_truncates(lc, tmp_path):
    log = tmp_path / "controller.log"
    log.write_bytes(b"earlier line\n")
    lc._refuse_config("second", tmp_path)
    data = log.read_bytes()
    assert data.startswith(b"earlier line\n")
    assert data.count(b"\n") == 2


def test_refuse_config_creates_a_missing_control_dir(lc, tmp_path):
    ctl = tmp_path / "nested" / "control"
    lc._refuse_config("x", ctl)
    assert (ctl / "controller.log").is_file()


def test_refuse_config_still_returns_when_the_log_cannot_be_written(lc, tmp_path):
    blocker = tmp_path / "not_a_dir"
    blocker.write_bytes(b"")
    exc = lc._refuse_config("x", blocker)
    assert isinstance(exc, SystemExit)
    assert exc.code not in (0, None)


def test_log_still_appends_through_the_shared_helper(lc, tmp_path, monkeypatch):
    monkeypatch.setattr(lc, "CTL", tmp_path)
    lc.log("hello s144p1275")
    data = (tmp_path / "controller.log").read_bytes()
    assert data.endswith(b"hello s144p1275\n")
    assert b"\r" not in data


def test_module_level_load_goes_through_load_cfg_and_refuse_config():
    """The import-time wiring, pinned structurally.

    An end-to-end import with a bad argv[1] would append to the REAL
    ops/loop/control/controller.log (the default control dir is derived from
    __file__), which the fleet test guard forbids, so the wiring is pinned on
    the AST: a module-level ``CFG, _CFG_REFUSAL = _load_cfg(_CFG_ARG)`` directly
    followed by ``if _CFG_REFUSAL: raise _refuse_config(_CFG_REFUSAL, ...)``,
    and no other module-level statement assigns CFG.
    """
    tree = ast.parse(_SRC.read_text(encoding="utf-8"))
    body = tree.body

    def assigns_cfg(node: ast.stmt) -> bool:
        if not isinstance(node, ast.Assign):
            return False
        names = []
        for t in node.targets:
            elts = t.elts if isinstance(t, ast.Tuple) else [t]
            names += [e.id for e in elts if isinstance(e, ast.Name)]
        return "CFG" in names

    idx = [i for i, n in enumerate(body) if assigns_cfg(n)]
    assert len(idx) == 1, "expected exactly one module-level assignment of CFG"
    assign = body[idx[0]]
    (target,) = assign.targets
    assert isinstance(target, ast.Tuple)
    assert [e.id for e in target.elts] == ["CFG", "_CFG_REFUSAL"]
    call = assign.value
    assert isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
    assert call.func.id == "_load_cfg"
    assert [a.id for a in call.args if isinstance(a, ast.Name)] == ["_CFG_ARG"]
    guard = body[idx[0] + 1]
    assert isinstance(guard, ast.If)
    assert isinstance(guard.test, ast.Name) and guard.test.id == "_CFG_REFUSAL"
    (stmt,) = guard.body
    assert isinstance(stmt, ast.Raise)
    assert isinstance(stmt.exc, ast.Call) and isinstance(stmt.exc.func, ast.Name)
    assert stmt.exc.func.id == "_refuse_config"
    assert isinstance(stmt.exc.args[0], ast.Name) and stmt.exc.args[0].id == "_CFG_REFUSAL"
