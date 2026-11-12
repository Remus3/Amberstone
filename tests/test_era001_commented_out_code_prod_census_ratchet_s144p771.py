"""S144-P-771 - ruff ERA001 (commented-out code) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select ERA001`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 94 sites
in 53 files, and the rule had no ratchet. Every site is a full-line ``#`` comment that the rule's heuristic reads as a
statement. The sites are counted, not deleted: a sample of every fourth site (24 lines read) is a schema line
(``_TABLE[champion_id][spell_key] = ...``), a quoted wiki or UI string, a cache-key shape, a wiki template row, or a
record of a removed table row, and two or three disabled statements, so the heuristic mostly flags documentation and
cannot tell it from dead code. Removing a commented-out line that WAS dead code is a per-site decision with a
prove-it-dead bar, so it stays out of a bulk slice.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW commented-out statement is a new finding: delete it (git
  keeps the history), reword the comment so it reads as prose, or add a row here on purpose.
- ``test_every_site_is_a_full_line_comment`` reads each finding's first source line and pins its shape (the stripped
  line starts with ``#``), so a site cannot drift into some other kind of finding under a count that stays level.

Test code is not pinned. The run uses NO config (``--isolated``).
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

_RULE = "ERA001"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 1,
    "agents/_supervisor_http.py": 1,
    "agents/daemon_slayer/_ability_amp_overrides.py": 2,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 14,
    "agents/daemon_slayer/_effects_data.py": 3,
    "agents/daemon_slayer/_per_spell_cc.py": 2,
    "agents/daemon_slayer/ability_dps.py": 1,
    "agents/daemon_slayer/ability_hps.py": 2,
    "agents/daemon_slayer/recharge_ledger.py": 1,
    "agents/daemon_slayer/server.py": 1,
    "agents/daemon_slayer/stats.py": 1,
    "coach_integration/_coach.py": 1,
    "coach_integration/_profiles.py": 3,
    "coach_integration/archetype_dispatch.py": 2,
    "coaches/_base_coach.py": 1,
    "coaches/adaptation_hint_temporal.py": 1,
    "coaches/aram_coach.py": 2,
    "core/aftergame_summary.py": 1,
    "core/archetype_mismatch.py": 2,
    "core/build_order.py": 8,
    "core/daemon_slayer_resolver.py": 1,
    "core/match_metrics.py": 1,
    "core/metrics_cache.py": 1,
    "core/smoothed_rates_101qq.py": 1,
    "core/vision_routing.py": 1,
    "core/vision_tesseract.py": 1,
    "core/ward_producer.py": 1,
    "dashboard/_handler.py": 1,
    "dashboard/_liveclient.py": 1,
    "dashboard/routes_coach.py": 2,
    "dashboard/routes_item_wpa.py": 1,
    "dashboard/routes_loadout.py": 2,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_personal_context.py": 1,
    "dashboard/routes_personal_vs.py": 1,
    "dashboard/routes_post_game_wpa.py": 1,
    "dashboard/routes_replay_events.py": 1,
    "dashboard/routes_rune_wpa.py": 1,
    "dashboard/routes_skill_wpa.py": 1,
    "dashboard/routes_state.py": 2,
    "dashboard/routes_summspell_wpa.py": 1,
    "item_advisor.py": 2,
    "lcu/lcu_rune_writer.py": 4,
    "ops/launcher/first_run.py": 1,
    "scripts/champion_drift_alerts.py": 1,
    "tft/tft_data.py": 1,
    "tft/tft_vision_reader.py": 1,
    "tools/ds_feed_index.py": 2,
    "tools/ds_parity_map.py": 2,
    "tools/hz_shadow_arena_contamination.py": 1,
    "tools/overlay_legibility_preview.py": 1,
    "tools/progress_watch.py": 1,
    "tools/stop_claim_gate.py": 3,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULE, *args],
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


def _prod_findings() -> list[tuple[str, int]]:
    """(file, 1-based first row) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"]))
    return sorted(out)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production ERA001 census moved: a new commented-out statement is a real finding (delete it, reword it as "
        f"prose, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 94
    assert len(_CENSUS) == 53


def test_every_site_is_a_full_line_comment():
    """Each finding starts on a line whose first non-blank character is the comment marker."""
    checked = 0
    cache: dict[str, list[str]] = {}
    for rel, row in _prod_findings():
        lines = cache.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        assert lines[row - 1].lstrip().startswith("#"), f"{rel}:{row} is not a full-line comment"
        checked += 1
    assert checked == 94


def test_probe_is_live():
    """The isolated run reports a commented-out statement, not prose, and ignores code held in a string."""
    nl = chr(10)
    dead = nl.join(("x = 1", "# y = compute(x, 2)", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=dead)] == ["ERA001"]
    prose = nl.join(("x = 1", "# the value is rounded up before it is stored", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=prose) == []
    in_string = nl.join(('SAMPLE = "# y = compute(x, 2)"', ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=in_string) == []
