"""S144-P-900 - the CodeQL workflow, its config file and the tree they scan are pinned against each other.

Measured 2026-11-14 over ``git ls-files`` (not a walk). ``.github/codeql/codeql-config.yml`` carries a measured
rationale ("docs/_archive/** holds two dead JavaScript files and no Python; tests/** stays analysed") and
``.github/workflows/codeql.yml`` carries a ``push: paths:`` filter that decides which pushes start an analysis.
test_workflow_supply_chain_invariants_s144p893 pins the workflow's pins, permissions and triggers, but nothing
ties the three together, so each of these could drift while the workflow keeps running green:

- the init step's ``config-file:`` names a tracked file (a typo makes CodeQL fail at init, or in older action
  versions silently analyse with no config);
- ``paths-ignore`` is exactly ``docs/_archive/**``, never ``tests/**`` (session 118 adjudicator ruling), and the
  entry is not stale (it still matches tracked files);
- the analysable sources under the ignored archive are exactly the two named dead JavaScript files and no Python
  (the comment's claim; a new archived ``.py`` would be silently unscanned);
- the language matrix is exactly actions / javascript-typescript / python, each ``build-mode: none``;
- the push ``paths:`` filter covers every extension of an analysable source the tree tracks today, so a push
  that changes only a tracked ``.mjs`` or ``.py`` still starts the run, and it keeps the two ``.github`` globs
  that make a workflow or config edit analyse itself.

``test_probes_are_live`` shows each check reports a bad input, because an empty scan would pass for any reason.
"""
from __future__ import annotations

import fnmatch
import posixpath
import subprocess

import pytest
import yaml

from tests._repo_walk import REPO_ROOT

_WORKFLOW = ".github/workflows/codeql.yml"
_CONFIG = ".github/codeql/codeql-config.yml"
_EXPECTED_IGNORE = ["docs/_archive/**"]
# The only analysable sources under the ignored archive. A ratchet: it may shrink, a new row needs a reviewed entry.
_ARCHIVED_ANALYSABLE = {
    "docs/_archive/2026-05-18-dead-dashboard-js/web-js-dashboard.js",
    "docs/_archive/2026-07-07-pengu-stub/index.js",
}
_EXPECTED_MATRIX = {
    "actions": "none",
    "javascript-typescript": "none",
    "python": "none",
}
# CodeQL's python and javascript-typescript extractor extensions that this repo could plausibly track.
_PY_EXT = {".py", ".pyw", ".pyi"}
_JS_EXT = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
_ANALYSABLE_EXT = _PY_EXT | _JS_EXT
# s185 C47: + .cjs for rc-gep/src/preload.cjs (the ow-electron preload is CommonJS).
_PUSH_GLOB_EXTS = {".py", ".js", ".ts", ".mjs", ".cjs"}
_PUSH_REQUIRED_GLOBS = {".github/workflows/**", ".github/codeql/**"}


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return out.splitlines()


def _yaml(rel: str) -> dict:
    return yaml.safe_load((REPO_ROOT / rel).read_text(encoding="utf-8"))


def _ext(path: str) -> str:
    return posixpath.splitext(path)[1].lower()


def _glob_matches(path: str, glob: str) -> bool:
    """git/CodeQL style: ``dir/**`` is any depth under dir; fnmatch's ``*`` already crosses ``/``."""
    return fnmatch.fnmatchcase(path, glob)


def _analysable(paths: list[str]) -> list[str]:
    return [p for p in paths if _ext(p) in _ANALYSABLE_EXT]


def _init_step(wf: dict) -> dict:
    steps = wf["jobs"]["analyze"]["steps"]
    found = [s for s in steps if str(s.get("uses", "")).startswith("github/codeql-action/init@")]
    assert len(found) == 1, f"expected exactly one codeql init step, found {len(found)}"
    return found[0]


def _matrix(wf: dict) -> dict:
    return {row["language"]: row["build-mode"] for row in wf["jobs"]["analyze"]["strategy"]["matrix"]["include"]}


def _push_paths(wf: dict) -> list[str]:
    # PyYAML (YAML 1.1) reads the bare key ``on`` as boolean True.
    triggers = wf.get("on", wf.get(True))
    return list(triggers["push"]["paths"])


def _push_glob_exts(globs: list[str]) -> set[str]:
    return {"." + g.rsplit(".", 1)[1] for g in globs if g.startswith("**/*.")}


