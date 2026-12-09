"""s185 C49 (C): the installer trims what a user never reads.

C47 measured the NSIS installer at 217.2 MB against the 200 MB budget
(tools/perf/budgets.json installer_mb_max). The trims pinned here:

* superseded laning-table generations stay out of the bundle (the loader
  serves the current patch, else the NEWEST patch folder holding the mode's
  table; no runtime caller pins an older patch);
* the embedded runtime is installed with pip --no-compile (the packaged
  services compile into the per-user state root, so a bundled .pyc is
  never read);
* the Electron shell ships the en-US locale only.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools import build_portable as bp  # noqa: E402
from tools import build_python_embed as bpe  # noqa: E402

LANING = "data/daemon_slayer/laning_scenarios/"


def test_only_the_newest_laning_generation_per_mode_ships():
    index = [LANING + p for p in (
        "16.9.1/laning_scenarios_sr.json", "16.10.1/laning_scenarios_sr.json",
        "16.10.1/laning_scenarios_aram.json", "16.2.1/laning_scenarios_aram.json",
        "16.2.1/laning_scenarios_arena.json")] + ["data/daemon_slayer/16.1.1/x.json"]
    assert bp.superseded_generations(index) == {
        LANING + "16.9.1/laning_scenarios_sr.json",
        LANING + "16.2.1/laning_scenarios_aram.json",
    }


def test_real_plan_keeps_what_the_laning_loader_serves():
    index = bp.git_index_files(REPO)
    plan = bp.plan_bundle(REPO, index)
    laning = sorted(r for r in index if r.startswith(LANING))
    kept = sorted(r for r in plan.include + plan.lfs_pointers if r.startswith(LANING))
    dropped = sorted(plan.excluded.get(bp.R_SUPERSEDED, []))
    assert kept and set(kept) | set(dropped) == set(laning)
    # The loader's own fallback choice, per mode, is what ships.
    from core import laning_scenario_precompute as lsp
    for mode in ("sr", "aram", "arena"):
        newest = lsp._latest_available_patch(mode)
        if newest is not None:
            assert f"{LANING}{newest}/laning_scenarios_{mode}.json" in kept, mode
    # One file per mode name: no two generations of one table ride along.
    names = [r.rsplit("/", 1)[-1] for r in kept]
    assert len(names) == len(set(names)), kept


def test_the_embed_installs_without_bytecode(tmp_path):
    pin = bpe.PINS[bpe.DEFAULT_VERSION]
    cmd = bpe.pip_install_command(pin, tmp_path / "requirements.txt", tmp_path / "sp", "py")
    assert "--no-compile" in cmd


def test_the_shell_ships_one_locale():
    text = (REPO / "rc-shell" / "electron-builder.yml").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    at = lines.index("electronLanguages:")
    assert lines[at + 1] == "- en-US"
    assert not lines[at + 2].startswith("- ")
