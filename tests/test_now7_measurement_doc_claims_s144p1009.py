"""S144-P-1009 - the claims in ``docs/NOW7_LOGGER_LEAK_MEASUREMENT.md`` are pinned against the detector and the tests it names.

The page is the NOW-7 logger-leak measurement record (report-only pass, then the armed gate), and no test named it
(measured 2026-12-03: only a comment in ``tests/test_performance_tracker_lane8_cycle23.py`` and the detector's own
docstring mention it). Read against the tree it carried:
  * an Instrument bullet that said the detector "wraps ``pytest_runtest_protocol``" - the armed gate replaced that one
    wrapper with the per-phase hooks ``pytest_runtest_setup`` / ``_call`` / ``_teardown`` (plus
    ``pytest_terminal_summary``), and ``tests/conftest.py`` imports exactly those four;
  * "``tests/test_now7_logger_leak_detector.py`` (7 tests)", a count that moved (the armed pass grew the file);
  * five position cites into other test files (``:78`` / ``:98`` / ``:139`` / ``:153`` / ``:380`` / ``:320``), of which
    ``:139`` / ``:153`` and ``:320`` had already drifted by a line or two.

Pinned here, each value read from the source (``ast`` and the module itself) and never from the doc:
  * the page is 7-bit ASCII with LF only and carries no ``name.ext:NNN`` or space-led ``:NNN`` cite (with positive
    controls on the pattern);
  * every test file and module the page names exists and is tracked, and every ``file::Class::test`` row in the
    findings table resolves to a real class and method;
  * the env var names, the default report directory (and that it is gitignored), the hooks, ``is_live_ancestor``, the
    ``_detector_error`` bucket and the ``_pytest`` handler exclusion are what the module defines, and the four hooks
    are the ones ``tests/conftest.py`` imports;
  * the mode flags behave as the page says: armed by default, report-only on ``RC_LOGGER_LEAK_REPORT=1``, disarmed on
    ``RC_LOGGER_LEAK_GATE=0``;
  * the class-scoped pairs in ``tests/test_p2w2_ds_f.py`` set and restore ``daemon_slayer.server``, and the two fixed
    tests call ``setLevel`` twice (set, then restore);
  * the PIL / ``rc.lcu`` import-time WARNING comes from ``coaches/_base_coach.py _silence_chatty_loggers()`` called at
    module level;
  * the page's "7 tests" is scoped to the first pass while the detector's test file now holds more.
"""
from __future__ import annotations

import ast
import re
import subprocess

from tests import _logger_leak_report as llr
from tests._repo_walk import REPO_ROOT

_DOC = "docs/NOW7_LOGGER_LEAK_MEASUREMENT.md"
_RAW = (REPO_ROOT / _DOC).read_bytes()
_TEXT = _RAW.decode("utf-8")
_FLAT = " ".join(_TEXT.split())

_NAME_EXT_CITE = re.compile(r"\b[\w./-]+\.(?:py|js|md|json|css|html|ps1):\d+")
_SPACE_LED_CITE = re.compile(r"(?:^|[\s(`]):\d{2,5}\b")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return {p for p in out.split("\0") if p}


def _classes(rel: str) -> dict[str, ast.ClassDef]:
    return {n.name: n for n in ast.walk(ast.parse(_read(rel))) if isinstance(n, ast.ClassDef)}


def _methods(cls: ast.ClassDef) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}


def _find_function(rel: str, name: str) -> ast.FunctionDef:
    for node in ast.walk(ast.parse(_read(rel))):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} is not defined in {rel}")


def _setlevel_calls(fn: ast.FunctionDef) -> int:
    return sum(
        1 for n in ast.walk(fn)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "setLevel"
    )


def test_page_is_ascii_lf_and_cites_no_line_number() -> None:
    assert _RAW.isascii(), f"{_DOC} must be 7-bit ASCII"
    assert b"\r" not in _RAW, f"{_DOC} must use LF only"
    assert not _NAME_EXT_CITE.findall(_TEXT), _NAME_EXT_CITE.findall(_TEXT)
    assert not _SPACE_LED_CITE.findall(_TEXT), _SPACE_LED_CITE.findall(_TEXT)


