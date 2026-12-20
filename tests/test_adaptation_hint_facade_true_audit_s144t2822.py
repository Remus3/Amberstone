"""S144-T-2822..2823 - coaches/adaptation_hint.py first true-audit pass (the facade itself).

S144-T-2822: the facade carries an ``if __name__ == "__main__"`` guard, so ``python coaches/adaptation_hint.py`` is the
obvious way to run its CLI - and it died at import with ``ModuleNotFoundError: No module named 'coaches'``, because a
script run puts ``coaches/`` (not the repo root) on ``sys.path``. The script form now re-runs itself as the
``coaches.adaptation_hint`` module, so it behaves exactly like ``python -m coaches.adaptation_hint``.

S144-T-2823: the module docstring said no coach imports the helper and that wiring it into a mode coach was "a future
proposal". aram_coach, arena_coach and brawl_coach all import ``format_hint_line`` behind ``RC_COACH_ADAPTATION=1``;
the docstring now names them, and this test reads each named coach so the claim cannot go stale silently again.
"""
from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

from tests._repo_walk import REPO_ROOT

if TYPE_CHECKING:
    from pathlib import Path

_FACADE = REPO_ROOT / "coaches" / "adaptation_hint.py"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(args: list[str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["RC_PHASE3_DB_DIR"] = str(tmp_path)
    env.pop("PYTHONPATH", None)
    env["PYTHONIOENCODING"] = "utf-8"
    # cwd is tmp_path, so neither the repo root nor the worktree is importable by accident.
    return subprocess.run(
        [sys.executable, *args], cwd=tmp_path, env=env, capture_output=True, text=True,
        timeout=120, creationflags=_NO_WINDOW, check=False,
    )


def test_script_form_runs_the_cli(tmp_path: Path) -> None:
    proc = _run([str(_FACADE), "--help"], tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "ModuleNotFoundError" not in proc.stderr
    assert "usage:" in proc.stdout
    assert "--champion" in proc.stdout


def test_script_form_answers_a_query_like_the_module_form(tmp_path: Path) -> None:
    args = ["--champion", "Ahri", "--mode", "aram", "--format", "json"]
    script = _run([str(_FACADE), *args], tmp_path)
    module = _run(["-c", "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                   "runpy.run_module('coaches.adaptation_hint', run_name='__main__', alter_sys=True)",
                   str(REPO_ROOT), *args], tmp_path)
    assert module.returncode == 0, module.stderr
    assert script.returncode == module.returncode, script.stderr
    assert script.stdout == module.stdout
    assert '"present": false' in script.stdout


def test_script_form_does_not_leave_the_coaches_dir_on_sys_path(tmp_path: Path) -> None:
    """The coaches/ dir on sys.path would let a coaches/<name>.py shadow a top-level module of that name."""
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import os, runpy, sys\n"
        "sys.argv = [sys.argv[1], '--help']\n"
        "# A script run puts the script's own dir first on sys.path; run_path does not, so do it here.\n"
        "sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))\n"
        "try:\n"
        "    runpy.run_path(sys.argv[0], run_name='__main__')\n"
        "except SystemExit:\n"
        "    pass\n"
        "import os\n"
        "coaches = os.path.normcase(os.path.dirname(os.path.abspath(sys.argv[0])))\n"
        "print('LEAK' if any(os.path.normcase(os.path.abspath(p or '.')) == coaches for p in sys.path) else 'CLEAN')\n",
        encoding="utf-8",
    )
    proc = _run([str(probe), str(_FACADE)], tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] == "CLEAN"


def test_importing_the_facade_never_runs_the_cli() -> None:
    import coaches.adaptation_hint as facade

    assert facade.__name__ == "coaches.adaptation_hint"
    assert callable(facade.main)


def test_docstring_names_the_coaches_that_import_it() -> None:
    import coaches.adaptation_hint as facade

    doc = facade.__doc__ or ""
    assert "future proposal" not in doc
    assert "RC_COACH_ADAPTATION" in doc
    for coach in ("aram_coach", "arena_coach", "brawl_coach"):
        assert f"coaches/{coach}.py" in doc, coach
        text = (REPO_ROOT / "coaches" / f"{coach}.py").read_text(encoding="utf-8")
        assert "from coaches.adaptation_hint import format_hint_line" in text, coach
        assert 'os.environ.get("RC_COACH_ADAPTATION") == "1"' in text, coach
