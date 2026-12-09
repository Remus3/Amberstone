"""s185 C49 (B): the packaged app writes nothing into its install folder.

C47's install smoke diffed the install folder before and after one start and
quit: 27 __pycache__ files, ops/runtime/deploy_request.key and
ops/runtime/launcher/host_stops.json appeared (plus the frozen supervisor's
own pid / log files, an open operator ask). These tests pin the non-frozen
fixes:

* packaged services compile into <state root>/pycache (PYTHONPYCACHEPREFIX);
  the host itself (python -I, which ignores that variable) writes no
  bytecode; the dev profile is untouched;
* first_run provisions the deploy key under the state root;
* the deploy worker resolves the key through core/runtime_paths;
* update_cycle.py takes --state-root (absolute only) and reads the host's
  status, host_stops.json and the deploy key there.

The read-only install guard (tests/test_wa9_runtime_state_root_s185c45a.py,
INSTALL_COUPLED) proves the host run end to end.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import pytest

from core import runtime_paths as rp
from ops import rc_transactional_deploy as td
from ops.launcher import first_run
from ops.launcher import service_host as sh
from ops.launcher import update_cycle as uc
from tests import test_wa9_runtime_state_root_s185c45a as wa9

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------ bytecode


def test_packaged_services_compile_into_the_state_root(tmp_path, monkeypatch):
    monkeypatch.setenv(sh.HANDOFF_ENV, wa9.SHELL_TOKEN)
    install = wa9._install(tmp_path)
    state = tmp_path / "state"
    popen, logs = wa9._Popen(), []
    wa9._host(install, "packaged", state, popen, logs).start()
    assert wa9._env_of(popen, "PYTHONPYCACHEPREFIX") == str(state / "pycache")


def test_dev_services_keep_the_default_bytecode_layout(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)
    install = wa9._install(tmp_path)
    popen, logs = wa9._Popen(), []
    wa9._host(install, "dev", install, popen, logs, provision=lambda *a: {}).start()
    assert wa9._env_of(popen, "PYTHONPYCACHEPREFIX") is None


@pytest.mark.parametrize(("profile", "expect"), [("packaged", True), ("dev", False)])
def test_the_packaged_host_itself_writes_no_bytecode(tmp_path, monkeypatch, profile, expect):
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    install = wa9._install(tmp_path)
    manifest = tmp_path / "services.json"
    manifest.write_text(json.dumps(wa9._doc(profile)), encoding="ascii")
    seen = {}

    class _FakeHost:
        def __init__(self, root, config, **kw):
            seen["flag"] = sys.dont_write_bytecode
            self.reason = "test"

        def run(self, _event):
            pass

    monkeypatch.setenv(rp.STATE_ROOT_ENV, str(tmp_path / "state"))
    monkeypatch.setattr(sh, "ServiceHost", _FakeHost)
    monkeypatch.setattr(sh, "_install_signals", lambda *a: None)
    assert sh.main(["--root", str(install), "--services", str(manifest), "--profile",
                    profile, "--no-stdin"]) == 0
    assert seen["flag"] is expect


# ------------------------------------------------------------ deploy key


def test_provision_puts_the_deploy_key_under_the_state_root(tmp_path):
    install, state = tmp_path / "install", tmp_path / "state"
    install.mkdir()
    report = first_run.provision(install, state_root=state, dash_token_file=False,
                                 environ={"RC_VISION_TOKEN": "t" * 32})
    keys = {r.name: r for r in report.results}
    assert keys["deploy_key"].path == state.joinpath(*first_run.DEPLOY_KEY_REL)
    assert keys["deploy_key"].path.is_file()
    assert not any(install.rglob("*")), sorted(p.name for p in install.rglob("*"))


def test_deploy_worker_resolves_the_key_through_runtime_paths(tmp_path):
    state = tmp_path / "state"
    got = td.state_key_path({rp.STATE_ROOT_ENV: str(state)})
    assert got == state / "ops" / "runtime" / "deploy_request.key"
    assert td.state_key_path({}) == td.DEFAULT_KEY_PATH
    assert td.state_key_path({rp.STATE_ROOT_ENV: "relative"}) == td.DEFAULT_KEY_PATH


def test_worker_and_updater_agree_on_the_key_for_one_state_root(tmp_path):
    state = tmp_path / "state"
    from ops.launcher import updater as up
    assert td.state_key_path({rp.STATE_ROOT_ENV: str(state)}) == up.deploy_key_path(state)


# ------------------------------------------------------------ update cycle


def _ctx(root, state):
    return uc._make_ctx(root, clock=lambda: 0.0, sleep=lambda s: None, now=lambda: 0.0,
                        uptime=lambda: 0.0, parent_alive=lambda: True, health=None,
                        serving=None, services_probe=None, supervisor_alive=None,
                        game_check=None, log=None, finish_timeout_s=1.0,
                        health_timeout_s=1.0, settle_s=0.0, stable_s=0.0, poll_s=0.0,
                        state_root=state)


def _halted_status(where: Path):
    p = where / "ops" / "runtime" / "launcher_status.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"state": "halted", "host_pid": os.getpid(),
                             "updated": uc.utc_now()}), encoding="ascii")


def test_cycle_reads_the_host_status_under_the_state_root(tmp_path):
    root, state = tmp_path / "install", tmp_path / "state"
    _halted_status(state)
    ctx = _ctx(root, state)
    assert ctx.state == state
    with pytest.raises(uc._Interrupted):
        ctx.check_alive()
    _ctx(root, None).check_alive()   # nothing under the install root


def test_cycle_reads_host_stops_under_the_given_root(tmp_path):
    state = tmp_path / "state"
    sh.record_host_stop(state / "ops" / "runtime", "quit")
    assert uc._quit_overlapped(state, time.time() - 1.0, time.time())
    assert not uc._quit_overlapped(tmp_path / "install", time.time() - 1.0, time.time())


def test_cli_state_root_is_absolute_only(tmp_path):
    assert uc._cli_abs_dir(str(tmp_path)) == tmp_path
    for bad in ("", "relative/dir"):
        with pytest.raises(argparse.ArgumentTypeError):
            uc._cli_abs_dir(bad)


def test_cli_hands_the_state_root_to_the_cycle(tmp_path, monkeypatch):
    seen = {}

    def fake_resume(root, **kw):
        seen.update(kw)
        return uc.CycleResult("idle")

    monkeypatch.setattr(uc, "resume_cycle", fake_resume)
    monkeypatch.setattr(uc, "_log_to_file", lambda root: (lambda _m: None))
    state = tmp_path / "state"
    uc.main(["--root", str(tmp_path / "install"), "--state-root", str(state), "resume"])
    assert seen["state_root"] == state
    uc.main(["--root", str(tmp_path / "install"), "resume"])
    assert seen["state_root"] is None
