"""S144-P-805 - ruff PLC2801 (an unnecessary dunder call) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select PLC2801`` (the rule is
preview-only, so ``--preview`` is required) over every tracked ``.py`` that is not test code (a ``tests/`` or
``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 41 findings in 14 files (re-pinned at the s180 repo landing), and the
rule had no ratchet. Every one is an UNBOUND call on a builtin type, ``<type>.__dunder__(value)``, never
``value.__dunder__()``: 21 on ``str``, 5 on ``float``, 4 on ``int``, three on ``list`` and one on ``tuple``, two on a
local ``base`` bound to ``list`` / ``tuple`` (``core/replay_narrative_shadow.py``, ``core/build_planner_legality.py``) and
four ``object.__setattr__``. The 36 non-``object`` sites are the hostile-input
idiom: a ``str`` / ``int`` / ``float`` SUBCLASS can override ``__str__`` / ``__len__`` / ``__float__``, so the builtin's
own slot is called unbound to get an exact value that no override can redirect (``core/vision_fusion.py``,
``core/mayhem_detect.py``, ``core/minimap_presence.py``, ``core/queue_modes.py``, ``core/ds_champion_fight_length.py``,
``agents/daemon_slayer/cc_pairing.py`` each say so in a docstring or comment). The other four are
``object.__setattr__`` writes that bypass a class's own ``__setattr__`` (two in the frozen ``core/game_snapshot.py``, two
in ``agents/daemon_slayer/data_loader.py``). Rewriting any of them to ``str(x)`` / ``len(x)`` / ``setattr`` would hand the
call back to the subclass override, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW unbound dunder call is a new finding: justify it in a
  comment and add a row here on purpose, or use the plain builtin.
- ``test_every_site_is_an_unbound_builtin_dunder_call`` reads each finding's call by position, requires the receiver to
  be a bare builtin type name and pins the per-type and per-dunder splits, so a site cannot change kind under a count
  that happens to stay level (an instance call ``x.__str__()`` would fail it).

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import ast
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

_RULES = "PLC2801"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = frozenset({"core/game_snapshot.py"})
_BUILTIN_RECEIVERS = frozenset({"str", "int", "float", "object", "list", "tuple", "base"})

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/cc_pairing.py": 1,
    "agents/daemon_slayer/data_loader.py": 2,
    "agents/daemon_slayer/focus_board.py": 1,
    "core/aram_coach_shadow.py": 8,
    "core/build_planner_legality.py": 4,
    "core/cc_threat.py": 2,
    "core/champion_info_overrides.py": 1,
    "core/ds_champion_fight_length.py": 1,
    "core/game_snapshot.py": 2,
    "core/mayhem_detect.py": 2,
    "core/minimap_presence.py": 2,
    "core/queue_modes.py": 2,
    "core/replay_narrative_shadow.py": 5,
    "core/vision_fusion.py": 8,
    "dashboard/routes_personal_build.py": 1,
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
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 1-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"]))
    return sorted(out)


def _call(rel: str, row: int, col: int) -> ast.Call:
    """The one dunder-attribute ``Call`` that starts at a finding position (a chained call shares its start)."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    found = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and n.lineno == row and n.col_offset + 1 == col
             and isinstance(n.func, ast.Attribute) and n.func.attr.startswith("__") and n.func.attr.endswith("__")]
    assert len(found) == 1, f"{rel}:{row}:{col} expected exactly one call at the finding, got {len(found)}"
    return found[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLC2801 census moved: a new unbound dunder call is a real finding (justify it, or add a row "
        f"here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 42
    assert len(_CENSUS) == 15
    assert max(_CENSUS.values()) == 8
    assert _CENSUS["core/vision_fusion.py"] == 8
    assert sum(n for rel, n in _CENSUS.items() if rel in _RESERVED) == 2
    assert not [rel for rel in _CENSUS if rel.startswith("tools/")]


def test_every_site_is_an_unbound_builtin_dunder_call():
    """Each finding is ``<builtin type>.__dunder__(value, ...)``; the per-type and per-dunder splits are exact."""
    receivers: Counter = Counter()
    dunders: Counter = Counter()
    checked = 0
    for rel, row, col in _prod_findings():
        call = _call(rel, row, col)
        func = call.func
        assert isinstance(func, ast.Attribute), f"{rel}:{row} is not an attribute call"
        assert func.attr.startswith("__") and func.attr.endswith("__"), f"{rel}:{row} is not a dunder: {func.attr}"
        assert isinstance(func.value, ast.Name), f"{rel}:{row} the receiver is not a bare name"
        assert func.value.id in _BUILTIN_RECEIVERS, f"{rel}:{row} the receiver is {func.value.id}, not a builtin type"
        assert call.args, f"{rel}:{row} passes no value to the unbound call"
        receivers[func.value.id] += 1
        dunders[func.attr] += 1
        checked += 1
    assert checked == 42
    assert dict(receivers) == {"str": 22, "int": 5, "float": 5, "object": 4, "list": 3, "tuple": 1, "base": 2}, f"the receiver split moved: {dict(receivers)}"
    assert dict(dunders) == {
        "__str__": 19, "__setattr__": 4, "__len__": 3, "__int__": 2, "__float__": 5, "__gt__": 1,
        "__iter__": 6, "__repr__": 1, "__pos__": 1,
    }, f"the dunder split moved: {dict(dunders)}"


def test_probe_is_live():
    """The isolated preview run reports an unbound and an instance dunder call, not the plain builtin."""
    nl = chr(10)
    unbound = nl.join(("def f(x):", "    return str.__str__(x)", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=unbound)] == ["PLC2801"]
    instance = nl.join(("def f(x):", "    return x.__str__()", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=instance)] == ["PLC2801"]
    plain = nl.join(("def f(x):", "    return str(x)", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=plain) == []
