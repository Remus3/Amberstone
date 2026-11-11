"""S144-P-751 - ruff S103 (os.chmod with a permissive mask) is held at zero everywhere except one owned file.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select S103`` over the whole tracked tree minus the
vendored ``ops/fleet_kit`` and the agent3 suite: four findings, all in ``tests/test_launcher_first_run.py`` (0o777 x2
and 0o755 x2, test fixtures that make a tmp_path tree readable / writable again before cleanup). That file belongs to
the packaged-app (PKG) work the main session owns, so it is the ONE named exemption here and is not edited. Production
code holds zero S103 sites, as does every other test file; this ratchet keeps both at zero so a new
``os.chmod(path, 0o777)`` (a world-writable file or directory) cannot enter without a deliberate census edit.

The exemption is pinned the other way too: if the owned file is cleaned (zero findings), the exemption must be dropped,
so the ratchet never carries a dead entry. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
# file -> exact S103 count; main-session owned (PKG launcher tests), not edited by the repo lane.
_OWNED_EXEMPT = {"tests/test_launcher_first_run.py": 4}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "S103", *args],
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


def _findings() -> list[tuple[str, int]]:
    held = _held()
    return sorted(
        (rel, d["location"]["row"])
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    )


def test_s103_is_zero_outside_the_owned_exemption():
    found = [(rel, row) for rel, row in _findings() if rel not in _OWNED_EXEMPT]
    assert not found, f"S103 sites (use a 0o700 / 0o600 style mask, or a narrower one): {found}"


def test_owned_exemption_is_exact_and_live():
    """Each exempt file is tracked and still carries exactly its counted findings (no dead entry)."""
    findings = _findings()
    for rel, count in _OWNED_EXEMPT.items():
        assert (REPO_ROOT / rel).is_file(), f"{rel} no longer exists: drop it from _OWNED_EXEMPT"
        got = sum(1 for r, _ in findings if r == rel)
        assert got == count, f"{rel} has {got} S103 findings, the exemption says {count}: update or drop the entry"


def test_probe_is_live():
    """The isolated run reports the shape the ratchet is about, so an empty result is a real scan."""
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin="import os\nos.chmod('x', 0o777)\n")
    assert [d["code"] for d in found] == ["S103"]
