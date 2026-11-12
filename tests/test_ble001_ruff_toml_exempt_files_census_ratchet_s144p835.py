"""S144-P-835 - ruff BLE001 (blind ``except Exception``) in the files ``ruff.toml`` exempts is pinned as an exact census.

``ruff.toml`` enables ``BLE`` as a ratchet ("no NEW bare ``except Exception``") but then lists per-file ignores for
the Daemon Slayer engine package, its curated tools, the frozen ``app/`` and ``core/`` / ``lcu/`` / ``ops/`` files
and ``main.py``. A new blind handler in any of those files is invisible to ruff under the project config, and no test
names the exempt population, so the ratchet watched everything except the files that carry almost all of the handlers.
Measured 2026-11-12 with ``ruff --isolated --select BLE001 --target-version py39`` over every tracked ``.py`` that is
not test code and not the vendored ``ops/fleet_kit`` or the agent3 suite: 192 findings in 43 files, every one of them
the single name ``Exception`` (never ``BaseException`` and never a tuple).

- 122 sit in frozen files (11 of the 14): ``app/_game_lifecycle.py`` 34, ``ops/rc_supervisor.py`` 29, ``main.py`` 13,
  ``ops/rc_dev_runtime.py`` 12, ``app/__init__.py`` 11, ``lcu/lcu_client.py`` 8, ``core/log_setup.py`` 6,
  ``core/game_snapshot.py`` 5, ``app/_loop.py`` 2, ``app/_remediation.py`` 1 and ``app/_state_authority.py`` 1:
  counted, never edited, pinned by name. A frozen file takes no inline ``noqa``, which is why they were exempted by
  config in the first place.
- 57 sit in the Daemon Slayer engine package (``agents/daemon_slayer/``, a fail-soft external compute package) and 13
  in four curated tools (``tools/daemon_slayer_extract.py``, ``tools/ds_feed_watch.py``, ``tools/start_daemon_slayer.py``,
  ``tools/ds_cross_eval/``).
- 136 handlers do not bind the exception and 56 bind it (``as exc``).

The sites are counted, not rewritten: narrowing a blind handler changes which failures a fail-soft path swallows, so
it needs a per-site decision and, for the engine, a DS ``:8860`` restart. A NEW finding is a new blind handler in an
exempt file: narrow it to the errors the body can raise, or move the row here on purpose.

- The census is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the test.
- ``test_every_site_is_a_bare_name_exception_handler`` re-reads each finding's span against the parsed source and
  pins the handler shape, so a site cannot change shape under a count that stays level.
- ``test_every_census_file_is_exempt_in_ruff_toml`` ties the census to the config: a row whose file is no longer
  exempt is already caught by ruff itself and leaves the census (and the reverse, a project-config run that is clean).

Test code is not pinned. The run uses NO config (``--isolated``) so the ``ruff.toml`` ignores cannot hide a finding.
"""
from __future__ import annotations

import ast
import fnmatch
import importlib.util
import json
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/_champion_ally_reach.py": 1,
    "agents/daemon_slayer/_hsp_amp.py": 2,
    "agents/daemon_slayer/_item_ally_grant.py": 1,
    "agents/daemon_slayer/_item_lowhp_magic_crit.py": 1,
    "agents/daemon_slayer/_rune_hsp_amp.py": 1,
    "agents/daemon_slayer/_rune_offense_grants.py": 5,
    "agents/daemon_slayer/_rune_self_heal.py": 1,
    "agents/daemon_slayer/_rune_shield_grants.py": 2,
    "agents/daemon_slayer/_scaling_hsp.py": 3,
    "agents/daemon_slayer/ability_hps.py": 1,
    "agents/daemon_slayer/combo.py": 3,
    "agents/daemon_slayer/dps_sweep.py": 1,
    "agents/daemon_slayer/effects.py": 1,
    "agents/daemon_slayer/enemy_runes.py": 1,
    "agents/daemon_slayer/engine.py": 1,
    "agents/daemon_slayer/fight_report.py": 9,
    "agents/daemon_slayer/geometry.py": 1,
    "agents/daemon_slayer/hps.py": 1,
    "agents/daemon_slayer/mana_sim.py": 4,
    "agents/daemon_slayer/missile.py": 2,
    "agents/daemon_slayer/rank.py": 1,
    "agents/daemon_slayer/recharge_ledger.py": 1,
    "agents/daemon_slayer/rune_procs.py": 6,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/self_shred.py": 2,
    "agents/daemon_slayer/spike_markers.py": 1,
    "agents/daemon_slayer/summoners.py": 3,
    "app/__init__.py": 11,
    "app/_game_lifecycle.py": 34,
    "app/_loop.py": 2,
    "app/_remediation.py": 1,
    "app/_state_authority.py": 1,
    "core/game_snapshot.py": 5,
    "core/log_setup.py": 6,
    "lcu/lcu_client.py": 8,
    "main.py": 13,
    "ops/rc_dev_runtime.py": 12,
    "ops/rc_supervisor.py": 29,
    "tools/daemon_slayer_extract.py": 4,
    "tools/ds_cross_eval/probe_champion.py": 2,
    "tools/ds_cross_eval/run_all.py": 1,
    "tools/ds_feed_watch.py": 4,
    "tools/start_daemon_slayer.py": 2,
}

