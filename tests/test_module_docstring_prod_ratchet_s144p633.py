"""D100 / D104 - a production or root-tests module and package carry a docstring (S144-P-633, S144-P-636).

ruff.toml does not select D100 (missing module docstring) or D104 (missing package docstring) and no
earlier ratchet covers them. Five production packages (``core``, ``modes``, ``modules``, ``ops``,
``ops/audit``) had an empty or comment-only ``__init__.py``; each now states in one line what the
package holds, so ``help(core)`` and an outsider reading the tree learn something. The change is a
string expression statement at the top of the file: the import behaviour is unchanged (checked by
``test_package_docstring_is_set``).

The baseline row ``core/safe_coach_output.py`` (held while another lane branch changed it) was
dropped at the s159 landing: that lane's version carries the docstring. ``_BASELINE`` can only shrink:
a file that reaches zero must leave it, and a new finding anywhere fails.

S144-P-636 brought the root ``tests/`` tree in: 17 test modules whose leading ``#`` comment block is now
the module docstring (text unchanged) and 14 test packages (``tests`` itself and 13 subpackages) with a
one-line docstring. ``test_package_docstring_is_set`` covers those packages too.

S144-P-638 brought ``agents/daemon_slayer/tests`` in: six old unittest modules (beam, data_loader, dps,
engine, rank, stats) gained a one-line module docstring and the package ``__init__.py`` one line
(``test_package_docstring_is_set`` covers ``agents.daemon_slayer.tests``).

Scope: tracked ``.py`` files, including the root ``tests/`` tree and ``agents/daemon_slayer/tests``. The
nested ``tools/tests`` directory and the vendored ``ops/fleet_kit`` are out of scope. The run uses NO
config (``--isolated``) so a per-file-ignore cannot hide a finding.
"""
from __future__ import annotations

import collections
import importlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "D100,D104"
_OUT_OF_SCOPE = (
    "tools/tests/",
    "ops/fleet_kit/",
)
# file -> finding count that stays (module docstring). Only shrinks. Empty since the s159 landing: the
# true-audit lane's core/safe_coach_output.py carries its module docstring, so its row was dropped.
_BASELINE: dict[str, int] = {}
_FIXED_PACKAGES = (
    "core",
    "modes",
    "modules",
    "ops",
    "ops.audit",
    "tests",
    "tests.fixtures",
    "tests.fixtures.snapshots",
    "tests.fu01_minimap",
    "tests.fu02_team_context",
    "tests.phase2_smoke",
    "tests.phase4_dispatch_validate",
    "tests.phase7_polish",
    "tests.phase8_smoke",
    "tests.phase_b_champ_select",
    "tests.preflip_mode",
    "tests.rc2_l3",
    "tests.snapshot_panels",
    "tests.snapshot_regressions",
    "agents.daemon_slayer.tests",
)


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--no-fix", "--no-cache", "--output-format", "json", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin,
        check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def tree_counts() -> dict[str, int]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    counts: collections.Counter = collections.Counter()
    for d in _ruff(["--select", _RULES, "."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked and not rel.startswith(_OUT_OF_SCOPE):
            counts[rel] += 1
    return dict(counts)


def test_no_new_findings(tree_counts):
    extra = {f: n for f, n in tree_counts.items() if n > _BASELINE.get(f, 0)}
    assert not extra, f"ruff {_RULES} findings beyond the baseline, file: count: {extra}"


def test_baseline_is_exact(tree_counts):
    """A baseline row that no longer offends (or offends less) must shrink or go."""
    stale = {f: n for f, n in _BASELINE.items() if tree_counts.get(f, 0) != n}
    assert not stale, f"baseline rows to shrink or drop (file: recorded): {stale}"


@pytest.mark.parametrize("pkg", _FIXED_PACKAGES)
def test_package_docstring_is_set(pkg):
    init = REPO_ROOT.joinpath(*pkg.split(".")) / "__init__.py"
    assert init.is_file(), f"{init} missing - update _FIXED_PACKAGES"
    assert relative_posix(init) not in set(_BASELINE)
    mod = importlib.import_module(pkg)
    assert isinstance(mod.__doc__, str)
    assert mod.__doc__.strip(), f"{pkg} has an empty docstring"
    assert "\n" not in mod.__doc__.strip(), f"{pkg} docstring is meant to be one line"


def test_probe_is_live():
    """The isolated run reports minimal offenders, so an empty tree result is a real scan."""
    bad_mod = "x = 1\n"
    found = _ruff(["--select", _RULES, "--stdin-filename", "probe_mod.py", "-"], stdin=bad_mod)
    assert "D100" in {d["code"] for d in found}
    bad_pkg = ""
    found = _ruff(["--select", _RULES, "--stdin-filename", "probe_pkg/__init__.py", "-"], stdin=bad_pkg)
    assert "D104" in {d["code"] for d in found}
    ok = '"""One line."""\nx = 1\n'
    assert not _ruff(["--select", _RULES, "--stdin-filename", "probe_mod.py", "-"], stdin=ok)


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 4: the docstring names ``_BASELINE`` and restates no count of it.

    The count it keeps is the dated S144-P-636 measurement, "17 test modules", all fixed and so held by no row.
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns (findings, hits,
    modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=("production", "test")), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    local = beyond_kept(
        local_counts(doc, ("findings?", "hits?", "modules?", "rows?"), ("production", "test")),
        ("17 test modules",),
    )
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
