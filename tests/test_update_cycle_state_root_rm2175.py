"""RM-2175 (s185 C54): the backend update cycle writes nothing into the install.

C50's release smoke (packaged build, RC_STATE_ROOT set) found the cycle's own
files in the install dir after a soak: ops/runtime/launcher/update_cycle.json,
ops/runtime/logs/update_cycle.log, and three .pyc files (updater,
service_host, log_scrub) compiled by the cycle child the shell spawns as
`python -I update_cycle.py` (-I ignores PYTHONPYCACHEPREFIX, so C49's host
env never reached it). These tests pin:

* with --state-root, the cycle record, its lock and its log live under the
  state root, and `status` reads the record there;
* run as the shell spawns it (-X pycache_prefix=<state>/pycache -I), one
  cycle adds no file under the install root;
* without --state-root (dev / checkout layout) the record stays under the
  backend root, as before.

The shell half (cyclePlan's -X pycache_prefix, the records path) is pinned in
rc-shell/test/backend_update.test.js.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ops.launcher import update_cycle as uc
from tests.test_launcher_update_cycle_pkg6b import (  # noqa: F401 - _no_network autouse
    FakeClock,
    Supervisor,
    _cycle,
    _no_network,
)
from tests.test_launcher_updater import make_root

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "ops" / "launcher"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
BUNDLE_FILES = ("__init__.py", "service_host.py", "first_run.py", "updater.py",
                "update_cycle.py")


def _tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def _empty_source(tmp_path: Path) -> Path:
    empty = tmp_path / "rel"
    empty.mkdir()
    return empty


def test_cycle_record_and_lock_live_under_the_state_root(tmp_path):
    root, state = make_root(tmp_path), tmp_path / "state"
    clock = FakeClock()
    res = _cycle(root, uc.up.LocalSource(_empty_source(tmp_path)), clock,
                 Supervisor(root, clock), state_root=state)
    assert res.status == "up-to-date", res.to_dict()
    assert uc.cycle_path(state).is_file()
    assert uc.read_cycle(state)["last"]["status"] == "up-to-date"
    assert not uc.cycle_path(root).exists(), "the cycle record leaked into the install"
    assert not uc.lock_path(root).exists()
    assert not uc.lock_path(state).exists(), "the lock is released after the cycle"


def test_dev_layout_keeps_the_record_under_the_backend_root(tmp_path):
    root = make_root(tmp_path)
    clock = FakeClock()
    res = _cycle(root, uc.up.LocalSource(_empty_source(tmp_path)), clock,
                 Supervisor(root, clock))
    assert res.status == "up-to-date", res.to_dict()
    assert uc.read_cycle(root)["last"]["status"] == "up-to-date"


def test_cli_logs_and_reports_status_under_the_state_root(tmp_path, capsys):
    root, state = make_root(tmp_path), tmp_path / "state"
    empty = _empty_source(tmp_path)
    code = uc.main(["--root", str(root), "--state-root", str(state), "run",
                    "--source", f"local:{empty}", "--shell-version", "9.9.9"])
    capsys.readouterr()
    assert code == 0
    assert (state / "ops" / "runtime" / "logs" / "update_cycle.log").is_file()
    assert not (root / "ops" / "runtime" / "logs" / "update_cycle.log").exists()
    code = uc.main(["--root", str(root), "--state-root", str(state), "status"])
    doc = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and doc["cycle"]["last"]["status"] == "up-to-date"
    assert doc["installed"] == "1.0.0"


def test_spawned_as_the_packaged_shell_does_nothing_lands_in_the_install(tmp_path):
    root, state = make_root(tmp_path), tmp_path / "state"
    bundle = root / "ops" / "launcher"
    bundle.mkdir(parents=True)
    for name in BUNDLE_FILES:
        shutil.copyfile(LAUNCHER / name, bundle / name)
    before = _tree(root)
    empty = _empty_source(tmp_path)
    # The argv rc-shell/src/backend_update.js cyclePlan builds with a state root.
    proc = subprocess.run(
        [sys.executable, "-X", f"pycache_prefix={state / 'pycache'}", "-I",
         str(bundle / "update_cycle.py"), "--root", str(root), "--state-root", str(state),
         "run", "--source", f"local:{empty}", "--parent-pid", str(os.getpid())],
        capture_output=True, text=True, timeout=120, creationflags=NO_WINDOW, check=False)
    assert proc.returncode == 0, proc.stderr[-400:]
    assert json.loads(proc.stdout.strip().splitlines()[-1])["status"] == "up-to-date"
    added = sorted(_tree(root) - before)
    assert added == [], f"the cycle wrote into the install: {added}"
    assert uc.cycle_path(state).is_file()
    assert (state / "ops" / "runtime" / "logs" / "update_cycle.log").is_file()
    assert list((state / "pycache").rglob("updater*.pyc")), "the bytecode cache moved"
