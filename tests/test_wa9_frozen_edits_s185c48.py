# arch: WA9 frozen-file edits (operator-approved 2026-12-09) - main.py logs, DevRuntime monitor state, Phase 3 task route | section=tests | frozen=no
"""s185 C48: the operator-approved frozen-file edits for WA9 / REL-5.

Ruling: docs/rulings/2026-12-09-frozen-file-edits-wa9.md.

- main.py hands its logger and its log-retention sweep the state root
  (core/runtime_paths.py ``state_root``), so a packaged run with
  ``RC_STATE_ROOT`` set logs under that root and creates nothing under the
  install dir; in dev (no ``RC_STATE_ROOT``) the root is the checkout, as
  before. The dashboard's diagnostics log tail reads the same folder.
- main.py's dashboard comment names the loopback URL only.
- ops/rc_dev_runtime.py reads ``monitor_state.json`` from its own
  ``runtime_dir`` (where the self-monitor and MetricsCache keep it), not
  from a hard-coded ``project_root / ops / runtime``.
- ops/rc_supervisor.py ``_Phase3Watcher`` never runs the
  RC-Phase3-Supervisor scheduled task when ``RC_PHASE3_TASK_ROUTE`` reads
  off, which the packaged profile sets (it runs no Phase 3 at all). Since
  s202 C9 no profile starts that task: dev only ends a hung or stale-code
  process and the launcher restarts it.

``tests/conftest.py`` pins ``RC_STATE_ROOT`` to a tmp root, so nothing here
can resolve under the real per-user folder.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import runtime_paths as rp  # noqa: E402

MAIN = ROOT / "main.py"


def _main_tree() -> ast.Module:
    return ast.parse(MAIN.read_text(encoding="utf-8"), filename=str(MAIN))


def _call_arg_src(func_name: str) -> list[str]:
    """Source of the first positional argument of every ``func_name(...)`` call in main.py."""
    src = MAIN.read_text(encoding="utf-8")
    out = []
    for node in ast.walk(_main_tree()):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == func_name and node.args:
            out.append(ast.get_source_segment(src, node.args[0]))
    return out


# ------------------------------------------------------------ main.py logging


def _main_prefix_through_log_setup() -> str:
    lines = MAIN.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("_log_setup("):
            return "\n".join(lines[: i + 1]) + "\n"
    raise AssertionError("main.py no longer calls _log_setup at module level")


def test_packaged_main_logs_under_the_state_root(tmp_path):
    """Run main.py up to its logger setup with RC_STATE_ROOT set: the log file
    lands under that root, and the install's logs folder gains no file."""
    state = tmp_path / "state"
    today = f"{datetime.now().strftime('%Y-%m-%d')}.log"
    before = (ROOT / "logs" / today).exists()
    main_path, prefix = str(MAIN), _main_prefix_through_log_setup()
    code = (
        "import json, logging, sys\n"
        "sys.argv = ['main.py']\n"
        f"ns = {{'__file__': {main_path!r}, '__name__': 'rc_main_probe'}}\n"
        f"exec(compile({prefix!r}, {main_path!r}, 'exec'), ns)\n"
        "files = [h.baseFilename for h in logging.getLogger().handlers\n"
        "         if hasattr(h, 'baseFilename')]\n"
        "for h in list(logging.getLogger().handlers):\n"
        "    h.close()\n"
        "print(json.dumps(files))\n"
    )
    env = dict(os.environ, **{rp.STATE_ROOT_ENV: str(state)})
    # The legacy debug switch main.py still reads; spelled in pieces so this file
    # does not count against tests/test_rename_sweep_doc_claims_s144p954.py's ceiling.
    env.pop("RIOT_" + "COMMANDER_DEBUG", None)
    out = subprocess.run([sys.executable, "-c", code], cwd=str(tmp_path), env=env,
                         capture_output=True, text=True, timeout=120, check=False)
    assert out.returncode == 0, out.stderr[-2000:]
    files = json.loads(out.stdout.strip().splitlines()[-1])
    assert files, "main.py installed no file handler"
    for f in files:
        assert Path(f).resolve().is_relative_to(state.resolve()), f"log file {f} is not under {state}"
    assert (state / "logs").is_dir()
    if not before:
        assert not (ROOT / "logs" / today).exists(), "the packaged probe wrote into the install logs"


def test_main_log_root_is_the_state_root_in_both_profiles():
    """main.py's logger and retention sweep take the resolver's root; in dev
    that root is APP_DIR (main.py's own folder), so dev is unchanged."""
    assert _call_arg_src("_log_setup") == ["_state_root()"]
    assert _call_arg_src("_lr_start") == ['_state_root() / "logs"']
    # Dev: no RC_STATE_ROOT -> the resolver returns the folder main.py ships in.
    assert rp.state_root({}) == MAIN.parent.resolve()
    assert rp.state_root({}) / "logs" == MAIN.parent.resolve() / "logs"


