"""S144-P-756 - ruff S102 (exec), S314 (stdlib XML parse) and F821 (undefined name) are pinned as exact censuses.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select S102,S314,F821`` over the whole tracked
tree minus the vendored ``ops/fleet_kit`` and the agent3 suite: 21 findings (re-pinned at the s180 repo landing), none of the three rules had a ratchet.

- S102 (``exec``): ZERO in production code. Six sites in five test files (test_contributing_claims_s144p911, test_log_scrub_secret_redaction_s144t108,
  test_py_source_ascii_rm300 x2, test_ratchet_rules_union_mro_memo_s144q249, test_sr_schedule_true_audit_s144), each running a snippet or a fixture module whose
  behaviour IS the thing under test, so the rule's advice (do not exec) has nothing to replace it with.
- S314 (``xml.etree`` parse of untrusted data): production holds the one line in ``core/pro_match_index.py`` that
  ``test_xml_parser_import_census_s144p442`` already explains (an operator-local workbook, test-only module);
  nine more sit in four test files that parse the repo's own task-scheduler XML templates or a locally written
  report, never network input.
- F821 (undefined name): five sites, one in each of five frozen ``app/`` modules (four ``app: "OverlayApp"``
  annotations carrying ``# type: ignore[name-defined]``, and one ``-> "GameEnvelope"`` return annotation in
  ``app/_state_authority.py`` with none; the names are string annotations, never evaluated at runtime).
  Frozen files take no edit, so they are counted, not rewritten. Any NEW F821 is a real NameError waiting on the
  first call that reaches it, so a count that grows must fail.

The census is exact per (rule, file): a new site fails, and a row that goes dead (cleaned, or the file removed) fails
too so the table never carries a dead entry. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RULES = ("S102", "S314", "F821")

# rule -> {file: exact count}
_CENSUS: dict[str, dict[str, int]] = {
    "S102": {
        "tests/test_contributing_claims_s144p911.py": 1,
        "tests/test_log_scrub_secret_redaction_s144t108.py": 1,
        "tests/test_py_source_ascii_rm300.py": 2,
        "tests/test_ratchet_rules_union_mro_memo_s144q249.py": 1,
        "tests/test_sr_schedule_true_audit_s144.py": 1,
    },
    "S314": {
        "core/pro_match_index.py": 1,
        "tests/test_now7_logger_leak_detector.py": 1,
        "tests/test_operator_notify.py": 3,
        # s201 landing merge: re-measured on the merged tree (the test parses the task XML the code under test generated, never untrusted input)
        "tests/test_operator_notify_true_audit_s144t826.py": 1,
        "tests/test_pytest_ini_empty_parameter_set.py": 1,
        "tests/test_task_xml_templates_rm723.py": 4,
    },
    "F821": {
        "app/_game_lifecycle.py": 1,
        "app/_health_monitor.py": 1,
        "app/_overlay_manager.py": 1,
        "app/_remediation.py": 1,
        "app/_state_authority.py": 1,
    },
}


def _ruff(args: list[str], select: str, stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", select, *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if not t.startswith(_OUT_OF_SCOPE)}
    assert len(held) > 500, "the tracked-file walk returned almost nothing"
    return held


def _measured() -> dict[str, Counter]:
    held = _held()
    out: dict[str, Counter] = {rule: Counter() for rule in _RULES}
    for d in _ruff(["."], ",".join(_RULES)):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out[d["code"]][rel] += 1
    return out


def test_census_is_exact_per_rule_and_file():
    measured = _measured()
    for rule in _RULES:
        assert dict(measured[rule]) == _CENSUS[rule], (
            f"{rule}: measured {dict(measured[rule])} != census {_CENSUS[rule]} "
            "(a new site, or a dead row to drop)"
        )


def test_census_files_are_tracked():
    held = _held()
    for rule, rows in _CENSUS.items():
        for rel in rows:
            assert rel in held, f"{rule} census row {rel} is not a tracked in-scope file"


def test_exec_is_zero_in_production_code():
    prod = [rel for rel in _CENSUS["S102"] if not rel.startswith("tests/")]
    assert prod == [], f"exec in production code: {prod}"


def test_undefined_name_is_confined_to_frozen_app_modules():
    """Every F821 row is a frozen app/ module; a new one anywhere else is a real defect to fix, not to count."""
    outside = [rel for rel in _CENSUS["F821"] if not rel.startswith("app/_")]
    assert outside == [], f"F821 outside the frozen app modules: {outside}"


@pytest.mark.parametrize(
    ("rule", "source"),
    [
        ("S102", "exec('x = 1')\n"),
        ("S314", "import xml.etree.ElementTree as ET\nET.fromstring('<a/>')\n"),
        ("F821", "def f():\n    return missing_name\n"),
    ],
)
def test_probe_is_live(rule, source):
    """The isolated run reports the shape each rule is about, so an empty result is a real scan."""
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], rule, stdin=source)
    assert [d["code"] for d in found] == [rule]
