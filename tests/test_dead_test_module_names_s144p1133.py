"""Top-level names no test read are gone from their test modules (S144-P-1133).

A per-file scan (every top-level assignment in a test module whose name
occurs once in that file, as a whole token) named nine. No other tracked
file imports from these modules, so each was its own only reader:

- tests/snapshot_panels/test_replay_filter_hit_targets.py ``_LABEL_RECTS`` /
  ``_STABLE_FRAMES``: the label-geometry probes of the webfont-swap test,
  which 91731ea8d7 (RM-2182: no webfont, no swap) retired and left both
  behind.
- tests/snapshot_panels/test_item_tooltip_keyboard.py ``TIP``: every probe
  names ``#rc-item-tip`` inside its own JS string; the constant was never
  read in any commit of the file.
- tests/test_live_benchmark_band_robustness.py ``ALLOWED_BANDS``: never read;
  the band assertions use ``BUCKETS``.
- tests/test_replay_coach_true_audit_s144.py ``_COLS_EV``: never read; the
  ``_db`` helper builds the events table from its own column list.
- tests/test_routes_spike_curve.py ``LUX`` / ``SORAKA``: champion ids no
  team or request ever used.
- tests/test_daemon_slayer_resolver_true_audit_s144.py ``RIFTMAKER``: an
  item fixture no test wrote; ``HEARTSTEEL`` is the one the tests use.
- tests/test_gated_g418_jhin_lethality.py ``LIVE_LETH``: never read; the
  verdict tests use ``LETH`` and ``LIVE``.

The pin parses each module (no import, so no side effects) and checks that
each dead name is no longer bound at top level and is no longer a whole
token anywhere in its file, while the names the tests do read stay bound.
"""
from __future__ import annotations

import ast
import re

from tests._repo_walk import REPO_ROOT

# module -> (dead names, names that must stay bound at top level)
_CASES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "tests/snapshot_panels/test_replay_filter_hit_targets.py": (
        ("_LABEL_RECTS", "_STABLE_FRAMES"), ("_IDS", "_click_each_label_corner"),
    ),
    "tests/snapshot_panels/test_item_tooltip_keyboard.py": (("TIP",), ("LIVE", "ICON")),
    "tests/test_live_benchmark_band_robustness.py": (("ALLOWED_BANDS",), ("BUCKETS",)),
    "tests/test_replay_coach_true_audit_s144.py": (("_COLS_EV",), ("_db",)),
    "tests/test_routes_spike_curve.py": (("LUX", "SORAKA"), ("CARRY_TEAM", "TANK_TEAM")),
    "tests/test_daemon_slayer_resolver_true_audit_s144.py": (("RIFTMAKER",), ("HEARTSTEEL",)),
    "tests/test_gated_g418_jhin_lethality.py": (("LIVE_LETH",), ("LETH", "LIVE")),
}


def _top_level_names(src: str) -> set[str]:
    names: set[str] = set()
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


def _token_count(name: str, src: str) -> int:
    return len(re.findall(rf"(?<![A-Za-z0-9_]){name}(?![A-Za-z0-9_])", src))


def _src(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def test_dead_names_are_not_bound():
    for rel, (dead, _keep) in _CASES.items():
        bound = _top_level_names(_src(rel))
        assert not (set(dead) & bound), (rel, sorted(set(dead) & bound))


def test_dead_names_are_not_named_in_their_file():
    offenders = [f"{rel}: {n}" for rel, (dead, _keep) in _CASES.items()
                 for n in dead if _token_count(n, _src(rel))]
    assert not offenders, offenders


def test_the_names_the_tests_read_stay():
    for rel, (_dead, keep) in _CASES.items():
        src = _src(rel)
        bound = _top_level_names(src)
        assert set(keep) <= bound, (rel, sorted(set(keep) - bound))
        # Each kept name is read, not only bound: at least one more occurrence.
        unread = [n for n in keep if _token_count(n, src) < 2]
        assert not unread, (rel, unread)


def test_the_scan_sees_a_dead_name():
    """Positive control: the same reading flags a bound, once-named name."""
    src = "LIVE = 1\nTIP = 2\nprint(LIVE)\n"
    assert "TIP" in _top_level_names(src)
    assert _token_count("TIP", src) == 1
    assert _token_count("TIP", "x = TIPS + _TIP + TIP_X\n") == 0
