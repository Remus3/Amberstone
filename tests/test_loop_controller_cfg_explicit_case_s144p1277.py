"""S144-P-1277: an argv[1] config whose suffix is not lower-case ".json" is still explicit.

Measured 2026-12-17 at lane/repo HEAD 596f9e1faa (ops/loop/loop_controller.py).
``_CFG_EXPLICIT`` matched ``sys.argv[1].endswith(".json")``, which is
case-sensitive. Windows paths are not: ``launch_loop.ps1 -Mode dry -Cfg
ops/loop/CONFIG.DRY.JSON`` (backslashed on Windows) passes the path through verbatim and, in dry mode,
never opens it itself. The controller then took the argv as "no config named",
loaded the default ``ops/loop/config.json`` instead - which carries
``dry_run: false`` - and so a dry launch ran LIVE, hidden, with no log line.

Decision (recorded in the commit): match the suffix case-insensitively. The
rejected alternative, refusing any argv[1] that is not ``.json``, would refuse
every pytest / ``-c`` import of the module, whose argv[1] is a test path or a
flag. Reverses if: the controller grows a real argument parser.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"


def _flag_expr():
    for node in ast.parse(_SRC.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "_CFG_EXPLICIT":
                    expr = ast.Expression(node.value)
                    ast.fix_missing_locations(expr)
                    return compile(expr, "<_CFG_EXPLICIT>", "eval")
    raise AssertionError("expected a module-level _CFG_EXPLICIT")


def _explicit(argv):
    class _Sys:
        pass

    fake = _Sys()
    fake.argv = argv
    return bool(eval(_flag_expr(), {"sys": fake}))  # noqa: S307


@pytest.mark.parametrize("arg", [
    "CONFIG.DRY.JSON",
    r"ops\loop\config.dry.JSON",
    "ops/loop/config.Json",
    "cfg.jSoN",
], ids=["upper", "upper-suffix-backslash", "title", "mixed"])
def test_a_json_suffix_in_any_case_names_the_config(arg):
    assert _explicit(["loop_controller.py", arg]) is True


@pytest.mark.parametrize("arg", [
    "tests/test_x.py",
    "-q",
    "config.json.bak",
    "CONFIG.JSONL",
    "",
], ids=["py", "flag", "bak", "jsonl", "empty"])
def test_a_non_json_argv_is_still_not_a_config(arg):
    assert _explicit(["loop_controller.py", arg]) is False


def test_the_lower_case_form_still_names_the_config():
    assert _explicit(["loop_controller.py", "ops/loop/config.dry.json"]) is True
    assert _explicit(["loop_controller.py"]) is False
