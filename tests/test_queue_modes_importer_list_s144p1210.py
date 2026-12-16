"""S144-P-1210: core/queue_modes.py names every production module that imports it.

Before this slice the module docstring opened with "Used by
`dashboard/_state_builder.py` to pre-flip the dashboard's mode_key", while
the tracked tree held thirteen more non-test importers: the TFT gates in the
LCU agent (tools/lcu_agent.py), the rune writer (lcu/lcu_rune_writer.py), the
team-context route (dashboard/routes_team_context.py) and the post-game
timeline (dashboard/builders_lcu_enrich.py), the champ-select coach, the
ARAM meta crawl, and the frozen game-lifecycle module (app/_game_lifecycle.py)
among them. A reader checking what a queue-map edit reaches would have
looked at one of fourteen.

The importers are DERIVED from the tracked tree (tests/_repo_walk, ADR-015),
not restated here: every non-test ``.py`` that imports ``core.queue_modes``
(``import core.queue_modes``, ``from core import queue_modes`` or
``from core.queue_modes import ...``, at any depth, lazy imports included).
  (a) each importer must be named by path in the docstring's importer list;
  (b) every path the list names must be tracked and must still import the
      module (the list cannot outlive a consumer);
  (c) the retired "Used by `dashboard/_state_builder.py`" opening is gone.
Anchors keep an empty derivation from passing, and a positive control runs
check (a) on the pre-fix sentence.
"""
from __future__ import annotations

import ast
import functools
import re

from core import queue_modes
from tests._repo_walk import REPO_ROOT, iter_repo_files, relative_posix

LIST_HEAD = "Importers (every production module that imports core.queue_modes):"

# The consumer sentence as it stood before S144-P-1210 (positive control).
PRE_FIX_TEXT = (
    "Used by `dashboard/_state_builder.py` to pre-flip the dashboard's\n"
    "mode_key (and therefore which `*_coaching_data.json` it reads) once the\n"
    "LCU agent reports a Lobby/ChampSelect queue, BEFORE the in-game\n"
    "LiveClient mode flag (`arena_mode`/`aram_mode`/`tft_mode`/`has_game`)\n"
    "goes live. Once LiveClient is up, its flags take precedence.\n"
)

_PATH = re.compile(r"(?<![\w/.])((?:app|coaches|core|dashboard|game_reader|lcu|lib|modes|scripts|tft|tools)"
                   r"/[A-Za-z0-9_/]+\.py)")


def _tracked() -> list[str]:
    return [relative_posix(p) for p in iter_repo_files(REPO_ROOT, ("*.py",))]


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    return "tests" in parts[:-1] or parts[-1].startswith("test_") or parts[-1] == "conftest.py"


def _imports_queue_modes(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == "core.queue_modes" for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module == "core.queue_modes":
                return True
            if node.level == 0 and node.module == "core" and any(a.name == "queue_modes" for a in node.names):
                return True
    return False


@functools.lru_cache(maxsize=1)
def _importers() -> tuple[str, ...]:
    hits = []
    for rel in _tracked():
        if _is_test_path(rel) or rel.startswith("ops/fleet_kit/") or rel == "core/queue_modes.py":
            continue
        try:
            tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        if _imports_queue_modes(tree):
            hits.append(rel)
    return tuple(sorted(hits))


def _importer_list(doc: str) -> str:
    """The docstring block from LIST_HEAD to the next blank line."""
    assert LIST_HEAD in doc, f"core/queue_modes.py docstring lost its list head {LIST_HEAD!r}"
    block = doc.split(LIST_HEAD, 1)[1]
    return block.split("\n\n", 1)[0]


def _unnamed(text: str) -> list[str]:
    named = set(_PATH.findall(text))
    return [r for r in _importers() if r not in named]


def test_derivation_is_anchored():
    """An empty or narrowed derivation must not pass vacuously.

    A top-level, a lazy (function-body) and a tools/ importer are each found.
    """
    found = _importers()
    for anchor in ("dashboard/_state_builder.py", "dashboard/routes_team_context.py",
                   "tools/lcu_agent.py"):
        assert anchor in found, f"derivation lost a known importer: {anchor}"


def test_every_importer_is_named():
    missing = _unnamed(_importer_list(queue_modes.__doc__ or ""))
    assert missing == [], (
        f"{missing} import core.queue_modes but its docstring importer list "
        "does not name them; add each with its role")


def test_every_named_path_still_imports_the_module():
    named = sorted(set(_PATH.findall(_importer_list(queue_modes.__doc__ or ""))))
    assert named, "the importer list names no path"
    tracked = set(_tracked())
    stale = [p for p in named if p not in tracked or p not in _importers()]
    assert stale == [], f"the importer list names non-importers: {stale}"


def test_the_retired_used_by_opening_is_gone():
    doc = " ".join((queue_modes.__doc__ or "").split())
    assert "Used by `dashboard/_state_builder.py`" not in doc


def test_positive_control_pre_fix_text_misses_importers():
    """The check fails on the pre-fix sentence: it named one importer only."""
    missing = _unnamed(PRE_FIX_TEXT)
    assert "tools/lcu_agent.py" in missing
    assert "dashboard/_state_builder.py" not in missing
    assert len(missing) == len(_importers()) - 1
