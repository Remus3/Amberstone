"""S144-P-747 - ruff EM103, N803 and A002 in TEST code: EM103 / N803 held at zero, A002 pinned as an exact census.

Production code is not in scope here (``core/zoi_influence.py`` and ``dashboard/routes_ds_skill_order.py`` carry
mathematical ``T`` / ``L`` argument names and ``tools/hotkey_listener.py`` the Win32 hook-proc names ``nCode`` /
``wParam`` / ``lParam``; those are other slices). Test code carried:

- EM103 x1: ``tests/_subtest_channel_guard.py`` raised ``TypeError("...".format(...))`` directly; the message is now
  built into a name first.
- N803 x3 in two files: ``_oklch_to_rgb(L, C, h)`` (``test_data_viz_tier_y07``; now ``lightness`` / ``chroma`` / ``h``)
  and ``_armor_effect(ItemEffect, kw)`` (``test_math_core_golden``; now ``item_effect_cls``). Both helpers are private
  with a single positional caller each, so the rename changes no behaviour.
- A002 x2 (``globals`` / ``locals``) in ``test_pickban_advisory_import_visible_rm299c``: a fake ``__import__`` whose
  arguments the import machinery passes positionally, and which forwards them positionally; renamed ``globals_`` /
  ``locals_``.
- A002 x5 (``input``): fake ``Popen.communicate(self, input=None, timeout=None)`` stand-ins. The name mirrors the real
  signature (a caller may pass ``input=`` by keyword), so renaming would make the fake diverge from what it stands
  in for. Those five sites (plus one ``format`` argument of a PIL ``Image.save`` stand-in in
  ``test_pseudo_screen_overlay_s144t440``, added at the s180 repo landing) are COUNTED, not rewritten, in ``_A002_CENSUS`` (the S144-P-745 LOG001 precedent); a sixth
  one anywhere fails the census, and so does one fewer until the census is moved down.

Scope: tracked ``.py`` files under ``tests/`` or any ``*/tests/`` directory, minus the vendored ``ops/fleet_kit``,
the ``agents/agent3_testing/suite`` suite and ``tests/test_launcher_*`` (the main session owns the launcher tests; their
own ``quit`` / SystemRoot findings are not this ratchet's). The run uses NO config (``--isolated``) so a per-file-ignore
cannot hide a finding.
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

_OUT_OF_SCOPE = ("agents/agent3_testing/suite/", "ops/fleet_kit/", "tests/test_launcher_")

# The exact A002 census: each file defines a fake Popen.communicate whose ``input`` parameter mirrors the real one.
_A002_CENSUS = {
    "tests/test_fleet_route.py": 1,
    "tests/test_headless_route_spawn_paths.py": 1,
    "tests/test_kit_v10_spawn_routes.py": 1,
    "tests/test_loop_executor.py": 2,
    "tests/test_pseudo_screen_overlay_s144t440.py": 1,
}

# The one census file whose A002 site is not a communicate fake: a stand-in for ``PIL.Image.Image.save`` whose
# ``format`` parameter mirrors the real signature (re-pinned at the s180 repo landing).
_A002_OTHER_MIRRORS = {
    "tests/test_pseudo_screen_overlay_s144t440.py": "def torn_save(self, fp, format=None, **kw):",
}


def _ruff(select: str, args: list[str], stdin: str | None = None) -> list[dict]:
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


def _is_test_code(rel: str) -> bool:
    return (rel.startswith("tests/") or "/tests/" in rel) and not rel.startswith(_OUT_OF_SCOPE)


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_test_code(t)}
    assert len(held) > 500, "the tracked-file walk returned almost nothing for test code"
    return held


def _findings(select: str) -> list[tuple[str, int, str]]:
    held = _held()
    return sorted(
        (rel, d["location"]["row"], d["code"])
        for d in _ruff(select, ["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    )


def test_em103_and_n803_are_zero_in_test_code():
    found = _findings("EM103,N803")
    assert not found, f"EM103 / N803 sites in test code (assign the message first / lowercase the argument): {found}"


def test_a002_census_is_exact():
    counts = Counter(rel for rel, _row, _code in _findings("A002"))
    assert dict(counts) == _A002_CENSUS, (
        "A002 (argument shadows a builtin) census in test code moved; rename the new argument, or if it mirrors a "
        f"real signature add it to _A002_CENSUS: {dict(counts)}"
    )


def test_census_files_are_tracked_and_define_a_communicate_fake():
    held = _held()
    for rel in _A002_CENSUS:
        assert rel in held, rel
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        needle = _A002_OTHER_MIRRORS.get(rel, "def communicate(self, input=None, timeout=None):")
        assert needle in src, rel
    assert sum(_A002_CENSUS.values()) == 6


def test_probe_is_live():
    """The isolated run reports each shape the ratchet is about, so an empty tree result is a real scan."""
    em = "def f(x):\n    raise ValueError('a {}'.format(x))\n"
    assert {d["code"] for d in _ruff("EM103", ["--stdin-filename", "probe_mod.py", "-"], stdin=em)} == {"EM103"}
    n8 = "def f(T):\n    return T\n"
    assert {d["code"] for d in _ruff("N803", ["--stdin-filename", "probe_mod.py", "-"], stdin=n8)} == {"N803"}
    a0 = "def f(input=None):\n    return input\n"
    assert {d["code"] for d in _ruff("A002", ["--stdin-filename", "probe_mod.py", "-"], stdin=a0)} == {"A002"}


def test_renamed_helpers_keep_their_callers():
    """The renamed private helpers still have exactly the positional caller they had (no keyword caller broke)."""
    viz = (REPO_ROOT / "tests/test_data_viz_tier_y07.py").read_text(encoding="utf-8")
    assert "def _oklch_to_rgb(lightness: float, chroma: float, h: float)" in viz
    assert "_oklch_to_rgb(*(float(x) for x in om.groups()))" in viz
    gold = (REPO_ROOT / "tests/test_math_core_golden.py").read_text(encoding="utf-8")
    assert "def _armor_effect(item_effect_cls, kw):" in gold
    assert "_armor_effect(ItemEffect, case.get(" in gold
    imp = (REPO_ROOT / "tests/test_pickban_advisory_import_visible_rm299c.py").read_text(encoding="utf-8")
    assert "def fake(name, globals_=None, locals_=None, fromlist=(), level=0):" in imp
    assert "_real_import(name, globals_, locals_, fromlist, level)" in imp
