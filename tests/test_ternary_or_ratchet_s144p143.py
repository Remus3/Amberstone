"""RM-1529 - FURB110 (``x if x else y`` written as ``x or y``) is held at a baseline that only shrinks.

FURB110 is not selected by ruff.toml. Measured 2026-11-05 with ``ruff check --isolated`` (target py39):
production code carried 27 sites; 17 files hand-wrote ``value if value else fallback`` where
``value or fallback`` is the same expression (the condition and the chosen branch read the same name,
so truthiness is tested once either way and no call is repeated).

``_BASELINE`` holds the findings that stay, each for a named reason:

- ``app/_overlay_manager.py``: a frozen file (CLAUDE.md), not edited without operator approval.
- (``tools/ddragon_mirror_refresh.py`` and ``tools/upstream_drift_check.py`` were held by another lane
  branch when this ratchet landed; S144-P-508 fixed both once no lane branch touched them, and they
  moved from this baseline to ``_FIXED``.)
- (``tools/ds_form_index_prefilter.py``, ``docs/_rsc_score/calibrate.py``, ``docs/_rescore/tally.py`` and
  ``docs/_rsc_score/tally_ab.py`` were baselined here as "no ruff fix" / "dated scripts"; S144-P-593 read
  each site: the tested expression is a plain name, a subscript or an indexed list element, with no call
  and no side effect, so ``or`` is a pure rewrite, and the four moved to ``_FIXED``.)

An entry in ``_BASELINE`` that stops offending fails ``test_baseline_is_exact`` until it is dropped; a
new finding anywhere else fails ``test_no_new_findings``.

Scope: tracked ``.py`` files. ``tests/``, any ``*/tests/`` directory, ``agents/daemon_slayer`` and the
``agents/agent3_testing/suite`` test suite are out of scope. The run uses NO config (``--isolated``) so a
per-file-ignore cannot hide a finding.
"""
from __future__ import annotations

import collections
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

_RULE = "FURB110"
_OUT_OF_SCOPE = (
    "tests/",
    "tools/tests/",
    "agents/daemon_slayer/",
    "agents/agent3_testing/suite/",
)
# file -> finding count that stays (reasons in the module docstring). Only shrinks.
_BASELINE = {
    "app/_overlay_manager.py": 1,
}
_FIXED = (
    "coaches/loadout_resolver.py",
    "core/disk_guard.py",
    "core/ds_antitank_hint.py",
    "core/ds_capability_gap.py",
    "core/ds_scaling_hint.py",
    "core/operator_notify.py",
    "core/operator_push.py",
    "core/precomputed_laning_coach.py",
    "core/vision_server_argv.py",
    "dashboard/routes_lobby_aux.py",
    "docs/_rescore/tally.py",
    "docs/_rsc_score/calibrate.py",
    "docs/_rsc_score/tally_ab.py",
    "ops/audit/ds_perm_swarm/run_consolidate.py",
    "ops/loop/repo_review.py",
    "scripts/postmortem_analyze.py",
    "tft/tft_live_analysis.py",
    "tft/tft_standalone.py",
    "tools/p3_ascii_census.py",
    "tools/ddragon_mirror_refresh.py",
    "tools/ds_form_index_prefilter.py",
    "tools/stop_claim_gate.py",
    "tools/upstream_drift_check.py",
)


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--no-fix", "--no-cache", "--output-format", "json", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def tree_counts() -> dict[str, int]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    counts: collections.Counter = collections.Counter()
    for d in _ruff(["--select", _RULE, "."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked and not rel.startswith(_OUT_OF_SCOPE) and "/tests/" not in rel:
            counts[rel] += 1
    return dict(counts)


def test_no_new_findings(tree_counts):
    extra = {f: n for f, n in tree_counts.items() if n > _BASELINE.get(f, 0)}
    assert not extra, f"ruff {_RULE} findings beyond the baseline, file: count: {extra}"


def test_baseline_is_exact(tree_counts):
    """A baseline row that no longer offends (or offends less) must shrink or go."""
    stale = {f: n for f, n in _BASELINE.items() if tree_counts.get(f, 0) != n}
    assert not stale, f"baseline rows to shrink or drop (file: recorded): {stale}"


@pytest.mark.parametrize("rel", _FIXED)
def test_fixed_module_is_ascii_and_lf(rel):
    raw = (REPO_ROOT / rel).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw


@pytest.mark.parametrize("rel", _FIXED)
def test_fixed_module_stays_clean(rel, tree_counts):
    assert rel not in tree_counts


def test_probe_is_live():
    """The isolated run reports a minimal offender, so an empty tree result is a real scan."""
    probe = "def f(x):\n    return x if x else 'd'\n"
    found = _ruff(["--select", _RULE, "--stdin-filename", "probe_mod.py", "-"], stdin=probe)
    assert {d["code"] for d in found} == {_RULE}


@pytest.mark.parametrize("value", [0, 0.0, "", None, [], {}, (), False, 1, "a", [0], {"k": 1}, (None,)])
def test_rewrite_is_equivalent(value):
    """The premise of each fix: ``x or y`` returns the same object ``x if x else y`` does."""
    sentinel = object()
    assert (value if value else sentinel) is (value or sentinel)  # noqa: FURB110 - the pre-fix form is the premise under test


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 5: the docstring names ``_BASELINE`` and restates no count of it.

    The counts it keeps are dated: the 2026-11-05 measurement's "27 sites", of which RM-1529 rewrote those in
    "17 files" and baselined the rest; S144-P-508 and S144-P-593 later fixed all of the rest bar the row
    ``_BASELINE`` holds.
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns (findings, hits,
    modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=("production", "test")), ("27 sites", "17 files"))
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    local = beyond_kept(
        local_counts(doc, ("findings?", "hits?", "modules?", "rows?"), ("production", "test")),
        (),
    )
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
