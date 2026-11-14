"""S144-P-977 - the claims in ADR-015 (repo-root enumeration goes through tests/_repo_walk) are pinned against the tree.

``docs/adr/README.md`` sends every session to the ADRs before it re-litigates a choice. Read against the tree
(2026-11-14), ADR-015 had three stale statements:

  * Watch for 2 said two guards still walk the repo root without the helper (RM-395). Both adopted
    ``tests/_repo_walk`` the day the ADR was written; the README row still said RM-395 was open.
  * The Context cited the census as the module docstring's ``:5-11``; it runs 5-13, and the docstring's own cite of a
    line in ``tests/test_target_state_caller_p1l4.py`` had moved. Both now name a symbol, not a line.
  * The walk is no longer rglob-then-filter: the index is the candidate list and the git-absent path prunes.

Pinned here, every fact read from the tree and never from the record: the ADR carries the dated Update and keeps its
original body; the two former holdouts import the walker and call neither ``rglob`` nor ``os.walk`` in code (AST);
``EXCLUDED_DIRS`` names the trees the ADR names; ``tracked_relpaths`` is cached; the anthropic pin keeps only
``{tests, docs}`` and passes ``tracked_only=False`` in its net-new-site arm; the skip-hygiene anchor exists;
``SHARED_SHA256`` pins only the two shared loop files; the README row no longer says RM-395 is open; and the
walker's docstring no longer cites a line of another file.

Not pinned (named so a gap is not read as covered): every measurement figure in the ADR (9112 / 4772, 2082 / 1685,
the ten-guard census), the number of consuming test files, and the 39 subdirectory walks.
"""
from __future__ import annotations

import ast
import re

from tests import _repo_walk
from tests._repo_walk import REPO_ROOT

_ADR = "docs/adr/ADR-015-shared-repo-enumeration.md"
_README = "docs/adr/README.md"
_HOLDOUTS = (
    "tests/test_dead_endpoint_cleanup_item186.py",
    "tests/test_laning_verdict_flip_retired.py",
)


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _calls(src: str) -> list[str]:
    """Dotted names of every call in ``src`` that is ``rglob`` or ``os.walk`` (code only, never comments)."""
    found = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if isinstance(fn, ast.Attribute):
            if fn.attr == "rglob":
                found.append("rglob")
            elif fn.attr == "walk" and isinstance(fn.value, ast.Name) and fn.value.id == "os":
                found.append("os.walk")
    return found


def test_adr_carries_the_dated_update_and_keeps_the_original():
    text = _read(_ADR)
    head, sep, upd = text.partition("## Update 2026-11-14")
    assert sep, f"{_ADR} must carry a '## Update 2026-11-14' section"
    assert "S144-P-977" in upd
    assert "test_adr015_claims_s144p977.py" in upd
    for kept in ("## Context", "## Decision", "## Consequences", "**Watch for:**"):
        assert kept in head, kept
    assert "Adoption is partial" in head


def test_the_two_former_holdouts_use_the_walker_and_never_walk_the_root_by_hand():
    for rel in _HOLDOUTS:
        src = _read(rel)
        tree = ast.parse(src)
        imports = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.ImportFrom) and n.module == "tests"
            and any(a.name == "_repo_walk" for a in n.names)
        ]
        assert imports, f"{rel} must import tests._repo_walk"
        used = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "repo_files"
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "_repo_walk"
        ]
        assert used, f"{rel} must enumerate through _repo_walk.repo_files"
        assert _calls(src) == [], f"{rel} walks by hand again: {_calls(src)}"


def test_the_hand_walk_detector_sees_both_shapes():
    assert _calls("import os\nfor _ in os.walk('.'):\n    pass\nlist(P.rglob('*.py'))\n") == ["os.walk", "rglob"]
    assert _calls("# P.rglob('*.py') in a comment\nx = 'os.walk(a)'\n") == []


def test_excluded_dirs_names_the_trees_the_adr_names():
    named = {".claude", "_archive", "node_modules", "python-embed", "moon_sync_inbox", "responder_export"}
    assert named <= set(_repo_walk.EXCLUDED_DIRS)
    for name in named:
        assert f"`{name}`" in _read(_ADR) or name in _read(_ADR), name


def test_tracked_relpaths_is_cached_and_the_walker_fails_closed_to_none():
    assert hasattr(_repo_walk.tracked_relpaths, "cache_info")
    assert _repo_walk.tracked_relpaths.cache_info().maxsize == 8
    src = _read("tests/_repo_walk.py")
    assert src.count("return None") >= 3, "git missing, nonzero exit and an empty listing must each return None"
    assert "return frozenset(entries)" in src


def test_anthropic_pin_keeps_only_tests_and_docs_and_owns_the_tracked_only_false_arm():
    src = _read("tests/test_anthropic_base_url_pin.py")
    tree = ast.parse(src)
    skip = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_SKIP_DIRS" for t in node.targets):
            skip = ast.literal_eval(node.value)
    assert skip == {"tests", "docs"}
    assert "tracked_only=False" in src
    assert "_repo_walk.iter_repo_files(" in src


def test_the_skip_hygiene_anti_vacuity_anchor_still_exists():
    src = _read("tests/test_skip_condition_hygiene.py")
    assert "def test_universe_covers_every_test_bearing_tree_in_the_repo" in src
    assert re.search(r'assert "tests" in discovered', src)


def test_shared_sha256_pins_only_the_two_loop_files():
    src = _read("tests/test_loop_concurrency.py")
    block = re.search(r"^SHARED_SHA256 = \{(.*?)^\}", src, re.S | re.M)
    assert block, "SHARED_SHA256 literal not found"
    keys = re.findall(r'^\s+"([^"]+)":', block.group(1), re.M)
    assert sorted(keys) == ["slots.py", "winmutex.py"]
    assert "_repo_walk" not in block.group(1)


def test_readme_row_no_longer_calls_rm395_open_and_the_walker_cites_no_foreign_line():
    row = next(ln for ln in _read(_README).splitlines() if ln.startswith("| [015]"))
    assert "RM-395 open" not in row and "RM-395 shipped" in row
    assert row.split("|")[3].strip().startswith("Accepted")
    assert not re.search(r"\.py:\d+", _read("tests/_repo_walk.py")), "cite a symbol, not a line of another file"
