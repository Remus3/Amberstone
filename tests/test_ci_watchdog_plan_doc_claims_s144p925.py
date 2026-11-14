"""S144-P-925 - the claims in ``docs/CI_WATCHDOG_PLAN.md`` are pinned against ``tools/ci_watchdog.py``.

``docs/CI_WATCHDOG_PLAN.md`` is the watchdog's scoping plan plus its build history, and no test named it (measured
2026-11-14: only the task XML description mentions it). Read against the code it carried five stale statements:
  * its open-questions answer named ``tools/ci_watchdog._MERGE_METHOD``, a constant that no longer exists (the GitHub
    squash-merge was replaced by the local landing);
  * its fixer tool list said ``Bash(git:*)``; since RM-692 git is allowed per verb (``_CLAUDE_GIT_VERBS``);
  * it called the plan a "10-step plan" and the test file "27 tests" / "30 total", all counts that moved;
  * its architecture block omitted ``attempts/`` and ``pr_creations.jsonl``, two runtime paths the module owns;
  * its cost model priced the fixer at one model although the kit's spawn now owns the model.

Pinned here, each value read from the source (``ast`` for constants, the module itself for the plan) and never from
the doc:
  * the doc is 7-bit ASCII with LF only, and the paths it names are tracked;
  * every runtime file the architecture block names equals a path constant of the module under ``RUNTIME_DIR``, and the
    two it used to omit are named;
  * the numbers in the prose (poll limit, strikes, PR cap, attempt age, step timeouts, poll cadence, task time limit)
    equal the module constants and the task XML;
  * ``_MERGE_METHOD`` is absent from the code and the doc names it only as gone; ``Bash(git:*)`` is absent from the
    allow list and the doc names it only as never used; the per-verb allow list is what the doc says;
  * the land steps the doc names are the labels ``plan_dispatch`` returns, in order, and the plan is longer than the
    ten steps the doc was first written for;
  * every function or constant the doc backticks as a ``tools/ci_watchdog.py`` symbol is defined there;
  * the repo slug and the run-list fields the doc quotes are what ``_list_runs`` runs;
  * the test files named under "Tests today" exist, are tracked and name the watchdog.
"""
from __future__ import annotations

import ast
import re
import subprocess

from tests._repo_walk import REPO_ROOT
from tools import ci_watchdog as cw

_DOC = "docs/CI_WATCHDOG_PLAN.md"
_RAW = (REPO_ROOT / _DOC).read_bytes()
_TEXT = _RAW.decode("utf-8")
_SRC_PATH = "tools/ci_watchdog.py"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return {p for p in out.split("\0") if p}


def _module_names() -> set[str]:
    """Top-level function, class and assigned names of the watchdog module."""
    names: set[str] = set()
    for node in ast.parse(_read(_SRC_PATH)).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _architecture_block() -> str:
    block = _TEXT.split("## Architecture", 1)[1]
    fence = block.split("```", 2)
    return fence[1]


def _plan_labels() -> list[str]:
    return [label for label, _argv in cw.plan_dispatch(1, "0" * 40)]


def test_doc_is_ascii_and_lf() -> None:
    assert _RAW.isascii(), f"{_DOC} must be 7-bit ASCII"
    assert b"\r" not in _RAW, f"{_DOC} must use LF only"


def test_named_paths_are_tracked() -> None:
    tracked = _tracked()
    for rel in (
        "tools/ci_watchdog.py", "tools/ci_watchdog_fix.md", "ops/RC-CIWatchdog.xml",
        "tests/test_ci_watchdog.py", "tests/test_no_bot_push_or_ui_merge.py",
        "docs/adr/ADR-012-bridge-decommissioned.md",
    ):
        assert rel in tracked, rel
    for rel in ("tools/ci_watchdog.py", "tools/ci_watchdog_fix.md", "ops/RC-CIWatchdog.xml"):
        assert rel in _TEXT, rel
    for directory in ("tests/snapshot_panels", "tests/snapshot_regressions", "tests/phase2_smoke",
                      "tests/phase8_smoke"):
        assert directory in _TEXT, directory
        assert any(p.startswith(directory + "/") for p in tracked), directory
    assert "ADR-012" in _TEXT


def test_architecture_block_names_each_runtime_file_the_module_owns() -> None:
    block = _architecture_block()
    runtime = {
        cw.SENTINEL.name: "last_seen_run_id.txt",
        cw.HALT.name: "HALT",
        cw.AUDIT.name: "audit.jsonl",
        cw.ESCALATION.name: "ESCALATION.md",
        cw.PR_LOG.name: "pr_creations.jsonl",
    }
    for actual, doc_name in runtime.items():
        assert actual == doc_name, (actual, doc_name)
        assert doc_name in block, doc_name
    assert f"{cw.ATTEMPTS_DIR.name}/<run-id>.txt" in block
    for path in (cw.SENTINEL, cw.HALT, cw.AUDIT, cw.ESCALATION, cw.ATTEMPTS_DIR, cw.PR_LOG):
        assert path.parent == cw.RUNTIME_DIR, path
    assert cw.RUNTIME_DIR.relative_to(cw._PROJECT_ROOT).as_posix() == "ops/runtime/ci_watchdog"
    assert "ops/runtime/ci_watchdog/" in block


