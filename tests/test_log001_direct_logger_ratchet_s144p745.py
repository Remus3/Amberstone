"""S144-P-745 - ruff LOG001 (``logging.Logger(name)``) is held at zero in production; test code is a pinned census.

``logging.Logger("x")`` builds a logger the logging manager does not know: it has no parent chain, no level
inheritance and no entry in ``logging.Logger.manager.loggerDict``, so ``logging.getLogger("x")`` elsewhere
never returns it and a handler or level configured on the logging tree never reaches it. In production code that
is almost always a bug (a coach or poller whose records silently skip the daily log handler). Measured
2026-11-11 with ``ruff check --isolated`` over the tracked tree: ZERO production findings, nine test findings (ten after the s180 repo landing re-pin).
Nothing pinned either number, so a new production module could copy the test spelling.

Production: held at zero, no baseline row.

Test code: the ten sites are deliberate. Each builds an UNREGISTERED logger so that a test can attach a
capture handler without changing global logging state; ``logging.getLogger`` would register the name and the
NOW-7 logger-leak gate (``tests/_logger_leak_report.py``, armed in ``tests/conftest.py``) would fail the test for
leaving logging state changed. So the rule's advice (use ``getLogger``) is wrong for them and they are pinned
per file instead of rewritten: an eleventh site, or a removed one, fails until its row changes.

Scope: every tracked ``.py`` except the vendored ``ops/fleet_kit`` (byte-pinned by its MANIFEST). Test code is
``tests/`` and any ``*/tests/`` directory, ``test_*.py`` and ``conftest.py``. The run uses NO config
(``--isolated``) so a per-file-ignore cannot hide a finding.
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

_RULE = "LOG001"
_OUT_OF_SCOPE = ("ops/fleet_kit/",)

# test file -> number of deliberate unregistered-logger sites. Exact, per file.
_TEST_CENSUS = {
    "tests/test_log_handlers_lf_s144p196.py": 1,
    "tests/test_log_handlers_lf_s144p199.py": 1,
    "tests/test_log_scrub_secret_redaction_s144t108.py": 1,
    "tests/test_log_scrub_true_audit_s144.py": 1,
    "tests/test_loopback_only_listeners_s185c35.py": 1,
    "tests/test_supervisor_web_bind_rm761.py": 1,
    "tests/test_ws_server_port_in_use_rm756.py": 3,
    "tests/test_ws_server_true_audit.py": 1,
    "tests/test_ws_server_true_audit_s144t1470.py": 1,
}


def _is_test_code(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return (
        rel.startswith("tests/")
        or "/tests/" in rel
        or name.startswith("test_")
        or name == "conftest.py"
    )


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--no-fix", "--no-cache", "--output-format", "json", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def tree_findings() -> list[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    found = []
    for d in _ruff(["--select", _RULE, "."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked and not rel.startswith(_OUT_OF_SCOPE):
            found.append(rel)
    return found


def test_production_code_builds_no_unregistered_logger(tree_findings):
    prod = [f for f in tree_findings if not _is_test_code(f)]
    assert not prod, f"ruff {_RULE} in production code (use logging.getLogger): {sorted(set(prod))}"


def test_test_code_census_is_exact(tree_findings):
    seen = dict(Counter(f for f in tree_findings if _is_test_code(f)))
    assert seen == _TEST_CENSUS, (
        "unregistered-logger sites in test code changed; a new site must be deliberate (a capture handler that "
        "must not touch the logging tree) and gets a census row with that reason: "
        f"seen={seen}"
    )


@pytest.mark.parametrize("rel", sorted(_TEST_CENSUS))
def test_census_file_is_tracked(rel):
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert rel in tracked, f"census row names an untracked file: {rel}"


def test_probe_is_live():
    """The isolated run reports a minimal offender, so an empty production result is a real scan."""
    probe = "import logging\nlg = logging.Logger('x')\n"
    found = _ruff(["--select", _RULE, "--stdin-filename", "probe_mod.py", "-"], stdin=probe)
    assert _RULE in {d["code"] for d in found}


def test_scope_split_reads_test_code_by_name_and_directory():
    assert _is_test_code("tests/test_x.py")
    assert _is_test_code("agents/daemon_slayer/tests/helper.py")
    assert _is_test_code("tools/test_thing.py")
    assert _is_test_code("conftest.py")
    assert not _is_test_code("core/polled_json.py")
    assert not _is_test_code("tools/latest.py")