def _uncovered_exts(tracked: list[str], ignore: list[str], covered: set[str]) -> set[str]:
    """Extensions of tracked, non-ignored analysable files that no push glob names."""
    live = [p for p in _analysable(tracked) if not any(_glob_matches(p, g) for g in ignore)]
    return {_ext(p) for p in live} - covered


def test_config_file_is_the_tracked_config():
    wf = _yaml(_WORKFLOW)
    cfg = _init_step(wf)["with"]["config-file"]
    assert posixpath.normpath(cfg) == _CONFIG
    assert _CONFIG in set(_tracked())


def test_paths_ignore_is_exactly_the_archive_and_not_stale():
    ignore = _yaml(_CONFIG)["paths-ignore"]
    assert ignore == _EXPECTED_IGNORE
    assert not any(g.startswith(("tests", "./tests")) for g in ignore), "tests/** stays analysed (session 118)"
    tracked = _tracked()
    assert [p for p in tracked if any(_glob_matches(p, g) for g in ignore)], "ignore entry matches no tracked file"


def test_archive_holds_only_the_two_named_analysable_files_and_no_python():
    archived = [p for p in _analysable(_tracked()) if _glob_matches(p, _EXPECTED_IGNORE[0])]
    assert not [p for p in archived if _ext(p) in _PY_EXT], "the config comment says the archive holds no Python"
    assert set(archived) <= _ARCHIVED_ANALYSABLE, "a new analysable archived file: review it and add a row"
    assert set(archived) == _ARCHIVED_ANALYSABLE, "a named archived file is gone: shrink _ARCHIVED_ANALYSABLE"


def test_language_matrix_is_exactly_the_three_languages_with_no_build():
    assert _matrix(_yaml(_WORKFLOW)) == _EXPECTED_MATRIX


def test_push_filter_covers_every_tracked_analysable_extension():
    globs = _push_paths(_yaml(_WORKFLOW))
    assert set(globs) >= _PUSH_REQUIRED_GLOBS
    covered = _push_glob_exts(globs)
    assert covered == _PUSH_GLOB_EXTS
    tracked = _tracked()
    assert _uncovered_exts(tracked, _EXPECTED_IGNORE, covered) == set()
    # Floors: an empty enumeration would pass the line above for any reason.
    live = _analysable(tracked)
    assert sum(_ext(p) == ".py" for p in live) >= 1000
    assert sum(_ext(p) == ".js" for p in live) >= 50
    assert sum(_ext(p) == ".mjs" for p in live) >= 10
    assert "rc-gep/src/preload.cjs" in live


def test_probes_are_live():
    # Uncovered-extension scanner: a tracked .tsx outside the archive is reported; inside the ignore it is not.
    assert _uncovered_exts(["a/b.tsx", "c.py"], _EXPECTED_IGNORE, {".py"}) == {".tsx"}
    assert _uncovered_exts(["docs/_archive/x/b.tsx"], _EXPECTED_IGNORE, {".py"}) == set()
    assert _uncovered_exts(["web/x.cts"], [], _PUSH_GLOB_EXTS) == {".cts"}
    assert _uncovered_exts(["web/x.cjs"], [], _PUSH_GLOB_EXTS) == set()
    # Glob matcher: archive globs match at depth, not siblings.
    assert _glob_matches("docs/_archive/a/b/c.js", "docs/_archive/**")
    assert not _glob_matches("docs/other/c.js", "docs/_archive/**")
    # PyYAML reads `on` as True: both spellings resolve.
    assert _push_paths({True: {"push": {"paths": ["**/*.py"]}}}) == ["**/*.py"]
    assert _push_paths({"on": {"push": {"paths": ["**/*.js"]}}}) == ["**/*.js"]
    assert _push_glob_exts(["**/*.py", ".github/workflows/**", "**/*.mjs"]) == {".py", ".mjs"}
    # Init-step and matrix readers refuse a wrong shape.
    with pytest.raises(AssertionError):
        _init_step({"jobs": {"analyze": {"steps": [{"uses": "actions/checkout@x"}]}}})
    assert _matrix({"jobs": {"analyze": {"strategy": {"matrix": {"include": [
        {"language": "python", "build-mode": "autobuild"}]}}}}}) != _EXPECTED_MATRIX
    assert _ext("A/B.MJS") == ".mjs"
