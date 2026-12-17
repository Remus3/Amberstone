"""S144-P-763 - ruff S310 (urllib open with a URL whose scheme is not proven) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select S310`` over every tracked ``.py`` that is not
test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 130 sites in
76 files, and the rule had no ratchet. S310 fires on ``urllib.request.urlopen`` / ``urllib.request.Request`` whose URL
argument is not a literal ``http://`` or ``https://`` string, because ``urllib`` also opens ``file:`` and ``ftp:``.
Every site's URL (breakdown as first pinned, before the s180 repo-landing re-pin to 130 sites) is a name (106), an f-string that starts with a variable (21), a call (3), a ``+`` concatenation
(3) or a subscript (1) - the sites build a URL from a host, a port or a route at run time - so the sites are counted, not rewritten: an all-literal URL is not reported by
the rule at all, and the shared client ``lib/http/client.py`` refuses a non-http scheme before it reaches urllib
(``tests/test_http_client_target_bypass_lane8_cycle27.py``).

- The callee is always ``urlopen`` (65) or ``Request`` (65): ``test_callee_vocabulary_is_closed`` pins it, so a third
  urllib entry point (``urlretrieve``, an opener's ``open``) is a new finding.
- No site passes a constant first argument, and no literal prefix of a site's URL names a scheme other than http or
  https (``test_no_site_names_a_non_http_scheme_literal``; a name, call or subscript has no literal prefix to read, so
  only the f-string and ``+`` shapes are prefix-checked): a literal ``file:`` / ``ftp:`` / ``data:`` URL in one of
  these calls is a defect, not a census row.

Test code is not pinned. Each census row is exact: a count that moves, a file that stops being tracked, or a file that
goes clean fails the test, so the table never carries a dead or stale row. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 126 findings in 74 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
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

_RULE = "S310"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_http.py": 2,
    "coaches/_base_coach.py": 1,
    "coaches/sr_draft_profile.py": 3,
    "core/augment_external_source.py": 1,
    "core/daemon_slayer_client.py": 1,
    "core/live_session_recorder.py": 1,
    "core/liveclient_cache.py": 1,
    "core/moon_proxy.py": 8,
    "core/rank_tier_source.py": 1,
    "core/replay_camera.py": 2,
    "core/replay_seek.py": 4,
    "core/riot_api.py": 2,
    "core/sgp_client.py": 1,
    "core/synergy_external_source.py": 1,
    "dashboard/_handler.py": 2,
    "dashboard/_liveclient.py": 1,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_loadout.py": 1,
    "dashboard/routes_sr_draft.py": 1,
    "dashboard/routes_state.py": 1,
    "game_reader/poller.py": 5,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_postgame_collector.py": 2,
    "lcu/lcu_pregame.py": 2,
    "lib/http/client.py": 1,
    "modes/shared_vision.py": 2,
    "ops/launcher/updater.py": 1,
    "scripts/audit_ddragon_items.py": 1,
    "scripts/cache_ddragon_assets.py": 1,
    "scripts/data_pipeline.py": 2,
    "scripts/discover_champion_codes.py": 1,
    "scripts/fetch_cdragon_pbe.py": 1,
    "scripts/fetch_cdragon_tft.py": 1,
    "scripts/fetch_external_tft_meta.py": 2,
    "scripts/rewind_scraper.py": 1,
    "scripts/team_planner_sync.py": 1,
    "tft/assets/icon_cache.py": 1,
    "tft/tft_standalone.py": 1,
    "tft/tft_state_reader.py": 1,
    "tools/calibrate_vision.py": 1,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 1,
    "tools/daemon_slayer_cdragon_spell_extract.py": 1,
    "tools/daemon_slayer_extract.py": 2,
    "tools/daemon_slayer_wiki_ability_extract.py": 1,
    "tools/daemon_slayer_wiki_stats_extract.py": 1,
    "tools/ddragon_mirror_refresh.py": 1,
    "tools/ds_feed_watch.py": 1,
    "tools/ds_onhit_ap_prefilter.py": 2,
    "tools/ds_parity_run.py": 3,
    "tools/ds_windup_offset_compare.py": 1,
    "tools/gated_frame_readback.py": 1,
    "tools/gated_g238_top_pick_flip.py": 1,
    "tools/gated_g313_mayhem_aug.py": 2,
    "tools/gated_g314_tower_input.py": 2,
    "tools/gated_g506_debounce_lag.py": 1,
    "tools/gated_g704_st_census.py": 1,
    "tools/gated_live_probe.py": 2,
    "tools/gated_lx01_draft_check.py": 1,
    "tools/gated_tls_2999_probe.py": 2,
    "tools/gated_vision_pillow.py": 1,
    "tools/hotkey_listener.py": 5,
    "tools/keybind_listener.py": 1,
    "tools/lcu_agent.py": 9,
    "tools/liveclient_relay.py": 2,
    "tools/match_monitor.py": 2,
    "tools/phase_watcher.py": 2,
    "tools/rc_facts.py": 2,
    "tools/recover_match_via_match_v5.py": 2,
    "tools/rofl_archiver.py": 2,
    "tools/screen_agent.py": 2,
    "tools/shadow_archive_split.py": 1,
    "tools/upstream_drift_check.py": 1,
    "vision_server/_relay.py": 1,
}

_CALLEES = {"urlopen": 63, "Request": 63}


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
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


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


def _call_at(rel: str, row: int, col: int) -> ast.Call:
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and (n.lineno, n.col_offset) == (row, col)]
    assert calls, f"{rel}:{row} no call node at the finding position"
    return calls[0]


def _callee(call: ast.Call) -> str:
    fn = call.func
    return fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "?")


def _url_arg(call: ast.Call):
    if call.args:
        return call.args[0]
    for kw in call.keywords:
        if kw.arg in ("url", "fullurl"):
            return kw.value
    return None


def _literal_prefix(node) -> str | None:
    """The constant text a URL expression starts with, or None when it starts with a run-time value."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        first = node.values[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _literal_prefix(node.left)
    return None


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production S310 census moved: a new urllib open is a real finding (justify it, or add a row here), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 126
    assert len(_CENSUS) == 74
    assert sum(_CALLEES.values()) == 126


def test_callee_vocabulary_is_closed():
    names = Counter(_callee(_call_at(*site)) for site in _prod_findings())
    assert dict(names) == _CALLEES


def test_no_site_names_a_non_http_scheme_literal():
    """No site passes a constant URL, and a literal URL prefix never names a scheme other than http or https."""
    checked = 0
    for rel, row, col in _prod_findings():
        arg = _url_arg(_call_at(rel, row, col))
        assert arg is not None, f"{rel}:{row} the URL argument was not found"
        assert not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)), (
            f"{rel}:{row} passes a constant URL string to an S310 site"
        )
        prefix = _literal_prefix(arg)
        if prefix is not None:
            assert prefix.lower().startswith(("http://", "https://")), (
                f"{rel}:{row} the literal URL prefix {prefix[:12]!r} is not http / https"
            )
        checked += 1
    assert checked == 126


def test_probe_is_live():
    """The isolated run reports the shape the ratchet is about, and not the all-literal https one."""
    bad = chr(10).join(("import urllib.request", "urllib.request.urlopen(url, timeout=5)", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)] == ["S310"]
    req = chr(10).join(("import urllib.request", "urllib.request.Request(url)", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=req)] == ["S310"]
    literal = chr(10).join(
        ("import urllib.request", 'urllib.request.urlopen("https://example.invalid/", timeout=5)', "")
    )
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=literal) == []
