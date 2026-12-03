"""S144-P-1001: tests/test_suite_does_not_write_live_tree.py names its producers by symbol.

The RM-406 census in that file carried a reason string per row, and eighteen cites in them
located the writer by position (``agents/_supervisor_common.py:224``,
``core/coaching_timestamps.py:33``, ``core/tft_worker.py:157`` / ``:158``,
``app/_game_lifecycle.py:112`` / ``:178``, ``core/hot_reload.py:176`` and so on).
Every one had drifted: line 224 of the supervisor module is a comment, line 176 of
hot_reload is GAME_PROCESS_NAMES, line 112 of _game_lifecycle is a docstring, and
the anvil SHADOW_PATH moved from :39 to :53.

Each reason now names the file and the function, class or constant that does the
write. This guard pins the repair so it does not slide back:

  1. no ``name.ext:NNN`` position cite in the census file (a regex positive control
     proves the pattern still matches the old shapes);
  2. the replacement prose is present;
  3. every symbol the reasons now name still resolves in its file, read from the
     AST of the real source (a function, class or module-level name, never a text
     search that a comment could satisfy);
  4. the file is ASCII and LF, and its source still parses.

Tier-1, read-only. Slice 3 of the S144-P-998 series.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_suite_does_not_write_live_tree.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json):\d+")

_REPLACEMENT_PROSE = (
    "_build_logger builds the logger at IMPORT",
    "_install_rc_log_tee tees the 'rc' logger",
    "(the LFRotatingFileHandler path)",
    "tools/hotkey_listener.py _setup_logging resolves its log",
    "core/aram_coach_shadow.py module-level SHADOW_PATH was absent",
    "core/objective_playbook_shadow.py module-level SHADOW_PATH, same omission",
    "core/macro_response_shadow.py module-level SHADOW_PATH, same omission",
    "core/anvil_shadow.py module-level SHADOW_PATH, same omission",
    "_trace_coach_tick derives the path from _APP_DIR",
    "save_tft_rating takes its root as an argument",
    "GameLifecycleManager.on_game_end in app/_game_lifecycle.py",
    "GameLifecycleManager.on_game_start in app/_game_lifecycle.py",
    "write_disabled_placeholder in",
    "update_heatmap atomic-writes _HEATMAP_FILE",
    "core/coaching_timestamps.py _RUNTIME_DIR, read at call time",
    "core/hot_reload.py HotReloadWatcher._fire",
)

# (file, kind, name): kind is "func" (module-level def), "method" (Class.name),
# "class" or "assign" (module-level assignment to that name).
_SYMBOLS = (
    ("agents/_supervisor_common.py", "func", "_build_logger"),
    ("agents/_supervisor_common.py", "func", "_install_rc_log_tee"),
    ("tools/hotkey_listener.py", "func", "_setup_logging"),
    ("core/aram_coach_shadow.py", "assign", "SHADOW_PATH"),
    ("core/objective_playbook_shadow.py", "assign", "SHADOW_PATH"),
    ("core/macro_response_shadow.py", "assign", "SHADOW_PATH"),
    ("core/anvil_shadow.py", "assign", "SHADOW_PATH"),
    ("coaches/_base_coach.py", "assign", "_APP_DIR"),
    ("coaches/_base_coach.py", "method", "BaseCoach._trace_coach_tick"),
    ("performance_tracker.py", "func", "save_tft_rating"),
    ("performance_tracker.py", "func", "_mode_file"),
    ("performance_tracker.py", "func", "_ratings_dir"),
    ("app/_game_lifecycle.py", "method", "GameLifecycleManager.on_game_start"),
    ("app/_game_lifecycle.py", "method", "GameLifecycleManager.on_game_end"),
    ("core/tft_worker.py", "method", "TftWorker.__init__"),
    ("core/feature_policy.py", "func", "write_disabled_placeholder"),
    ("tft/placement_aggregator.py", "func", "update_heatmap"),
    ("tft/placement_aggregator.py", "assign", "_HEATMAP_FILE"),
    ("core/coaching_timestamps.py", "assign", "_RUNTIME_DIR"),
    ("core/hot_reload.py", "method", "HotReloadWatcher._fire"),
)


def _text() -> str:
    return TARGET.read_bytes().decode("ascii")


def _assigned_names(tree: ast.Module) -> set[str]:
    out: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.add(node.target.id)
    return out


def _resolves(rel: str, kind: str, name: str) -> bool:
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    if kind == "assign":
        return name in _assigned_names(tree)
    if kind == "func":
        return any(isinstance(n, funcs) and n.name == name for n in tree.body)
    if kind == "class":
        return any(isinstance(n, ast.ClassDef) and n.name == name for n in tree.body)
    cls_name, meth = name.split(".")
    return any(
        isinstance(c, ast.ClassDef) and c.name == cls_name
        and any(isinstance(m, funcs) and m.name == meth for m in c.body)
        for c in tree.body
    )


def test_target_carries_no_position_cite():
    found = _POSITION_CITE.findall(_text())
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_pattern_matches_the_old_shapes():
    """Positive control: the pattern must have caught every shape that was there."""
    for old in (
        "agents/_supervisor_common.py:224 builds the logger",
        "core/tft_worker.py:158 writes into",
        "app/_game_lifecycle.py:112, which is",
        "tft/placement_aggregator.py:113-115 atomic-writes",
        "core/coaching_timestamps.py:33, same constant",
        "core/hot_reload.py:176 - the suite",
    ):
        assert _POSITION_CITE.search(old), old
    for fine in ("core/hot_reload.py HotReloadWatcher._fire", "x.py::test", "index.html:"):
        assert not _POSITION_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text()
    missing = [p for p in _REPLACEMENT_PROSE if p not in text]
    assert not missing, f"replacement prose lost from {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 20
    bad = [s for s in _SYMBOLS if not _resolves(*s)]
    assert not bad, f"symbols the census names no longer resolve: {bad}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert not _resolves("core/hot_reload.py", "method", "HotReloadWatcher._no_such")
    assert not _resolves("core/hot_reload.py", "func", "_no_such")
    assert not _resolves("core/hot_reload.py", "assign", "NO_SUCH_CONST")
    assert not _resolves("core/hot_reload.py", "method", "NoSuchClass._fire")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
