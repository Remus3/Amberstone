"""S144-P-749 - ruff N803 (argument name should be lowercase) is held at zero in PRODUCTION code.

The S144-P-747 ratchet held N803 at zero in test code and left the production sites to a later slice. Measured
2026-11-11 with ``ruff --isolated --target-version py39``: seven production sites in three files, all renamed here:

- ``core/zoi_influence.py``: ``_ally_power`` / ``_enemy_power`` / ``_bubble_radius_frac`` took the normalised time
  scalar as ``T``; now ``t_scalar``. All three have positional callers only (``build_zoi_influence`` passes the local).
- ``dashboard/routes_ds_skill_order.py``: the ``_collapse`` sort-key lambda took the skill letter as ``L``; now
  ``letter``.
- ``tools/hotkey_listener.py``: the WH_KEYBOARD_LL hook proc took the Win32 names ``nCode`` / ``wParam`` / ``lParam``;
  now ``n_code`` / ``w_param`` / ``l_param``. ctypes calls the callback positionally, so the names are free.

One exception since the s180 repo landing: ``core/log_rotation.py`` ``SafeRotatingFileHandler.__init__`` takes
``maxBytes`` / ``backupCount`` (2 sites), the keyword names of ``logging.handlers.RotatingFileHandler`` that it
subclasses and that callers pass by keyword, so they are pinned by name and count in ``_KNOWN_STDLIB_KWARGS`` below
(any other file, or a third site, still fails).

Local-variable names (N806) are a different rule and are not part of this ratchet. Scope: every tracked ``.py`` file
that is not test code, minus the vendored ``ops/fleet_kit``. The run uses NO config (``--isolated``).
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

# Stdlib-compatible keyword names kept on purpose: file -> exact N803 count.
_KNOWN_STDLIB_KWARGS = {"core/log_rotation.py": 2}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "N803", *args],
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


def test_n803_is_zero_in_production_code():
    held = _held()
    found = Counter(
        rel
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    )
    assert dict(found) == _KNOWN_STDLIB_KWARGS, (
        f"N803 sites in production code (lowercase the argument name) differ from the pinned set: {dict(found)}"
    )


def test_probe_is_live():
    """The isolated run reports the shape the ratchet is about, so an empty tree result is a real scan."""
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin="def f(nCode, T):\n    return nCode, T\n")
    assert [d["code"] for d in found] == ["N803", "N803"]


def test_renamed_callbacks_keep_their_callers():
    """The renamed arguments still have exactly the positional callers they had."""
    zoi = (REPO_ROOT / "core/zoi_influence.py").read_text(encoding="utf-8")
    assert "def _ally_power(my_level, t_scalar) -> float:" in zoi
    assert "def _enemy_power(t_scalar) -> float:" in zoi
    assert "def _bubble_radius_frac(px, confidence, power, t_scalar) -> float:" in zoi
    assert "_ally_power(my_level, T)" in zoi
    assert "_enemy_power(T)" in zoi
    assert '_bubble_radius_frac(d["px"], d["confidence"], power, T)' in zoi
    skill = (REPO_ROOT / "dashboard/routes_ds_skill_order.py").read_text(encoding="utf-8")
    assert "key=lambda letter: (_fifth_point_level(skill_order, letter)," in skill
    hook = (REPO_ROOT / "tools/hotkey_listener.py").read_text(encoding="utf-8")
    assert "def _ll_keyboard_proc(n_code, w_param, l_param):" in hook
    assert "_HOOK_PROC_REF = _HOOKPROC(_ll_keyboard_proc)" in hook
    assert "CallNextHookEx(None, n_code, w_param, l_param)" in hook
