"""S144-P-810 - ruff B903 (a class that is only an __init__ copying its arguments, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select B903`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
4 findings in 4 files, one each, and the rule had no ratchet. The rule is preview-only: the stable rule set reports
nothing, so this is the only place the four sites are watched. Ruff anchors a finding on the ``class`` keyword. Every
site is the same shape, a small result record with ``__slots__`` and an ``__init__`` that does nothing but copy each
argument onto ``self``:

- ``core/lcu_events.py`` ``_Entry`` (3 slots): one registered subscription callback.
- ``core/riot_api.py`` ``_HttpResp`` (3 slots): the status, body and headers of one HTTP GET.
- ``core/sr_aram_worker.py`` ``WorkerResult`` (6 slots): one SR / ARAM poll result queued to the coach.
- ``core/tft_worker.py`` ``TftWorkerResult`` (4 slots): one TFT poll result queued to the coach.

They are hand-written slot records, and ``@dataclass(slots=True)`` needs Python 3.10 while the target version here is
py39, so the rule's dataclass suggestion is not a drop-in. The sites are counted, not rewritten (converting four working
result records is churn with regression risk). A NEW finding is either a class that
should be a dataclass or namedtuple (convert it) or another deliberate slot record (add a row here on purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_pure_slot_record`` reads each finding's class by position and pins its name, that it has no
  base and no method but ``__init__``, that ``__slots__`` is a tuple of strings, and that the ``__init__`` body is only
  ``self.<slot> = <parameter>`` copies covering exactly the slot set, so a site cannot grow behaviour under a count
  that happens to stay level.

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

_RULES = "B903"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "core/lcu_events.py": 1,
    "core/riot_api.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/tft_worker.py": 1,
}

# repo-relative file -> (class name, the exact slot set).
_SITES = {
    "core/lcu_events.py": ("_Entry", {"callback", "generation", "prefix"}),
    "core/riot_api.py": ("_HttpResp", {"body", "headers", "status"}),
    "core/sr_aram_worker.py": (
        "WorkerResult", {"canon_mode", "end_signal", "is_first", "last_success", "pulse_ts", "state"},
    ),
    "core/tft_worker.py": ("TftWorkerResult", {"end_signal", "last_success", "pulse_ts", "state"}),
}


def _ruff(args: list[str], stdin: str | None = None, preview: bool = True) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
    if preview:
        cmd.insert(5, "--preview")
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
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


def _site(source: str, row: int, col: int) -> tuple[str, set[str]]:
    """(class name, slot set) of the pure slot record at a finding position; asserts the whole shape on the way."""
    tree = ast.parse(source)
    found = [n for n in ast.walk(tree)
             if isinstance(n, ast.ClassDef) and (n.lineno, n.col_offset) == (row, col)]
    assert len(found) == 1, f"row {row}: expected exactly one class at the finding, got {len(found)}"
    cls = found[0]
    assert not cls.bases and not cls.keywords and not cls.decorator_list, f"{cls.name}: has a base or decorator"
    body = [n for n in cls.body
            if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str))]
    methods = [n for n in body if isinstance(n, ast.FunctionDef)]
    assert [m.name for m in methods] == ["__init__"], f"{cls.name}: methods are {[m.name for m in methods]}"
    slots_nodes = [n for n in body if isinstance(n, ast.Assign) and [t.id for t in n.targets
                                                                      if isinstance(t, ast.Name)] == ["__slots__"]]
    assert len(slots_nodes) == 1 and len(body) == 2, f"{cls.name}: body is not __slots__ plus __init__"
    assert isinstance(slots_nodes[0].value, ast.Tuple), f"{cls.name}: __slots__ is not a tuple"
    slots = {e.value for e in slots_nodes[0].value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    assert len(slots) == len(slots_nodes[0].value.elts), f"{cls.name}: __slots__ holds a non-string or a duplicate"
    init = methods[0]
    params = {a.arg for a in init.args.args[1:]}
    copied = set()
    for stmt in init.body:
        assert isinstance(stmt, ast.Assign) and len(stmt.targets) == 1, f"{cls.name}: __init__ does more than copy"
        target, value = stmt.targets[0], stmt.value
        assert (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                and target.value.id == "self"), f"{cls.name}: __init__ target is not self.<name>"
        assert isinstance(value, ast.Name) and value.id == target.attr and value.id in params, (
            f"{cls.name}: __init__ copies something other than the parameter of the same name"
        )
        copied.add(target.attr)
    assert copied == slots == params, f"{cls.name}: slots {slots}, copied {copied}, parameters {params} differ"
    return cls.name, slots


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production B903 census moved: a new finding is a class that should be a dataclass or namedtuple (convert it) "
        f"or another deliberate slot record (add a row here on purpose), a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 4
    assert len(_CENSUS) == 4
    assert sorted(set(_CENSUS.values())) == [1]
    assert set(_SITES) == set(_CENSUS)
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"


def test_every_site_is_a_pure_slot_record():
    """Each finding is a base-less class of __slots__ plus an __init__ that only copies its parameters."""
    checked = 0
    for rel, row, col in _prod_findings():
        name, slots = _site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        want_name, want_slots = _SITES[rel]
        assert name == want_name, f"{rel}:{row} class moved: {name}"
        assert slots == want_slots, f"{rel}:{row} slot set moved: {sorted(slots)}"
        checked += 1
    assert checked == 4


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(["core/lcu_events.py", "core/riot_api.py", "core/sr_aram_worker.py", "core/tft_worker.py"],
                 preview=False) == []


def test_probe_flags_a_pure_copy_class_but_not_an_untyped_one_or_one_with_a_base_a_method_or_a_computed_field():
    """Positive control: the rule sees an __init__ that only copies its annotated arguments, and skips the near misses
    (it needs every parameter annotated, which every pinned site has)."""
    src = (
        "class Pure:\n"
        "    def __init__(self, a: int, b: str) -> None:\n"
        "        self.a = a\n"
        "        self.b = b\n"
        "\n"
        "\n"
        "class Untyped:\n"
        "    def __init__(self, a, b):\n"
        "        self.a = a\n"
        "        self.b = b\n"
        "\n"
        "\n"
        "class Based(Exception):\n"
        "    def __init__(self, a: int) -> None:\n"
        "        self.a = a\n"
        "\n"
        "\n"
        "class Computed:\n"
        "    def __init__(self, a: int) -> None:\n"
        "        self.a = a + 1\n"
        "\n"
        "\n"
        "class WithMethod:\n"
        "    def __init__(self, a: int) -> None:\n"
        "        self.a = a\n"
        "\n"
        "    def go(self):\n"
        "        return self.a\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [row for row, _ in found] == [1]
    with pytest.raises(AssertionError):
        _site(src, *found[0])  # no __slots__, so it is not a pinned slot record: the shape check is strict
