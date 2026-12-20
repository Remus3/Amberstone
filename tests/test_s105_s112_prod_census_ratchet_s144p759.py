"""S144-P-759 - ruff S105 (a name that reads as a password) and S112 (``except ...: continue``) are pinned as exact production censuses.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select S105,S112`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 19 S105
sites in 18 files (``ops/launcher/first_run.py`` holds two) and 30 S112 sites. Neither rule had a ratchet (S104 / S106 / S107 sit in the S144-P-753 file).

- S105 (a string constant assigned to or compared against a name containing ``token`` / ``pass`` / ``secret``): every
  one of the 19 production sites is a LABEL, never a credential - a confirmation phrase an apply() call must be handed
  (``CONFIRM_TOKEN``), a mode keyword (``_ALLY_TOKEN = "allies"``), an environment-variable NAME
  (``VISION_TOKEN_ENV``), an error message (``_ERR_BAD_TOKEN``), a console ``PASS`` banner, a command-line word
  (``token == "--"``) or a placeholder default (``tests_pass = "?"``). The rule's advice does not fit them, so they are
  counted, not renamed; ``test_s105_literals_are_not_credential_shaped`` reads each site's own literal and fails on a
  prefix or length no label has, so a real secret pasted into one of these names cannot hide behind the census.
- S112 (``try: ... except Exception: continue`` or a bare ``except:`` with the error dropped; ruff leaves a typed handler alone): 30 production sites, each a best-effort skip inside a
  loop over files, rules, rows or messages where one bad element must not stop the rest (hot-reload module scan, per-champion
  probe, reaper). Counted, not rewritten; a rewrite would add logging noise to hot paths. A NEW silent skip is a new
  finding: log it, narrow it, or add a justified row here.

Test code is not pinned: its S105 hits (108) are mostly fixture token and secret literals (``_VISION_TOKEN = "test-token"``,
a ``SECRET_PATH`` constant) plus about 22 ``c.token == "AA"`` comparisons on a damage row, and its S112 hits (11) are
mostly module-import or discovery loops, so a census there would only count fixtures.

Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the test,
so the table never carries a dead or stale row. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 49 findings in 42 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
"""
from __future__ import annotations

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

_RULES = "S105,S112"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# (rule, repo-relative file) -> exact production finding count.
_CENSUS = {
    ("S105", "agents/daemon_slayer/_champion_ally_reach.py"): 1,
    ("S112", "agents/daemon_slayer/_item_ally_grant.py"): 1,
    ("S112", "agents/daemon_slayer/_rune_shield_grants.py"): 1,
    ("S112", "agents/daemon_slayer/boot_utility.py"): 1,
    ("S112", "agents/daemon_slayer/mana_sim.py"): 1,
    ("S112", "core/aram_coach_shadow.py"): 1,
    ("S112", "core/arena_coach_shadow.py"): 1,
    ("S105", "core/build_order_precompute.py"): 1,
    ("S112", "core/build_planner/scoring.py"): 1,
    ("S105", "core/data_retention.py"): 1,
    ("S112", "core/hot_reload.py"): 2,
    ("S112", "core/laning_cv_overrides.py"): 1,
    ("S112", "core/live_benchmark_band.py"): 2,
    ("S112", "core/minimap_presence.py"): 2,
    ("S112", "core/obs_publisher.py"): 1,
    ("S112", "core/obs_recorder.py"): 1,
    ("S105", "core/prompt_sanitize.py"): 1,
    ("S105", "core/riot_api_cache.py"): 1,
    ("S105", "core/vod_retention.py"): 1,
    ("S105", "dashboard/_arm_confirm.py"): 1,
    ("S112", "dashboard/_deterministic_coaching.py"): 1,
    ("S112", "dashboard/_liveclient.py"): 1,
    ("S105", "dashboard/routes_ban_suggest.py"): 1,
    ("S105", "dashboard/routes_draft_score.py"): 1,
    ("S105", "dashboard/routes_session_hygiene.py"): 1,
    ("S105", "ops/launcher/first_run.py"): 2,
    ("S112", "ops/launcher/service_host.py"): 1,
    ("S105", "ops/loop/executor.py"): 1,
    ("S112", "ops/loop/interrupt.py"): 1,
    ("S112", "ops/loop/loop_controller.py"): 2,  # S144-P-1264: meter's per-file handler is a typed OSError now
    ("S112", "tft/tft_standalone.py"): 1,
    ("S105", "tools/bootstrap_env_check.py"): 1,
    ("S105", "tools/build_portable.py"): 1,
    ("S112", "tools/daemon_slayer_extract.py"): 1,
    ("S112", "tools/ds_cross_eval/run_all.py"): 1,
    ("S105", "tools/gated_g601_shell_fresh.py"): 1,
    ("S105", "tools/gated_g715_crit_share.py"): 1,
    ("S105", "tools/md_guard_selector.py"): 1,
    ("S112", "tools/moon_sync_poller.py"): 1,
    ("S105", "tools/run_packaged_smoke.py"): 1,
    ("S105", "tools/stop_claim_gate.py"): 1,
    ("S112", "vision_server/_reap.py"): 2,
}

