"""S144-P-1206: production comments and docstrings stop naming a module ``app.py``.

ARCH-001 split the old ``app.py`` into the ``app`` package (OverlayApp in
``app/__init__.py``, game start / end and the worker queue drains in
``app/_game_lifecycle.py``), and the ``app.py`` shim was later removed
(``overlay.py`` says so). Six non-frozen modules still told a reader that
``app.py`` creates their worker, drains their queue, calls their shutdown or
shares their constants. A reader who searched for that file found nothing,
and one claim was false outright: ``core/sr_aram_worker.py`` labelled its poll
timing constants "shared with app.py" while no runtime module reads them
(only the offline bench tools/run_phase2_perf.py patches two of them).

The check is DERIVED from the tracked tree (tests/_repo_walk, ADR-015): every
non-test ``.py`` line holding the token ``app.py`` is an offender unless
  (a) the file is on the CLAUDE.md frozen list (an edit there needs operator
      approval; ``core/game_snapshot.py`` keeps seven such lines and is filed
      for that approval), or
  (b) the line is a named history note that says the file is gone or was
      split (``_HISTORY``), each pinned to a phrase that must still be there.
Anchors keep an empty derivation from passing, and a positive control runs
the scanner over a pre-fix line.
"""
from __future__ import annotations

import ast
import functools
import re

from tests._repo_walk import REPO_ROOT, iter_repo_files, relative_posix

_TOKEN = re.compile(r"(?<![\w/.])app\.py\b")

# CLAUDE.md "Frozen files" (the .py members): never edited by a lane.
_FROZEN = frozenset({
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py",
    "core/game_snapshot.py", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py",
    "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py",
    "app/_overlay_manager.py", "app/_game_lifecycle.py",
})

# History notes that name app.py as a file that no longer exists.
_HISTORY = {
    "overlay.py": "the old app.py shim was removed",
}

# The six modules this slice corrected (anchor: each must stay clean and
# must still name the app package module that really does the work).
_FIXED = {
    "core/tft_worker.py": "app/_game_lifecycle.py",
    "core/sr_aram_worker.py": "app/_game_lifecycle.py",
    "coaches/tft_coach.py": "app/_game_lifecycle.py",
    "core/base_worker.py": "app/__init__.py",
    "core/feature_policy.py": "app/__init__.py",
    "tft/tft_state_reader.py": "app/_game_lifecycle.py",
}

PRE_FIX_LINE = "# -- Poll timing constants (shared with app.py) ----"


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    return "tests" in parts[:-1] or parts[-1].startswith("test_") or parts[-1] == "conftest.py"


def _hits(text: str) -> list[tuple[int, str]]:
    return [(i, line) for i, line in enumerate(text.splitlines(), 1) if _TOKEN.search(line)]


@functools.lru_cache(maxsize=1)
def _all_hits() -> dict[str, tuple[tuple[int, str], ...]]:
    out: dict[str, tuple[tuple[int, str], ...]] = {}
    for p in iter_repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(p)
        if _is_test_path(rel) or rel.startswith("ops/fleet_kit/"):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        hits = _hits(text)
        if hits:
            out[rel] = tuple(hits)
    return out


def _offenders() -> list[str]:
    bad = []
    for rel, hits in _all_hits().items():
        if rel in _FROZEN:
            continue
        for lineno, line in hits:
            phrase = _HISTORY.get(rel)
            if phrase and phrase in line:
                continue
            bad.append(f"{rel}:{lineno}: {line.strip()}")
    return bad


def test_no_live_module_names_app_py():
    assert _offenders() == []


def test_derivation_is_anchored():
    hits = _all_hits()
    # The frozen game_snapshot lines are still there, so the walk reached core/.
    assert len(hits.get("core/game_snapshot.py", ())) >= 5
    assert "overlay.py" in hits
    assert len(list(iter_repo_files(REPO_ROOT, ("*.py",)))) > 500


def test_history_notes_still_hold_their_phrase():
    hits = _all_hits()
    for rel, phrase in _HISTORY.items():
        assert any(phrase in line for _, line in hits.get(rel, ())), rel


def test_fixed_modules_name_the_real_owner():
    for rel, owner in _FIXED.items():
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert not _hits(text), rel
        assert owner in text, (rel, owner)
        assert (REPO_ROOT / owner).is_file(), owner


def test_scanner_flags_the_pre_fix_line():
    assert _hits(PRE_FIX_LINE) == [(1, PRE_FIX_LINE)]
    assert not _hits("see core/app.py.bak and myapp.py")


def _imports_sr_aram_worker(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(a.name == "core.sr_aram_worker" for a in node.names)
    if isinstance(node, ast.ImportFrom):
        if node.module == "core.sr_aram_worker":
            return True
        return node.module == "core" and any(a.name == "sr_aram_worker" for a in node.names)
    return False


def test_sr_aram_poll_constants_have_no_runtime_reader():
    """The pre-fix comment said the constants were shared with app.py.

    No runtime module reads them; the one reader is the offline bench
    tools/run_phase2_perf.py, which patches the backoff pair and is named
    in the corrected comment.
    """
    names = ("POLL_INTERVAL_S", "BACKOFF_MIN_S", "BACKOFF_MAX_S")
    importers, readers = [], []
    for p in iter_repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(p)
        if _is_test_path(rel) or rel == "core/sr_aram_worker.py":
            continue
        try:
            text = p.read_text(encoding="utf-8")
            tree = ast.parse(text)
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        if any(_imports_sr_aram_worker(node) for node in ast.walk(tree)):
            importers.append(rel)
            if any(re.search(rf"\b{n}\b", text) for n in names):
                readers.append(rel)
    # Anchor: the app package imports the worker class, so the walk is live.
    assert {"app/__init__.py", "app/_game_lifecycle.py"} <= set(importers)
    assert readers == ["tools/run_phase2_perf.py"]
    src = (REPO_ROOT / "core/sr_aram_worker.py").read_text(encoding="utf-8")
    assert "shared with" not in src
    assert "the app package never reads them" in src
    assert "tools/run_phase2_perf.py" in src