def test_cite_patterns_detect_what_they_claim_to() -> None:
    assert _NAME_EXT_CITE.findall("see tests/test_x.py:380 now")
    assert _SPACE_LED_CITE.findall("`setUpClass` :78 sets")
    assert _SPACE_LED_CITE.findall("the pair (:139 / :153)")
    assert not _NAME_EXT_CITE.findall("tests/test_x.py and setLevel")
    assert not _SPACE_LED_CITE.findall("the 2h ceiling at 91 percent, port 8889")


def test_named_files_exist_and_are_tracked() -> None:
    tracked = _tracked()
    named = (
        "tests/_logger_leak_report.py", "tests/test_now7_logger_leak_detector.py",
        "tests/test_now6_logger_leak_regression.py", "tests/test_tft_roll_odds.py",
        "tests/test_rewind_timeline_429_retry.py", "tests/test_p2w2_ds_f.py",
        "tests/test_performance_tracker_lane8_cycle23.py", "tests/test_tft_live_analysis_lane8_cycle43.py",
        "tests/conftest.py", "coaches/_base_coach.py",
    )
    for rel in named:
        base = rel.rsplit("/", 1)[1]
        assert base in _TEXT or rel in _TEXT, f"the page no longer names {rel}"
        assert rel in tracked, rel
    for stem in ("test_no_environ_in_assert_operands", "test_no_console_flash_scheduled_tools",
                 "test_loop_concurrency", "test_p2w2_ds_h"):
        assert stem in _TEXT, stem
        assert any(p.startswith(f"tests/{stem}") for p in tracked), stem


def test_every_findings_table_row_resolves_to_a_real_test() -> None:
    rows = re.findall(r"^\| `((?!\.\.\.)[^`]+)` \|", _TEXT, re.M)
    assert len(rows) >= 2, rows  # an empty walk would pass
    for nodeid in rows:
        parts = nodeid.split("::")
        rel = f"tests/{parts[0]}"
        classes = _classes(rel)
        if len(parts) == 3:
            assert parts[1] in classes, (rel, parts[1])
            assert parts[2] in _methods(classes[parts[1]]), nodeid
        else:
            assert parts[1] in {n.name for n in ast.walk(ast.parse(_read(rel))) if isinstance(n, ast.FunctionDef)}
    for cont in re.findall(r"^\| `\.\.\.::(\w+)::(\w+)` \|", _TEXT, re.M):
        assert cont[1] in _methods(_classes("tests/test_p2w2_ds_f.py")[cont[0]]), cont


def test_env_names_default_dir_hooks_and_exclusions_are_the_modules() -> None:
    for const, literal in (
        (llr.ENV_FLAG, "RC_LOGGER_LEAK_REPORT"), (llr.ENV_DIR, "RC_LOGGER_LEAK_REPORT_DIR"),
        (llr.ENV_GATE, "RC_LOGGER_LEAK_GATE"), (llr.ENV_OUTER, "RC_LOGGER_LEAK_OUTER_PID"),
        (llr.ENV_WORKER, "RC_LOGGER_LEAK_WORKER_PID"),
    ):
        assert const == literal, (const, literal)
        assert f"`{literal}" in _TEXT or f"{literal}=" in _TEXT or f"{literal}`" in _TEXT, literal
    assert llr._DEFAULT_DIR.relative_to(REPO_ROOT).as_posix() == "ops/runtime/logger_leak_report"
    assert "`ops/runtime/logger_leak_report/`" in _TEXT
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "ops/runtime/logger_leak_report/leaks-main-1.jsonl"],
        cwd=REPO_ROOT, check=False,
    )
    assert ignored.returncode == 0, "the page says the report dir is gitignored"
    for hook in ("pytest_runtest_setup", "pytest_runtest_call", "pytest_runtest_teardown",
                 "pytest_terminal_summary"):
        assert callable(getattr(llr, hook)), hook
        assert hook in _TEXT, hook
    assert not hasattr(llr, "pytest_runtest_protocol"), "the page says the first pass alone wrapped it"
    assert "first pass wrapped" in _FLAT and "`pytest_runtest_protocol`" in _TEXT
    conftest = _read("tests/conftest.py")
    block = conftest.split("from tests._logger_leak_report import", 1)[1].split(")", 1)[0]
    assert sorted(re.findall(r"pytest_\w+", block)) == sorted(
        ["pytest_runtest_call", "pytest_runtest_setup", "pytest_runtest_teardown", "pytest_terminal_summary"])
    source = _read("tests/_logger_leak_report.py")
    assert '"_detector_error"' in source and 'attribute: "_detector_error"' in _TEXT
    assert 'startswith("_pytest")' in source and "`_pytest.*`" in _TEXT
    assert callable(llr.is_live_ancestor) and "`is_live_ancestor`" in _TEXT
    assert "create_time" in llr.is_live_ancestor.__doc__ and "create-time check" in _TEXT


