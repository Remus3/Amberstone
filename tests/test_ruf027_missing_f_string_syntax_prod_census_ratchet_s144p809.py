"""S144-P-809 - ruff RUF027 (a plain string that reads like an f-string, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select RUF027`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
2 findings in 2 files, one each, and the rule had no ratchet. The rule is preview-only: the stable rule set reports
nothing, so this is the only place the two sites are watched. Ruff anchors a finding on the string literal itself. Both
are deliberate plain strings, not forgotten ``f`` prefixes:

- ``core/event_callouts.py``: the ``" ({el})"`` argument of ``str.replace``. The line template is a ``str.format``
  template, and when the element is unknown the parenthetical is cut out by literal text, so an f-string would be a bug
  (it would substitute the local ``el`` instead of matching the placeholder).
- ``tools/gen_state_schema.py``: a JSDoc line in the generated JS header, ``@import {StateResponse}``. The braces are
  JavaScript syntax and ``StateResponse`` is no Python name in scope; an f-string would raise.

The sites are counted, not rewritten. Real defects of this class (a string that should have been an f-string) are what the
ratchet is for: a NEW finding is either a forgotten ``f`` prefix (fix it) or another deliberate literal (add a row here on
purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_pinned_deliberate_literal`` reads each finding's string node by position and pins its parent
  (a ``.replace`` call argument, a list element) and the placeholder text, so a site cannot change kind under a count that
  happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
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

_RULES = "RUF027"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "core/event_callouts.py": 1,
    "tools/gen_state_schema.py": 1,
}

# repo-relative file -> (parent node kind, the placeholder text the literal carries).
_SITES = {
    "core/event_callouts.py": ("Call.replace", "{el}"),
    "tools/gen_state_schema.py": ("List", "{StateResponse}"),
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--preview", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULES, *args],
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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _site(source: str, row: int, col: int) -> tuple[str, str]:
    """(parent kind, literal text) of the string constant that sits at a finding position."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = [n for n in ast.walk(tree)
             if isinstance(n, ast.Constant) and isinstance(n.value, str) and (n.lineno, n.col_offset) == (row, col)]
    assert len(found) == 1, f"row {row}: expected exactly one string literal at the finding, got {len(found)}"
    lit = found[0]
    parent = parents[lit]
    if isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute):
        kind = f"Call.{parent.func.attr}"
    else:
        kind = type(parent).__name__
    return kind, lit.value


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production RUF027 census moved: a new finding is a forgotten f prefix (fix it) or another deliberate literal "
        f"(add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 2
    assert len(_CENSUS) == 2
    assert sorted(set(_CENSUS.values())) == [1]
    assert set(_SITES) == set(_CENSUS)
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"


def test_every_site_is_the_pinned_deliberate_literal():
    """Each finding is a plain string whose parent and placeholder text match the row it was pinned as."""
    checked = 0
    for rel, row, col in _prod_findings():
        kind, text = _site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        want_kind, want_placeholder = _SITES[rel]
        assert kind == want_kind, f"{rel}:{row} parent moved: {kind}"
        assert want_placeholder in text, f"{rel}:{row} literal no longer carries {want_placeholder}: {text!r}"
        assert re.search(r"\{[^{}]+\}", text), f"{rel}:{row} literal has no brace placeholder"
        checked += 1
    assert checked == 2


def test_probe_flags_a_plain_placeholder_string_but_not_an_fstring_or_an_unbound_name():
    """Positive control: the rule sees a plain string naming a bound local, and skips an f-string and an unbound name."""
    src = (
        "def f(name):\n"
        "    a = 'hi {name}'\n"
        "    b = f'hi {name}'\n"
        "    c = 'hi {other}'\n"
        "    d = 'plain'\n"
        "    return a, b, c, d\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [row for row, _ in found] == [2]
    assert _site(src, *found[0]) == ("Assign", "hi {name}")
