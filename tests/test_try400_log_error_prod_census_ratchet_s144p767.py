"""S144-P-767 - ruff TRY400 (logging.error inside an except handler, where logging.exception would keep the traceback) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select TRY400`` over every tracked ``.py`` that is not
test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 73 sites in 24
files (re-pinned at the s180 repo landing), and the rule had no ratchet. Every site is the same shape: a ``log.error(...)`` (39) or ``logger.error(...)`` (34)
call with no keyword argument (so no ``exc_info=``; the one exception is ``coach_integration/_profiles.py``, which passes the exception instance as ``exc_info=_exc``), directly inside an ``except`` handler. In 68 of the 73 the handler
binds the exception (``as exc``) and the message formats it, so the cause is logged as text and only the traceback is
dropped; the other 5 are handlers without a binding. The messages are deliberate one-line operator output (agent CLIs,
the data pipeline, the LCU agent), and some of these sites sit in loops that would repeat a multi-line traceback every
poll, so the sites are counted, not rewritten to ``logging.exception``.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW ``log.error`` in a handler is a new finding: use
  ``log.exception`` / ``exc_info=True``, or add a row here on purpose.
- ``test_every_site_is_a_bare_error_call_in_a_handler`` reads each finding's call node and pins the shape (receiver
  ``log`` or ``logger``, method ``error``, no keywords bar the one pinned site, innermost enclosing statement an ``except`` handler), so a
  site cannot change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 71 findings in 23 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import ast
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

_RULE = "TRY400"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 1,
    "agents/agent1_lead/scheduler.py": 4,
    "agents/agent2_backend/migration_rewind.py": 1,
    "agents/agent2_backend/ws_server.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/daemon_slayer/cli.py": 8,
    "coach_integration/_coach.py": 3,
    "coach_integration/_profiles.py": 1,
    "coaches/arena_coach.py": 2,
    "core/build_order_precompute.py": 1,
    "core/build_order_variants.py": 1,
    "core/laning_scenario_precompute.py": 1,
    "mc/server.py": 2,
    "scripts/data_pipeline.py": 9,
    "scripts/patch_champion.py": 2,
    "tft/tft_coach_engine.py": 5,
    "tft/tft_live_analysis.py": 5,
    "tft/tft_vision_reader.py": 1,
    "tools/daemon_slayer_extract.py": 6,
    "tools/ds_matchdb_mcp_server.py": 2,
    "tools/hotkey_listener.py": 1,
    "tools/lcu_agent.py": 12,
    "tools/screen_agent.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULE, *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _call_and_scope(rel: str, row: int, col: int) -> tuple[ast.Call, ast.AST]:
    """The call node at the finding position and its innermost enclosing handler / function node."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and (n.lineno, n.col_offset) == (row, col)]
    assert len(found) == 1, f"{rel}:{row} expected exactly one call at the finding position, got {len(found)}"
    node = found[0]
    while node in parent and not isinstance(node, (ast.ExceptHandler, ast.FunctionDef, ast.AsyncFunctionDef)):
        node = parent[node]
    return found[0], node


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production TRY400 census moved: a new log.error in a handler is a real finding (use log.exception or "
        f"exc_info=True, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 71
    assert len(_CENSUS) == 23


def test_every_site_is_a_bare_error_call_in_a_handler():
    """Each finding is `log.error(...)` / `logger.error(...)` with no keyword, inside an except handler."""
    receivers: Counter = Counter()
    keyword_sites: Counter = Counter()
    bound = 0
    checked = 0
    for rel, row, col in _prod_findings():
        call, scope = _call_and_scope(rel, row, col)
        assert isinstance(call.func, ast.Attribute) and call.func.attr == "error", f"{rel}:{row} is not a .error call"
        if call.keywords:
            keyword_sites[(rel, tuple(k.arg for k in call.keywords))] += 1
        assert isinstance(scope, ast.ExceptHandler), f"{rel}:{row} the call is not inside an except handler"
        receivers[ast.unparse(call.func.value)] += 1
        if scope.name and any(
            isinstance(m, ast.Name) and m.id == scope.name for a in call.args for m in ast.walk(a)
        ):
            bound += 1
        checked += 1
    assert checked == 71
    # The one keyword site passes the caught exception INSTANCE (``exc_info=_exc``), which ruff still reports.
    assert dict(keyword_sites) == {("coach_integration/_profiles.py", ("exc_info",)): 1}, (
        f"the keyword-carrying site set moved: {dict(keyword_sites)}"
    )
    assert dict(receivers) == {"log": 37, "logger": 34}, f"the receiver split moved: {dict(receivers)}"
    assert bound == 66, f"the share that formats the bound exception moved: {bound}"


def test_probe_is_live():
    """The isolated run reports log.error in a handler, not log.exception, an exc_info call, or a call outside one."""
    nl = chr(10)
    plain = nl.join(("import logging", "log = logging.getLogger('x')", "try:", "    x()", "except OSError as e:",
                     "    log.error('bad %s', e)", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=plain)] == ["TRY400"]
    exc = plain.replace("log.error('bad %s', e)", "log.exception('bad')")
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=exc) == []
    info = plain.replace("log.error('bad %s', e)", "log.error('bad', exc_info=True)")
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=info) == []
    outside = nl.join(("import logging", "log = logging.getLogger('x')", "log.error('bad')", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=outside) == []
