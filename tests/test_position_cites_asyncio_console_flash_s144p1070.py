"""S144-P-1070: two test-support files name repo code by symbol, not by line snapshot.

Slice of the S144-P-998 series (position cites in test files). A census of tracked
non-guard tests for ``name.py:NNN`` cites found two files whose cites into THIS repo
had drifted:

  * ``tests/test_no_console_flash_scheduled_tools.py`` located the hook spawn sites by
    ``rc_facts.py:92, :110``, ``precommit_gate.py:66, :254, :540``, ``pytest_guard.py:56``
    and ``edit_lint_check.py:68``. Measured at HEAD the ``creationflags=_NO_WINDOW``
    spawns sit at other lines in every one of them. The comment now names the four
    modules, whose spawn sites the guard itself enumerates.
  * ``tests/_asyncio_isolation.py`` located the ``pw_browser`` fixture by
    ``tests/snapshot_panels/conftest.py:246``; it now names the fixture. Its cites into
    the installed third-party playwright package stay (they are the measurement, not a
    claim about this repo) and now say they hold for the measured version only.

This guard pins the repair:

  1. the console-flash file carries no ``name.ext:NNN`` position cite at all;
  2. the asyncio file carries only the named third-party cites, none into this repo;
  3. the replacement prose is present;
  4. every symbol / file the prose now names still resolves (AST of the real source);
  5. both files are ASCII and LF and still parse.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLASH = ROOT / "tests" / "test_no_console_flash_scheduled_tools.py"
ASYNCIO = ROOT / "tests" / "_asyncio_isolation.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")

# The only position cites allowed in tests/_asyncio_isolation.py: lines inside the
# installed third-party playwright package at the version the docstring names.
_THIRD_PARTY_CITES = {
    "playwright/_impl/_sync_base.py:114",
    "playwright/sync_api/_context_manager.py:86",
    "_connection.py:319",
}

_HOOK_MODULES = (
    "tools/rc_facts.py",
    "tools/precommit_gate.py",
    "tools/pytest_guard.py",
    "tools/edit_lint_check.py",
)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _flat(text: str) -> str:
    return re.sub(r"(?:\n#)?\s+", " ", text)


def _binds_module_level(rel: str, name: str, root: Path = ROOT) -> bool:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == name:
                return True
        elif isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
                return True
    return False


def test_console_flash_file_carries_no_position_cite():
    found = _POSITION_CITE.findall(_text(FLASH))
    assert not found, f"position cites came back in {FLASH.name}: {found}"


def test_asyncio_file_carries_only_the_named_third_party_cites():
    found = set(_POSITION_CITE.findall(_text(ASYNCIO)))
    assert found <= _THIRD_PARTY_CITES, (
        f"a repo position cite came back in {ASYNCIO.name}: "
        f"{sorted(found - _THIRD_PARTY_CITES)}")


def test_position_cite_pattern_matches_the_old_shapes():
    """Positive control: the pattern catches what was there and ignores what is fine."""
    for old in ("(rc_facts.py:92, :110), 3/3 (precommit_gate.py:66, :254, :540)",
                "1/1 (edit_lint_check.py:68), every one of them",
                "(``tests/snapshot_panels/conftest.py:246``)"):
        assert _POSITION_CITE.search(old), old
    for fine in ("the :8888 TFT routes", "x.py::test_a", "02:54 to 20:44"):
        assert not _POSITION_CITE.search(fine), fine


def test_replacement_prose_present():
    flash = _flat(_text(FLASH))
    for s in ("2/2 (tools/rc_facts.py), 3/3 (tools/precommit_gate.py), 1/1",
              "(tools/pytest_guard.py) and 1/1 (tools/edit_lint_check.py)"):
        assert s in flash, s
    asyncio_text = _flat(_text(ASYNCIO))
    for s in ("(``pw_browser`` in ``tests/snapshot_panels/conftest.py``)",
              "line cites into the installed third-party package, true for the "
              "version named above only"):
        assert s in asyncio_text, s


def test_every_named_module_and_symbol_resolves():
    for rel in _HOOK_MODULES:
        assert (ROOT / rel).is_file(), rel
        # tools/pytest_guard.py spawns nothing since 2026-10-09 (the prose says so);
        # every other hook module resolves its spawn sites through this one constant
        if rel != "tools/pytest_guard.py":
            assert _binds_module_level(rel, "_NO_WINDOW"), rel
    assert _binds_module_level("tests/snapshot_panels/conftest.py", "pw_browser")
    # positive control: the resolver is not vacuously true
    assert not _binds_module_level("tools/rc_facts.py", "_NO_SUCH_NAME")


def test_the_flash_prose_names_every_hook_module():
    text = _text(FLASH)
    for rel in _HOOK_MODULES:
        assert rel in text, rel


def test_targets_are_ascii_lf_and_parse():
    for path in (FLASH, ASYNCIO):
        raw = path.read_bytes()
        raw.decode("ascii")
        assert b"\r" not in raw, path.name
        ast.parse(raw.decode("ascii"))