def test_mode_flags_behave_as_the_page_says() -> None:
    assert llr.gate_armed({}) is True, "the default is ARMED"
    assert llr.is_enabled({llr.ENV_FLAG: "1"}) is True
    assert llr.gate_armed({llr.ENV_FLAG: "1"}) is False, "RC_LOGGER_LEAK_REPORT=1 is report-only"
    assert llr.gate_armed({llr.ENV_GATE: "0"}) is False, "RC_LOGGER_LEAK_GATE=0 disarms one run"
    assert llr.gate_armed({llr.ENV_GATE: "1"}) is True
    assert "the default is ARMED" in _TEXT
    assert "`RC_LOGGER_LEAK_REPORT=1` means report-only" in _FLAT
    assert "`RC_LOGGER_LEAK_GATE=0` disarms" in _FLAT


def test_the_class_scoped_pairs_set_and_restore_the_ds_server_logger() -> None:
    classes = _classes("tests/test_p2w2_ds_f.py")
    for name in ("FiveHundredBodyNoLeakTests", "NonFiniteFloatRejectTests"):
        methods = _methods(classes[name])
        assert {"setUpClass", "tearDownClass"} <= set(methods), name
        assert _setlevel_calls(methods["setUpClass"]) == 1, name
        assert _setlevel_calls(methods["tearDownClass"]) == 1, name
        assert "daemon_slayer.server" in ast.unparse(methods["setUpClass"]), name
    assert "`daemon_slayer.server`" in _TEXT


def test_the_two_fixed_tests_set_then_restore_the_level() -> None:
    for rel, fn in (
        ("tests/test_performance_tracker_lane8_cycle23.py",
         "test_a_raising_record_result_cannot_put_the_key_in_the_log"),
        ("tests/test_tft_live_analysis_lane8_cycle43.py",
         "test_w5_upstream_error_text_is_redacted_before_it_is_logged"),
    ):
        node = _find_function(rel, fn)
        assert _setlevel_calls(node) == 2, f"{fn} must set DEBUG and restore the saved level"
        assert fn in _TEXT, fn
    assert "`rc.tracker`" in _TEXT and "`rc.tft.live`" in _TEXT


def test_the_pil_and_rc_lcu_import_time_levels_come_from_base_coach() -> None:
    tree = ast.parse(_read("coaches/_base_coach.py"))
    fn = _find_function("coaches/_base_coach.py", "_silence_chatty_loggers")
    body = ast.unparse(fn)
    for name in ("PIL", "PIL.PngImagePlugin", "PIL.Image", "PIL.JpegImagePlugin", "rc.lcu"):
        assert repr(name) in body, name
    assert "WARNING" in body
    called_at_module_level = any(
        isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Name) and n.value.func.id == "_silence_chatty_loggers"
        for n in tree.body
    )
    assert called_at_module_level
    assert "`coaches/_base_coach.py`" in _TEXT and "`_silence_chatty_loggers()`" in _TEXT


def test_the_seven_test_count_is_scoped_to_the_first_pass() -> None:
    tests = [
        n for n in ast.walk(ast.parse(_read("tests/test_now7_logger_leak_detector.py")))
        if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
    ]
    assert len(tests) > 7, "the file has grown past the first pass's seven"
    assert "(7 tests in the first pass;" in _FLAT
    assert "(7 tests):" not in _TEXT