# The frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {
    "app/__init__.py": 11,
    "app/_game_lifecycle.py": 34,
    "app/_loop.py": 2,
    "app/_remediation.py": 1,
    "app/_state_authority.py": 1,
    "core/game_snapshot.py": 5,
    "core/log_setup.py": 6,
    "lcu/lcu_client.py": 8,
    "main.py": 13,
    "ops/rc_dev_runtime.py": 12,
    "ops/rc_supervisor.py": 29,
}
_FROZEN_FILES = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}

_TOTAL = 192
_DS_PACKAGE = "agents/daemon_slayer/"


def _ruff(args: list[str], stdin: str | None = None, *, isolated: bool = True) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check"]
    if isolated:
        cmd.append("--isolated")
    cmd += ["--target-version", "py39", "--no-fix", "--no-cache", "--output-format", "json",
            "--select", "BLE001", *args]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin,
                          check=False, **kwargs)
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
    """(file, 1-based row, 0-based column) of the start of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _blind_handlers(source: str) -> dict[tuple[int, int], bool]:
    """(row, col) of the type name of every ``except Exception`` -> whether it binds ``as name``."""
    out = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Name) and node.type.id == "Exception":
            out[(node.type.lineno, node.type.col_offset)] = node.name is not None
    return out


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production BLE001 census moved: a new finding is a new blind 'except Exception' in a file ruff.toml "
        "exempts (narrow it, or add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals_and_splits():
    """The pinned totals, so a row edited by hand cannot quietly trade one split for another."""
    assert len(_CENSUS) == 43
    assert sum(_CENSUS.values()) == _TOTAL
    ds = {rel: n for rel, n in _CENSUS.items() if rel.startswith(_DS_PACKAGE)}
    tools = {rel: n for rel, n in _CENSUS.items() if rel.startswith("tools/")}
    assert (sum(ds.values()), len(ds)) == (57, 27)
    assert (sum(tools.values()), len(tools)) == (13, 5)
    assert sum(_FROZEN_ROWS.values()) == 122
    assert sum(_CENSUS.values()) == sum(ds.values()) + sum(tools.values()) + sum(_FROZEN_ROWS.values())
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    """Counted, never edited: the frozen files that carry a row are exactly the eleven named here."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN_FILES} == _FROZEN_ROWS
    assert len(_FROZEN_ROWS) == 11


def test_every_site_is_a_bare_name_exception_handler():
    """Each finding is the ``Exception`` name of a handler; 136 do not bind the error and 56 do."""
    found = _prod_findings()
    assert len(found) == _TOTAL
    shapes: dict[tuple[str, int, int], bool] = {}
    for rel in sorted({r for r, *_ in found}):
        source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        for (row, col), binds in _blind_handlers(source).items():
            shapes[(rel, row, col)] = binds
    # Every finding is such a handler (the reverse is not asserted: ruff does not flag a handler that re-raises).
    assert set(found) <= set(shapes), sorted(set(found) - set(shapes))[:5]
    assert Counter(shapes[f] for f in found) == {False: 136, True: 56}


def test_every_census_file_is_exempt_in_ruff_toml():
    """Each census file is matched by a per-file ignore of BLE001, which is why only a census can watch it."""
    ignores = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))["lint"]["per-file-ignores"]
    patterns = [pat for pat, codes in ignores.items() if "BLE001" in codes]
    assert patterns, "ruff.toml no longer ignores BLE001 per file"
    unexempt = sorted(rel for rel in _CENSUS if not any(fnmatch.fnmatchcase(rel, pat) for pat in patterns))
    assert not unexempt, f"census files that ruff.toml does not exempt (ruff already watches them): {unexempt}"


def test_project_config_run_is_clean_on_the_census_files():
    """With ruff.toml in force the same files report nothing: the census is the only thing watching them."""
    held = _held()
    under_config = [d for d in _ruff(sorted(_CENSUS), isolated=False)
                    if relative_posix(Path(d["filename"]).resolve()) in held]
    assert under_config == []


def test_probe_flags_a_blind_handler_but_not_the_near_misses():
    """Positive control: ``except Exception`` is flagged, a narrow type, a re-raise and a tuple of narrow types are not."""
    src = (
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except Exception:\n"  # row 4: flagged, no binding
        "        pass\n"
        "    except Exception as exc:\n"  # row 6: flagged, binds
        "        print(exc)\n"
        "    except (KeyError, ValueError):\n"  # narrow: not flagged
        "        pass\n"
        "    except OSError:\n"  # narrow: not flagged
        "        pass\n"
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert [(d["code"], d["location"]["row"]) for d in found] == [("BLE001", 4), ("BLE001", 6)]
    assert _blind_handlers(src) == {(4, 11): False, (6, 11): True}
