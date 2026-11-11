"""S144-P-757 - ruff N812, N802 and N999 are pinned in PRODUCTION code (N812 at zero, N802 and N999 as exact censuses).

Measured 2026-11-11 with ``ruff --isolated --target-version py39`` over every tracked ``.py`` file that is not test
code, minus the vendored ``ops/fleet_kit`` and the agent3 suite. None of the three rules had a production ratchet
(the S144-P-640 file covers N811 / N814 / N815 only).

- N812 (a lowercase module imported under an upper-case alias): one production site,
  ``tools/ds_cross_eval/run_all.py`` (``import probe_champion as P``). Fixed here: the import is now plain
  ``import probe_champion`` and the three ``P.`` uses spell the module, so N812 is held at ZERO. The one test that
  patched ``run_all.P`` (``tests/test_ds_cross_eval_atomic_write_rm258.py``) patches ``run_all.probe_champion``.
- N802 (a function name that is not lowercase): three production sites, all of them overrides of a standard-library
  method that the ``logging`` machinery calls by its camelCase name, so the name cannot change:
  ``core/log_rotation.py`` ``SafeRotatingFileHandler.shouldRollover`` and ``.doRollover`` (subclass of
  ``logging.handlers.RotatingFileHandler``) and ``core/log_setup.py`` ``DailyRotatingFileHandler.shouldRollover``
  (frozen file, also a ``RotatingFileHandler`` subclass). Counted, not renamed: a rename would silently stop the
  override from being called.
- N999 (an invalid module name): one site, ``ops/audit/p2w5_sweep_sliceA.py``. The file is a retired one-shot sweep
  script whose GLYPH_MAP keys ``ops/audit/P3_WORKMAP.md`` marks NEVER-TOUCH and that ``tests/test_ops_audit_verify_writers_atomic_s144p206.py``
  addresses by its path, so it is counted, not renamed.

A new production N802 or N999 site fails the census; an entry that stops offending fails it too, so the table
cannot go stale. Scope and the isolated run follow the S144-P-749 ratchet.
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

# (rule, repo-relative file) -> number of findings. N812 has no rows: it is held at zero.
_CENSUS = {
    ("N802", "core/log_rotation.py"): 2,  # SafeRotatingFileHandler.shouldRollover / doRollover (stdlib override)
    ("N802", "core/log_setup.py"): 1,  # DailyRotatingFileHandler.shouldRollover (stdlib override; frozen file)
    ("N999", "ops/audit/p2w5_sweep_sliceA.py"): 1,  # retired one-shot sweep, path-pinned by a test and a doc
}


def _ruff(args: list[str], select: str, stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", select, *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    if rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE):
        return False
    return True


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, str, int]]:
    held = _held()
    out = []
    for d in _ruff(["."], "N812,N802,N999"):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"]))
    return sorted(out)


def test_n812_is_zero_in_production_code():
    found = [f for f in _prod_findings() if f[0] == "N812"]
    assert not found, f"N812 sites in production code (import the module under a lowercase name): {found}"


def test_n802_and_n999_match_the_census_exactly():
    actual = Counter((code, rel) for code, rel, _ in _prod_findings() if code != "N812")
    assert dict(actual) == _CENSUS, (
        "production N802 / N999 census moved: a new site is a real finding (rename it, or add a justified row), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for _, rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_n802_rows_are_stdlib_logging_overrides():
    """Each N802 row is an override the logging module calls by its camelCase name, so a rename would break it."""
    for rel, base in (("core/log_rotation.py", "RotatingFileHandler"), ("core/log_setup.py", "RotatingFileHandler")):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert base in text, rel
        assert "def shouldRollover(self, record" in text, rel
    assert "def doRollover(self) -> None:" in (REPO_ROOT / "core/log_rotation.py").read_text(encoding="utf-8")


def test_probe_is_live(tmp_path):
    """The isolated run reports each shape the ratchet is about, so an empty tree result is a real scan."""
    n812 = _ruff(["--stdin-filename", "probe_mod.py", "-"], "N812", stdin="import os.path as P\n")
    assert [d["code"] for d in n812] == ["N812"]
    n802 = _ruff(["--stdin-filename", "probe_mod.py", "-"], "N802", stdin="def doThing():\n    return 1\n")
    assert [d["code"] for d in n802] == ["N802"]
    # N999 only fires for a module inside a package, so the probe is a tmp package.
    pkg = tmp_path / "probe_pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "BadName.py").write_text("x = 1\n", encoding="utf-8")
    n999 = _ruff([str(pkg / "BadName.py")], "N999")
    assert [d["code"] for d in n999] == ["N999"]


def test_renamed_import_keeps_its_callers():
    """run_all spells the module itself and no alias ``P`` is left behind."""
    src = (REPO_ROOT / "tools/ds_cross_eval/run_all.py").read_text(encoding="utf-8")
    assert "import probe_champion  # noqa: E402" in src
    assert "probe_champion._ds_patch()" in src
    assert "probe_champion.probe(ch)" in src
    assert "probe_champion._write_probe(" in src
    assert " as P" not in src
