"""S144-P-892 - a library module that nothing in production refers to is pinned by name (a set that only shrinks).

Measured 2026-11-14 over the tracked tree at this commit (``tools/``, ``scripts/``, ``ops/`` and ``docs/`` are CLI,
audit and one-shot directories whose files are meant to be run by name, so they are not library modules and are left
out of the candidate set): of the library ``.py`` modules (every production module outside those four directories,
test code, the vendored kit and the agent3 suite), exactly eight have no other tracked code file naming them: ``core/anthropic_client.py``,
``core/highlight_reel.py``, ``core/lcu_mastery.py``, ``core/mayhem_augment_source.py``, ``core/meta_crawl.py``,
``core/pro_match_index.py``, ``core/provider_cascade.py`` and ``core/replay_seek.py``. "Naming" is deliberately loose:
the module's file stem appears as an identifier token in any tracked ``.py`` / ``.js`` / ``.mjs`` / ``.ps1`` / ``.bat``
/ ``.cmd`` / ``.yml`` file outside ``tests/``, ``docs/`` and the module itself. The loose match can only OVER-report a
referrer (a comment or an unrelated key spelled the same), so the eight are a floor, not an estimate. Prose and
generated maps (``*.md``, the generated ``atlas.html``, BACKLOG, LEDGER) are not referrers: a module that only a
document names is still unwired.

Each of the eight has its own dedicated test file that imports it (the table ``ROWS`` below names one per module).
That is why this is a ratchet and not a deletion: the prove-it-dead bar (every consumer checked, an owning row that
has decided delete over revive) is not met for any of them, and "no importer yet" is the wiring state, not a defect.
What was missing is a guard that notices the NEXT orphan: a new library module that lands with only its own test would
sit here unseen. A module that gains a production importer (or is deleted) leaves the set and the test fails until its
row is dropped; a module that loses its last importer, or a new one that never gets one, fails the same test until it
is added here with its test.

Test code, docs and the CLI directories are not pinned. The scan reads tracked files only.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# Rows: library modules with no production referrer, each with its dedicated test (the proof it is a tested library
# awaiting wiring, not scratch). Only shrinks.
ROWS: dict[str, str] = {
    "core/anthropic_client.py": "tests/test_anthropic_base_url_pin.py",
    "core/highlight_reel.py": "tests/test_highlight_reel_rm639.py",
    "core/lcu_mastery.py": "tests/test_lcu_mastery.py",
    "core/mayhem_augment_source.py": "tests/test_mayhem_augment_source_rm866.py",
    # core/meta_crawl.py left 2026-12-16 (S144-P-1262): the core/queue_modes.py docstring importer list (S144-P-1210)
    # names it, and the loose token match reads that as a referrer. It still has no production importer.
    "core/pro_match_index.py": "tests/test_pro_match_index.py",
    "core/provider_cascade.py": "tests/test_provider_cascade.py",
    "core/replay_seek.py": "tests/test_replay_seek.py",
}

_CLI_DIRS = ("tools/", "scripts/", "ops/", "docs/")
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_SKIP_STEMS = {"__init__", "__main__", "conftest"}
_REFERRER_PATTERNS = ("*.py", "*.js", "*.mjs", "*.ps1", "*.bat", "*.cmd", "*.yml")
_TOKEN = re.compile(r"[A-Za-z0-9_]+")


def _is_test_or_doc(rel: str) -> bool:
    return rel.startswith(("tests/", "docs/")) or "/tests/" in rel


def _is_library_module(rel: str) -> bool:
    if not rel.endswith(".py") or _is_test_or_doc(rel) or rel.startswith(_OUT_OF_SCOPE):
        return False
    if rel.startswith(_CLI_DIRS):
        return False
    return PurePosixPath(rel).stem not in _SKIP_STEMS


def unreferenced(modules: list[str], referrers: dict[str, str]) -> set[str]:
    """Library modules whose stem is no identifier token of any referrer file other than the module itself."""
    stems = {m: PurePosixPath(m).stem for m in modules}
    wanted = set(stems.values())
    seen: dict[str, set[str]] = {s: set() for s in wanted}
    for rel, text in referrers.items():
        for token in wanted.intersection(_TOKEN.findall(text)):
            seen[token].add(rel)
    return {m for m, stem in stems.items() if not (seen[stem] - {m})}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8", errors="ignore")


def _measure() -> tuple[list[str], set[str]]:
    tracked = [relative_posix(p) for p in repo_files(REPO_ROOT, _REFERRER_PATTERNS)]
    modules = [t for t in tracked if _is_library_module(t)]
    referrers = {t: _read(t) for t in tracked if not _is_test_or_doc(t) and not t.startswith(_OUT_OF_SCOPE[0])}
    return modules, unreferenced(modules, referrers)


def test_the_walk_is_not_vacuous():
    modules, _ = _measure()
    assert len(modules) > 150, "the library-module walk returned almost nothing"
    assert any(m.startswith("core/") for m in modules)
    assert not any(m.startswith(_CLI_DIRS) for m in modules)


def test_unreferenced_library_modules_equal_the_pinned_rows():
    _, orphans = _measure()
    new = sorted(orphans - set(ROWS))
    gone = sorted(set(ROWS) - orphans)
    assert not new, (
        f"a library module has no production referrer (wire it, delete it with prove-it-dead evidence, or pin it "
        f"here with its dedicated test): {new}"
    )
    assert not gone, f"a pinned module now has a production referrer or is gone - drop its row: {gone}"


def test_every_row_is_a_tracked_module_with_a_dedicated_test_that_imports_it():
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    for module, test in ROWS.items():
        assert module in tracked, module
        assert test in tracked, test
        stem = PurePosixPath(module).stem
        pkg = PurePosixPath(module).parent.as_posix().replace("/", ".")
        pattern = re.compile(
            rf"^\s*(from\s+{re.escape(pkg)}\s+import\s+[^\n#]*\b{stem}\b|from\s+{re.escape(pkg)}\.{stem}\s+import|"
            rf"import\s+{re.escape(pkg)}\.{stem}\b)",
            re.MULTILINE,
        )
        assert pattern.search(_read(test)), f"{test} does not import {module}"


def test_probe_flags_an_orphan_and_honours_each_kind_of_referrer():
    modules = ["core/orphan_mod.py", "core/used_mod.py", "core/ps_mod.py", "core/self_only.py", "core/near.py"]
    referrers = {
        "core/orphan_mod.py": "x = 1\n",
        "core/used_mod.py": "from core import orphan_mod_other\n",
        "app/loop.py": "from core import used_mod\n",
        "ops/run.ps1": "python -m core.ps_mod\n",
        "core/self_only.py": "# self_only is named here, in its own file\n",
        "core/near.py": "near_miss = 1\n",
        "web/x.js": "const nearer = 1;\n",
    }
    assert unreferenced(modules, referrers) == {"core/orphan_mod.py", "core/self_only.py", "core/near.py"}
    # a substring is not a token: orphan_mod_other does not name orphan_mod
    assert "core/orphan_mod.py" in unreferenced(modules, {"core/used_mod.py": "orphan_mod_other = 1"})


def test_probe_scope_rules():
    assert _is_library_module("core/x.py")
    assert _is_library_module("agents/daemon_slayer/x.py")
    assert not _is_library_module("tools/x.py")
    assert not _is_library_module("scripts/x.py")
    assert not _is_library_module("ops/audit/x.py")
    assert not _is_library_module("docs/_rescore/x.py")
    assert not _is_library_module("tests/x.py")
    assert not _is_library_module("agents/daemon_slayer/tests/x.py")
    assert not _is_library_module("core/__init__.py")
    assert not _is_library_module("ops/fleet_kit/x.py")
    assert not _is_library_module("core/x.js")