def test_numbers_in_the_prose_equal_the_module_constants() -> None:
    assert f"--limit {cw.POLL_LIMIT}" in _TEXT
    assert f"max {cw.MAX_ATTEMPTS} PR attempts per run-id" in _TEXT
    assert f"max {cw.MAX_PR_PER_24H} PR creations per 24h" in _TEXT
    assert f"aged out after {cw.ATTEMPTS_MAX_AGE_S // (24 * 3600)} days" in _TEXT
    assert f"claude_fix {cw._STEP_TIMEOUTS['claude_fix']}s" in _TEXT
    assert f"wait_checks {cw._STEP_TIMEOUTS['wait_checks']}s" in _TEXT
    assert "the 2-strike escalation" in _TEXT.lower()


def test_poll_cadence_and_time_limit_equal_the_task_xml() -> None:
    xml = _read("ops/RC-CIWatchdog.xml")
    assert "<Interval>PT2M</Interval>" in xml.split("<Triggers>", 1)[1]
    assert "Poll cadence = 120s" in _TEXT and "every 2 min" in _TEXT
    assert "<ExecutionTimeLimit>PT30M</ExecutionTimeLimit>" in xml
    assert "PT10M -> PT30M" in _TEXT
    assert "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>" in xml
    assert "MultipleInstancesPolicy=IgnoreNew" in _TEXT
    assert "tools\\ci_watchdog.py" in _TEXT and "--arm" in xml


def test_a_gone_constant_and_a_blanket_git_allow_are_named_only_as_gone() -> None:
    assert "_MERGE_METHOD" not in _module_names()
    assert "_MERGE_METHOD" not in _read(_SRC_PATH)
    for line in _TEXT.splitlines():
        if "_MERGE_METHOD" in line:
            assert "GONE" in line, line
    assert "Bash(git:*)" not in cw._CLAUDE_ALLOWED_TOOLS
    for line in _TEXT.splitlines():
        if "Bash(git:*)" in line:
            assert "never `Bash(git:*)`" in line, line
    assert "Bash(git push:*)" in cw._CLAUDE_DISALLOWED_TOOLS
    assert "RM-692" in _TEXT
    for verb in cw._CLAUDE_GIT_VERBS:
        assert f"Bash(git {verb}:*)" in cw._CLAUDE_ALLOWED_TOOLS, verb
    assert "Bash(git push:*)" not in cw._CLAUDE_ALLOWED_TOOLS
    assert "push" not in cw._CLAUDE_GIT_VERBS


def test_land_steps_the_doc_names_are_the_plan_labels_in_order() -> None:
    labels = _plan_labels()
    named = ("land_fetch", "land_head", "land_branch", "land_squash", "land_commit", "land_verify", "land_push",
             "pr_close")
    for step in named:
        assert step in _TEXT, step
    assert [lab for lab in labels if lab in named] == list(named)
    assert tuple(lab for lab in labels if lab.startswith("land_")) == cw._LAND_STEPS
    assert len(labels) > 10, "the doc says the plan outgrew its first 10 steps"
    assert "plan_dispatch` returns more" in _TEXT
    for step in ("wait_checks", "claude_fix", "diff_names"):
        assert step in labels, step
    assert labels.index("wait_checks") < labels.index("land_fetch")
    assert labels.index("claude_fix") < labels.index("push")


def test_backticked_module_symbols_are_defined() -> None:
    defined = _module_names()
    claimed = {
        "plan_dispatch", "execute_dispatch", "is_stale", "resolve_worktree", "_CLAUDE_GIT_VERBS", "_STEP_TIMEOUTS",
    }
    for sym in claimed:
        assert f"`{sym}" in _TEXT, sym
        assert sym in defined, sym
    assert "RC_CI_WATCHDOG_WORKTREE" in _TEXT and cw.WORKTREE_ENV == "RC_CI_WATCHDOG_WORKTREE"
    assert "`RC-CIWatchdog` folder" in _TEXT and cw._WORKTREE_DIRNAME == "RC-CIWatchdog"
    assert ".ci_watchdog_context.md" in _TEXT and cw._CONTEXT_FILE == ".ci_watchdog_context.md"
    assert "`ci-fix/<run-id>`" in _TEXT and cw.branch_name(7) == "ci-fix/7"
    assert "ci-land/<id>" in _TEXT and cw.land_branch_name(7) == "ci-land/7"


def test_repo_slug_and_run_list_fields_are_what_list_runs_runs() -> None:
    assert cw.REPO in _TEXT
    src = _read(_SRC_PATH)
    m = re.search(r'"--json", "([A-Za-z,]+)"', src)
    assert m, "_list_runs --json fields not found"
    assert m.group(1) in _TEXT
    assert "--branch main" in _TEXT and '"--branch", "main"' in src


def test_tests_today_section_names_real_watchdog_tests() -> None:
    section = _TEXT.split("## Tests today", 1)[1]
    named = re.findall(r"`(tests/test_ci_watchdog[A-Za-z0-9_]*\.py)`", section)
    assert len(set(named)) == 5, named
    tracked = _tracked()
    for rel in named:
        assert rel in tracked, rel
        assert "ci_watchdog" in _read(rel) or "cw." in _read(rel), rel
    on_disk = {p for p in tracked if re.fullmatch(r"tests/test_ci_watchdog[A-Za-z0-9_]*\.py", p)}
    assert on_disk - set(named) == set(), "a watchdog test file the section does not list"
