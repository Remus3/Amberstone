"""S144-R-19 (a): the game-window locator lives in ``core/game_window.py``.

S156 S7 added the read-only Win32 locator as ``vision_server/_game_window.py``
(removed by this move) for the vision self-grab. TFT-HUD-02 needs the same client rect from inside the
RC process, and RC cannot import anything under ``vision_server``: the package
``__init__`` imports ``_config``, which resolves the vision token at import and
raises without one, and with one it loads the whole :8889 server package
(``_frame``, ``_http``, ``_inference``, ``_pool``) into the RC process.

Adjudicated default (the row's acceptance): move the module to ``core``, no
re-export shim - a shim would leave the tests' ``monkeypatch.setattr(gw, ...)``
of the module internals patching the shim and no longer reaching the code.
The vision self-grab reads it from ``core`` through the ``_frame._game_window``
seam, unchanged in behaviour.
"""
from __future__ import annotations

import ast
import subprocess
import sys

from tests._repo_walk import REPO_ROOT

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_the_locator_is_a_core_module_and_the_old_path_is_gone():
    assert (REPO_ROOT / "core" / "game_window.py").is_file()
    assert not (REPO_ROOT / "vision_server" / "_game_window.py").exists()


def test_importing_the_locator_loads_no_vision_server_module():
    # A fresh isolated interpreter (-I: no user site, no PYTHON* env, no cwd on
    # the path) with only the repo root added, as RC's own process would have.
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "import core.game_window as gw; "
        "assert callable(gw.find_game_window) and callable(gw.plan_crop); "
        "bad = sorted(m for m in sys.modules "
        "if m == 'vision_server' or m.startswith('vision_server.')); "
        "assert not bad, bad"
    )
    proc = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter
        [sys.executable, "-I", "-c", code, str(REPO_ROOT)],
        capture_output=True, text=True, timeout=60,
        creationflags=_NO_WINDOW, check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]


def test_the_vision_seam_reads_the_core_locator(monkeypatch):
    from core import game_window
    from vision_server import _frame

    monkeypatch.undo()  # drop the conftest "no window" stub: reach the real seam
    win = {"client": (1283, 673, 2563, 1393), "screen": (0, 0, 2560, 1440)}
    monkeypatch.setattr(game_window, "find_game_window", lambda: win)
    assert _frame._game_window() is win


def test_no_tracked_python_imports_the_old_module():
    hits = []
    for path in sorted(REPO_ROOT.glob("vision_server/*.py")) + sorted(
            REPO_ROOT.glob("tests/*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names = {a.name for a in node.names}
                mod = node.module or ""
                if mod.endswith("_game_window") or (
                        mod in ("vision_server", "") and "_game_window" in names):
                    hits.append(f"{path.relative_to(REPO_ROOT).as_posix()}:{node.lineno}")
            elif isinstance(node, ast.Import):
                hits.extend(f"{path.relative_to(REPO_ROOT).as_posix()}:{node.lineno}"
                            for a in node.names if a.name.endswith("._game_window"))
    assert hits == []
