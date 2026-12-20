"""S144-P-1276: an EXPLICIT --config path that cannot be read is refused, not run as {}.

Measured 2026-12-17 at lane/repo HEAD 42e30efc06 (ops/loop/loop_controller.py).
``_load_cfg`` read every OSError as ``({}, "")``, whether the path was the
vendored default (``ops/loop/config.json`` next to the module) or one the
operator passed as argv[1]. ``ops/loop/launch_loop.ps1`` passes ``-Cfg`` through
verbatim, and in ``-Mode dry`` it never opens the file itself (only the live
branch reads ``claude_window_title``). So a mistyped ``-Cfg`` path, or a
``config.dry.json`` that was moved away, started the controller with every
default - and ``dry_run`` defaults to False, so a dry launch ran live, hidden
(``-WindowStyle Hidden``), with nothing in controller.log saying why.

Decision (recorded in the commit): an explicit path that cannot be read is
FATAL, by the same reason S144-P-1275 made an undecodable one fatal. The
refusal names the path and the OSError TYPE only. The implicit default path
keeps ``({}, "")``: the controller can be vendored without its config, and the
pure helpers under unit test never read CFG.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"


def _load():
    name = "loop_controller_uut_s144p1276"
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


def test_an_explicit_missing_config_is_refused_by_name(lc, tmp_path):
    p = tmp_path / "config.dry.jsn.json"
    cfg, reason = lc._load_cfg(p, explicit=True)
    assert cfg == {}
    assert reason.startswith("refusing config ")
    assert str(p) in reason
    assert "FileNotFoundError" in reason


def test_an_explicit_unreadable_path_is_refused(lc, tmp_path):
    # A directory: IsADirectoryError on POSIX, PermissionError on Windows -
    # either way an OSError, and either way the type is named.
    cfg, reason = lc._load_cfg(tmp_path, explicit=True)
    assert cfg == {}
    assert str(tmp_path) in reason
    assert ("IsADirectoryError" in reason) or ("PermissionError" in reason)


def test_the_implicit_default_path_still_reads_missing_as_empty(lc, tmp_path):
    assert lc._load_cfg(tmp_path / "absent.json") == ({}, "")
    assert lc._load_cfg(tmp_path / "absent.json", explicit=False) == ({}, "")


def test_an_explicit_good_config_loads_unchanged(lc, tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b'\xef\xbb\xbf{"dry_run": true}\n')
    assert lc._load_cfg(p, explicit=True) == ({"dry_run": True}, "")


def test_an_explicit_bad_config_keeps_the_s144p1275_reason(lc, tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b"[1]")
    cfg, reason = lc._load_cfg(p, explicit=True)
    assert cfg == {}
    assert "not an object" in reason


def test_explicit_is_keyword_only(lc, tmp_path):
    with pytest.raises(TypeError):
        lc._load_cfg(tmp_path / "absent.json", True)  # noqa: FBT003


def _module_assign(body, name):
    for node in body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                elts = t.elts if isinstance(t, ast.Tuple) else [t]
                if any(isinstance(e, ast.Name) and e.id == name for e in elts):
                    return node
    return None


def test_module_level_load_passes_whether_argv_named_the_config():
    """Pin the import-time wiring structurally.

    An end-to-end import with a bad argv[1] would write the REAL
    ops/loop/control/controller.log, which the fleet test guard forbids.
    ``_CFG_EXPLICIT`` is True exactly when argv[1] chose the config, and the one
    module-level ``_load_cfg`` call passes it as ``explicit=``.
    """
    body = ast.parse(_SRC.read_text(encoding="utf-8")).body
    flag = _module_assign(body, "_CFG_EXPLICIT")
    assert flag is not None, "expected a module-level _CFG_EXPLICIT"
    arg = _module_assign(body, "_CFG_ARG")
    assert arg is not None
    # _CFG_ARG chooses argv[1] on _CFG_EXPLICIT, so the two cannot disagree.
    assert isinstance(arg.value, ast.IfExp)
    assert isinstance(arg.value.test, ast.Name)
    assert arg.value.test.id == "_CFG_EXPLICIT"
    cfg = _module_assign(body, "CFG")
    assert cfg is not None
    call = cfg.value
    assert isinstance(call, ast.Call) and call.func.id == "_load_cfg"
    kw = {k.arg: k.value for k in call.keywords}
    assert isinstance(kw.get("explicit"), ast.Name)
    assert kw["explicit"].id == "_CFG_EXPLICIT"


@pytest.mark.parametrize(("argv", "want"), [
    (["loop_controller.py", "cfg.json"], True),
    (["loop_controller.py", "ops/loop/config.dry.json"], True),
    (["loop_controller.py"], False),
    (["loop_controller.py", "--verbose"], False),
    (["-c", "tests/x.py"], False),
], ids=["json", "path-json", "none", "flag", "py"])
def test_cfg_explicit_expression_matches_argv(argv, want):
    body = ast.parse(_SRC.read_text(encoding="utf-8")).body
    flag = _module_assign(body, "_CFG_EXPLICIT")
    expr = ast.Expression(flag.value)
    ast.fix_missing_locations(expr)

    class _Sys:
        pass

    fake = _Sys()
    fake.argv = argv
    got = eval(compile(expr, "<_CFG_EXPLICIT>", "eval"), {"sys": fake})  # noqa: S307
    assert bool(got) is want