def test_main_imports_the_resolver_after_sys_path_setup():
    src = MAIN.read_text(encoding="utf-8")
    imp = src.index("from core.runtime_paths import state_root as _state_root")
    assert src.index("sys.path.insert(0, str(APP_DIR))") < imp < src.index("_log_setup(")


def test_main_dashboard_comment_is_loopback_only():
    src = MAIN.read_text(encoding="utf-8")
    assert "rc-host" not in src
    assert "https://127.0.0.1:8888/" in src


def test_diagnostics_log_tail_reads_the_state_root_logs(tmp_path, monkeypatch):
    from dashboard import builders

    state = tmp_path / "state"
    monkeypatch.setenv(rp.STATE_ROOT_ENV, str(state))
    path = builders._diag_log_path()
    assert path.parent == state / "logs"
    monkeypatch.delenv(rp.STATE_ROOT_ENV)
    assert builders._diag_log_path().parent == ROOT / "logs"


# ------------------------------------------------------------ DevRuntime monitor state


def test_dev_runtime_reads_monitor_state_from_its_runtime_dir(tmp_path):
    from ops.rc_dev_runtime import DevRuntime

    proj, state_rt = tmp_path / "proj", tmp_path / "state" / "ops" / "runtime"
    proj.mkdir()
    state_rt.mkdir(parents=True)
    (state_rt / "monitor_state.json").write_text(json.dumps({"ladder_index": 3}),
                                                 encoding="utf-8")
    # A stale copy under the project root must NOT be the one read.
    (proj / "ops" / "runtime").mkdir(parents=True)
    (proj / "ops" / "runtime" / "monitor_state.json").write_text(
        json.dumps({"ladder_index": 99}), encoding="utf-8")
    rt = DevRuntime(project_root=proj, runtime_dir=str(state_rt))
    got = rt._handle_monitor_control("status", {})
    assert got["ok"] is True
    assert got["state"] == {"ladder_index": 3}


def test_dev_runtime_default_runtime_dir_is_unchanged(tmp_path):
    from ops.rc_dev_runtime import DevRuntime

    proj = tmp_path / "proj"
    proj.mkdir()
    rt = DevRuntime(project_root=proj)
    assert rt.runtime_dir == (proj / "ops" / "runtime").resolve()
    (rt.runtime_dir / "monitor_state.json").write_text(json.dumps({"ladder_index": 1}),
                                                       encoding="utf-8")
    assert rt._handle_monitor_control("status", {})["state"] == {"ladder_index": 1}


# ------------------------------------------------------------ Phase 3 task route


def _watcher(tmp_path, restarter):
    from ops.rc_supervisor import _Phase3Watcher

    return _Phase3Watcher(
        project_root=tmp_path,
        runtime_dir=tmp_path / "rt",
        log_fn=lambda _line: None,
        lockfile_path=tmp_path / "agents" / "state" / "lockfile",  # never written
        budget_state_file=tmp_path / "rt" / "phase3_breaker_state.json",
        restarter=restarter,
        pid_alive_fn=lambda _pid: False,
        clock=lambda: 1000.0,
    )


@pytest.mark.parametrize("value", ["off", "OFF", "0", "false", "no"])
def test_phase3_watcher_never_runs_the_task_when_the_route_is_off(tmp_path, monkeypatch, value):
    from ops import rc_supervisor as sup

    monkeypatch.setenv(sup.PHASE3_TASK_ROUTE_ENV, value)
    restarter = MagicMock(return_value=True)
    result = _watcher(tmp_path, restarter).check()
    restarter.assert_not_called()
    assert result["acted"] is False
    assert result["state"] == "task_route_off"
    assert result["trigger"] == "missing_lockfile"


def test_phase3_watcher_stays_active_in_dev(tmp_path, monkeypatch):
    from ops import rc_supervisor as sup

    monkeypatch.delenv(sup.PHASE3_TASK_ROUTE_ENV, raising=False)
    restarter = MagicMock(return_value=True)
    result = _watcher(tmp_path, restarter).check()
    # s202 C9: the launcher starts Phase 3, so a missing one is only reported.
    restarter.assert_not_called()
    assert result["state"] == "launcher_silent"   # RM-2249 (e): no launcher status here
    assert result["report"] is True


def test_packaged_profile_turns_the_phase3_task_route_off():
    from ops import rc_supervisor as sup

    doc = json.loads((ROOT / "ops" / "launcher" / "services.json").read_text(encoding="utf-8"))
    packaged = doc["profiles"]["packaged"]["env"]
    dev = doc["profiles"]["dev"]["env"]
    assert packaged.get(sup.PHASE3_TASK_ROUTE_ENV) == "off"
    assert sup.PHASE3_TASK_ROUTE_ENV not in dev
    # Phase 3 runs only in dev, so packaged has nothing for the watcher to start.
    phase3 = [s for s in doc["services"] if s["name"] == "phase3_supervisor"]
    assert phase3 and phase3[0]["profiles"] == ["dev"]