_CREDENTIAL_PREFIXES = ("sk-", "AKIA", "ghp_", "gho_", "xox", "eyJ", "AIza", "-----BEGIN")


def _ruff(args: list[str], select: str, stdin: str | None = None) -> list[dict]:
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


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, str, int]]:
    held = _held()
    out = []
    for d in _ruff(["."], _RULES):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"]))
    return sorted(out)


def test_production_census_matches_exactly():
    actual = Counter((code, rel) for code, rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production S105 / S112 census moved: a new site is a real finding (rename it, log it, or add a justified "
        f"row), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for _, rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The two rules' totals, so a row edited by hand cannot quietly trade one rule's count for the other's."""
    per_rule = Counter()
    for (code, _), n in _CENSUS.items():
        per_rule[code] += n
    assert dict(per_rule) == {"S105": 20, "S112": 28}


def test_s105_literals_are_not_credential_shaped():
    """Each S105 production site holds a short label: no credential prefix, no long opaque token."""
    sites = [(rel, row) for code, rel, row in _prod_findings() if code == "S105"]
    assert len(sites) == 20
    for rel, row in sites:
        line = (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines()[row - 1]
        literals = re.findall(r"\"([^\"]*)\"|'([^']*)'", line)
        assert literals, f"{rel}:{row} has no string literal on the flagged line: {line!r}"
        for dq, sq in literals:
            lit = dq or sq
            assert len(lit) <= 40, f"{rel}:{row} literal is longer than any label: {lit!r}"
            assert not lit.startswith(_CREDENTIAL_PREFIXES), f"{rel}:{row} literal looks like a credential"
            assert not re.fullmatch(r"[0-9A-Za-z_\-]{32,}", lit), f"{rel}:{row} literal looks like an opaque token"


def test_s112_sites_are_silent_continue_handlers():
    """Every S112 site has an ``except`` and a ``continue`` within its few lines."""
    sites = [(rel, row) for code, rel, row in _prod_findings() if code == "S112"]
    assert len(sites) == 28
    for rel, row in sites:
        lines = (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines()
        window = chr(10).join(lines[max(0, row - 3):row + 1])
        assert "except" in window and "continue" in window, f"{rel}:{row} is not an except/continue pair"


def test_probe_is_live():
    """The isolated run reports each shape the ratchet is about, so an empty tree result is a real scan."""
    s105 = _ruff(["--stdin-filename", "probe_mod.py", "-"], "S105", stdin='CONFIRM_TOKEN = "yes"' + chr(10))
    assert [d["code"] for d in s105] == ["S105"]
    probe = chr(10).join((
        "for x in range(3):",
        "    try:",
        "        int(x)",
        "    except Exception:",
        "        continue",
        "",
    ))
    s112 = _ruff(["--stdin-filename", "probe_mod.py", "-"], "S112", stdin=probe)
    assert [d["code"] for d in s112] == ["S112"]
