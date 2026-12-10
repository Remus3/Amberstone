"""s188 C2: the fleet test guard must not fail a suite because a LIVE run of
tools/bot_merge_check.py advanced its watermark mid-suite - and the ignore that
covers it must stay narrow.

Measured s187 (LEDGER 2131): the gated whole dual suite on 790aa1dcc8 ERRORED at
the guard's session teardown on the last test of every xdist worker (gw0-gw3:
test_rebuild_sim_fixtures_stays_deleted, test_mission_control_plan_does_not_ship_
the_defect, test_a_pending_pick_drops_the_previous_match_from_the_main_pane,
test_pgr_build_wpa_and_lane_compare_read_only_honest_text), each with the same
message "changed 1 (ops/loop/control/bot_merge_check.json)". The
ConnectionResetError / CancelledError beside it is captured snapshot-server and
Playwright teardown noise, not the failure. Writer: tools/bot_merge_check.py
write_state() (STATE_REL) - the read-back CLAUDE.md requires after each landing
and at /done, run by s187 C3's pre-push dry run while the suite ran. No test
writes the live path (tests/test_bot_merge_check.py and
tests/test_bot_merge_check_atomic_write_rm258.py use tmp_path). Re-measured s188:
an mtime-only bump of the live watermark during a single-file run reproduces
the teardown ERROR deterministically. RC adds the one file through
tests/_fleet_guard_config.EXTRA_IGNORE (kit v14: install(..., extra_ignore=...),
never a restated IGNORE). Its .jsonl hit log is in the kit IGNORE already.
ASCII only.
"""

from __future__ import annotations

import fnmatch
import importlib.util
import os
import sys
from pathlib import Path

from tests import _fleet_guard_config as cfg

ROOT = Path(__file__).resolve().parents[1]
WATERMARK = "ops/loop/control/bot_merge_check.json"


def _guard():
    cached = sys.modules.get("fleet_test_guard")
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(
        "fleet_test_guard", ROOT / "ops" / "fleet_kit" / "fleet_test_guard.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fleet_test_guard"] = mod
    spec.loader.exec_module(mod)
    return mod


def _ignore():
    """What install() uses: tuple(ignore) + tuple(extra_ignore)."""
    return tuple(_guard().IGNORE) + tuple(cfg.EXTRA_IGNORE)


def _hits(rel: str, globs) -> list:
    return [gl for gl in globs if fnmatch.fnmatchcase(rel.lower(), gl.lower())]


def _put(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("ascii"))
    os.utime(p, ns=(10**18, 10**18))


def _verdict(root: Path, before) -> str:
    g = _guard()
    return g.verdict(*g.compare(before, g.snapshot(root, g.WATCH, _ignore()), g.INFLOW))


def test_the_watermark_path_matches_the_writer():
    spec = importlib.util.spec_from_file_location(
        "_bmc_s188", ROOT / "tools" / "bot_merge_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.STATE_REL.as_posix() == WATERMARK


def test_the_watermark_rides_extra_ignore_not_the_kit():
    assert WATERMARK in cfg.EXTRA_IGNORE
    assert not _hits(WATERMARK, _guard().IGNORE), "the kit default should not cover it"
    assert _hits(WATERMARK, _ignore())


def test_a_live_watermark_advance_mid_suite_does_not_fail_the_guard(tmp_path):
    _put(tmp_path, WATERMARK, '{"clean_through": "a"}\n')
    _put(tmp_path, "ops/loop/control/other.json", "{}\n")
    before = _guard().snapshot(tmp_path, _guard().WATCH, _ignore())
    p = tmp_path / WATERMARK
    p.write_bytes(b'{"clean_through": "bb"}\n')
    os.utime(p, ns=(2 * 10**18, 2 * 10**18))
    assert _verdict(tmp_path, before) == ""


def test_the_ignore_stays_narrow(tmp_path):
    """Siblings of the watermark still trip the guard."""
    for rel in ("ops/loop/control/bot_merge_check.json.bak",
                "ops/loop/control/bot_merge_check_state.json",
                "ops/loop/control/other.json"):
        assert not _hits(rel, _ignore()), rel
    _put(tmp_path, "ops/loop/control/other.json", "{}\n")
    before = _guard().snapshot(tmp_path, _guard().WATCH, _ignore())
    _put(tmp_path, "ops/loop/control/other.json", '{"x": 1}\n')
    assert "other.json" in _verdict(tmp_path, before)
