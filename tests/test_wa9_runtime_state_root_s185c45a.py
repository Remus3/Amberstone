# arch: WA9 runtime state off the install dir - resolver, host switch, read-only install guard | section=tests | frozen=no
"""WA9 (ADR-021 D7, s185 C45a): runtime state leaves the install folder.

1. core/runtime_paths is the ONE resolver: RC_STATE_ROOT (absolute) moves
   every routed writer, unset keeps the install root (the dev profile).
2. The service host selects the root by its --profile signal
   (ops/launcher/service_host.py main, `--profile`): packaged = the shell's
   RC_STATE_ROOT or <APPDATA>/Amberstone/backend for an installed bundle,
   exported to every service; dev = the checkout, RC_STATE_ROOT stripped.
3. GUARD: a packaged-profile host run against a READ-ONLY install dir writes
   nothing under it except the pinned install-coupled set (the frozen
   supervisor channel, with its reason; s185 C49 routed the PKG-2 deploy key
   and host_stops.json to the state root). An audit
   hook records every write-mode open / mkdir / rename / remove / link /
   sqlite connect. Positive control: a deliberately misrouted write is
   caught.
4. The routed service writers (agent logs, hotkey signal files, vision token,
   vision and DS logs) resolve under the state root.
5. Census ratchet: runtime write sites in the packaged closure that are not
   yet routed may only go down (inventory: docs/PACKAGING_PLAN.md WA9), and so
   may the calls that hand an install folder to a writer in another module.
6. dash_token.txt: never written in the packaged profile (the gate token
   comes from the shell); dev keeps writing it.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from core import runtime_paths as rp
from ops.launcher import first_run
from ops.launcher import service_host as sh
from tests._wa9_passed_folders import PassedFolders

ROOT = Path(__file__).resolve().parent.parent
SHELL_TOKEN = "Zm9vYmFyYmF6cXV4c2hlbGx0b2tlbjAxMjM0NTY3ODk"


# ------------------------------------------------------------ 1. resolver


def test_unset_state_root_is_the_install_root():
    assert rp.state_root({}) == rp.install_root() == ROOT
    assert rp.runtime_dir({}) == ROOT / "ops" / "runtime"
    assert rp.logs_dir({}) == ROOT / "logs"
    assert rp.data_dir({}) == ROOT / "data"


def test_absolute_state_root_moves_every_helper(tmp_path):
    env = {rp.STATE_ROOT_ENV: str(tmp_path)}
    assert rp.state_root(env) == tmp_path
    assert rp.runtime_dir(env) == tmp_path / "ops" / "runtime"
    assert rp.logs_dir(env) == tmp_path / "logs"
    assert rp.data_dir(env) == tmp_path / "data"
    assert rp.state_path("config", "x.txt", environ=env) == tmp_path / "config" / "x.txt"


@pytest.mark.parametrize("raw", ["", "   ", "relative/dir", "."])
def test_empty_or_relative_state_root_is_ignored(raw):
    assert rp.state_root({rp.STATE_ROOT_ENV: raw}) == ROOT


def test_profile_selection(tmp_path):
    install = tmp_path / "install"
    install.mkdir()
    appdata = tmp_path / "Roaming"
    handed = tmp_path / "handed"
    assert rp.resolve_for_profile("dev", install, {rp.STATE_ROOT_ENV: str(handed)}) == install
    assert rp.resolve_for_profile("packaged", install, {rp.STATE_ROOT_ENV: str(handed),
                                                        "APPDATA": str(appdata)}) == handed
    # Not a staged bundle (a checkout, a test tree): never the real per-user folder.
    assert rp.resolve_for_profile("packaged", install, {"APPDATA": str(appdata)}) == install
    (install / rp.INSTALLED_MARKER).write_text("{}", encoding="ascii")
    assert rp.resolve_for_profile("packaged", install, {"APPDATA": str(appdata)}) == \
        appdata / "Amberstone" / "backend"
    assert rp.resolve_for_profile("packaged", install, {}) == install
    with pytest.raises(ValueError, match="unknown profile"):
        rp.resolve_for_profile("nope", install, {})


def test_installed_marker_is_the_updaters_baseline_file():
    from ops.launcher import updater
    assert rp.INSTALLED_MARKER == updater.INSTALLED_MANIFEST


# ------------------------------------------------------------ 2. host switch


class _Proc:
    def __init__(self, pid):
        self.pid = pid
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = 1

    def wait(self, timeout=None):
        return self.returncode


class _Popen:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), dict(kw)))
        return _Proc(7000 + len(self.calls))


def _doc(profile):
    return {
        "schema": 1, "dashboard_port": 1, "tick_s": 0.5, "stop_grace_s": 0,
        "profiles": {profile: {"env": {}, "dash_token_gate": profile == "packaged"}},
        "services": [
            {"name": "supervisor", "role": "supervisor", "restart": "on-failure",
             "argv": ["ops/rc_supervisor.py", "--config", "{supervisor_config}"],
             "profiles": [profile]},
            {"name": "agent_a", "argv": ["a.py"], "restart": "always", "profiles": [profile]},
        ],
    }


def _install(tmp_path) -> Path:
    install = tmp_path / "Programs" / "Amberstone" / "resources" / "backend"
    (install / "ops").mkdir(parents=True)
    (install / "ops" / "rc_config.json").write_text(
        json.dumps({"app_cmd": ["pythonw.exe", "main.py"]}), encoding="ascii")
    return install


def _host(install, profile, state_root, popen, logs, **kw):
    return sh.ServiceHost(
        install, sh.parse_config(_doc(profile), profile), profile=profile,
        state_root=state_root, popen=popen, job_factory=lambda: None,
        clock=lambda: 1000.0, sleep=lambda s: None, parent_alive=lambda: True,
        probe=lambda: sh.Probe("owned", "probe", None, None),
        health=lambda: None, python_exe="PYEXE", log=logs.append, **kw)


def _env_of(popen, name):
    env = popen.calls[-1][1].get("env") or {}
    hits = [v for k, v in env.items() if k.upper() == name]
    return hits[0] if hits else None


def test_host_resolves_state_root_by_profile(tmp_path):
    env = {"APPDATA": str(tmp_path / "Roaming")}
    (tmp_path / rp.INSTALLED_MARKER).write_text("{}", encoding="ascii")
    assert sh.resolve_state_root("dev", tmp_path, env) == tmp_path
    assert sh.resolve_state_root("packaged", tmp_path, env) == \
        tmp_path / "Roaming" / "Amberstone" / "backend"


def test_packaged_host_exports_the_state_root_and_writes_its_own_files_there(tmp_path, monkeypatch):
    monkeypatch.setenv(sh.HANDOFF_ENV, SHELL_TOKEN)
    install = _install(tmp_path)
    state = tmp_path / "Roaming" / "Amberstone" / "backend"
    popen, logs = _Popen(), []
    host = _host(install, "packaged", state, popen, logs)
    host.start()
    assert _env_of(popen, rp.STATE_ROOT_ENV) == str(state)
    assert (state / "ops" / "runtime" / "launcher_status.json").is_file()
    assert (state / "ops" / "runtime" / "launcher" / "rc_config.json").is_file()
    assert not (install / "ops" / "runtime" / "launcher_status.json").exists()
    assert host.status_path == state / "ops" / "runtime" / "launcher_status.json"


def test_dev_host_strips_an_inherited_state_root(tmp_path, monkeypatch):
    monkeypatch.setenv(rp.STATE_ROOT_ENV, str(tmp_path / "elsewhere"))
    install = _install(tmp_path)
    popen, logs = _Popen(), []
    host = _host(install, "dev", install, popen, logs,
                 provision=lambda *a: {})
    host.start()
    assert _env_of(popen, rp.STATE_ROOT_ENV) is None, "dev keeps the checkout as the state root"
    assert (install / "ops" / "runtime" / "launcher_status.json").is_file()


def test_main_routes_the_host_pid_and_log_to_the_state_root(tmp_path, monkeypatch):
    install = _install(tmp_path)
    state = tmp_path / "state"
    manifest = tmp_path / "services.json"
    manifest.write_text(json.dumps(_doc("packaged")), encoding="ascii")
    seen = {}

    class _FakeHost:
        def __init__(self, root, config, **kw):
            seen.update(kw, root=root)
            self.reason = "test"

        def run(self, _event):
            seen["pid_file"] = (state / "ops" / "runtime" / "service_host.pid").is_file()

    monkeypatch.setenv(rp.STATE_ROOT_ENV, str(state))
    monkeypatch.setattr(sh, "ServiceHost", _FakeHost)
    monkeypatch.setattr(sh, "_install_signals", lambda *a: None)
    rc = sh.main(["--root", str(install), "--services", str(manifest),
                  "--profile", "packaged", "--no-stdin"])
    assert rc == 0
    assert seen["state_root"] == state
    assert seen["pid_file"] is True
    assert (state / "ops" / "runtime" / "logs" / "service_host.log").is_file()
    assert not (install / "ops" / "runtime" / "logs").exists()


def test_packaged_main_on_a_non_bundle_tree_never_touches_appdata(tmp_path, monkeypatch):
    """Regression (found by the C45a run): a packaged host started against a
    test tree with no hand-off wrote into the real per-user folder."""
    install = _install(tmp_path)
    appdata = tmp_path / "Roaming"
    manifest = tmp_path / "services.json"
    manifest.write_text(json.dumps(_doc("packaged")), encoding="ascii")
    seen = {}

    class _FakeHost:
        def __init__(self, root, config, **kw):
            seen.update(kw)
            self.reason = "test"

        def run(self, _event):
            pass

    monkeypatch.delenv(rp.STATE_ROOT_ENV, raising=False)
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(sh, "ServiceHost", _FakeHost)
    monkeypatch.setattr(sh, "_install_signals", lambda *a: None)
    assert sh.main(["--root", str(install), "--services", str(manifest),
                    "--profile", "packaged", "--no-stdin"]) == 0
    assert seen["state_root"] == install
    assert not appdata.exists()


# ------------------------------------------------------------ 3. read-only install guard

# Every write a packaged host run still makes under the install dir, with its
# reason. Pinned EXACTLY: a new entry is a WA9 regression, a removed one means
# a coupling was routed (shrink the set in the same change).
INSTALL_COUPLED = {
    # The frozen supervisor polls <install>/ops/runtime/supervisor_requests
    # (ops/rc_supervisor.py:716), and frozen main.py's DevRuntime writes there
    # too (ops/rc_dev_runtime.py:620); the host's quit request must land
    # where the supervisor reads. Moves with the main.py operator ask.
    "ops/runtime/supervisor_requests",
    # s185 C49 routed host_stops.json, the PKG-2 deploy key and its
    # first_run scratch folder to the state root (update_cycle.py
    # --state-root, rc_transactional_deploy.state_key_path).
}

_WRITE_EVENTS = {"os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.link",
                 "os.symlink", "os.truncate", "shutil.copyfile", "sqlite3.connect",
                 "os.chmod"}
_WRITE_FLAGS = (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC)
_RECORDER: dict = {"rows": None}


def _audit(event, args):
    rows = _RECORDER["rows"]
    if rows is None:
        return
    if event == "open":
        path, mode, flags = (tuple(args) + (None, None, None))[:3]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
            (isinstance(flags, int) and flags & _WRITE_FLAGS)
        if writing and isinstance(path, (str, os.PathLike)):
            rows.append(("open", os.fspath(path)))
    elif event == "os.mkdir":
        # mkdir(parents=True, exist_ok=True) raises the event for folders
        # that already exist; only a real creation is a write.
        if isinstance(args[0], (str, os.PathLike)) and not Path(args[0]).is_dir():
            rows.append((event, os.fspath(args[0])))
    elif event in _WRITE_EVENTS:
        for a in args[:2]:
            if isinstance(a, (str, os.PathLike)):
                rows.append((event, os.fspath(a)))


sys.addaudithook(_audit)


def _make_read_only(root: Path):
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            (Path(dirpath) / name).chmod(stat.S_IREAD)
        Path(dirpath).chmod(stat.S_IREAD | stat.S_IEXEC)


def _restore(root: Path):
    for dirpath, _dirs, files in os.walk(root):
        Path(dirpath).chmod(stat.S_IRWXU)
        for name in files:
            (Path(dirpath) / name).chmod(stat.S_IREAD | stat.S_IWRITE)


@pytest.fixture
def read_only_install(tmp_path):
    install = _install(tmp_path)
    # Pre-create the install-coupled folders a read-only install would ship
    # or the frozen supervisor would create; the guard is about NEW writes.
    (install / "ops" / "runtime" / "supervisor_requests").mkdir(parents=True)
    _make_read_only(install)
    yield install
    _restore(install)


def _writes_under(rows, root: Path):
    out = set()
    base = os.path.normcase(str(root.resolve()))
    for _event, raw in rows:
        p = os.path.normcase(str(Path(raw).resolve()))
        if p == base or p.startswith(base + os.sep):
            out.add(Path(p).relative_to(base).as_posix())
    return out


def _covers(entry: str, rel: str) -> bool:
    # The entry itself, anything inside it, or its atomic-write scratch file
    # (`<name>.<pid>.<hex>.tmp`, service_host._scratch).
    return rel == entry or rel.startswith(entry + "/") or \
        (rel.startswith(entry + ".") and rel.endswith(".tmp"))


def _coupled(rel: str) -> bool:
    # A folder created only to hold a coupled entry is covered by it.
    return any(_covers(c, rel) or c.startswith(rel + "/") for c in INSTALL_COUPLED)


def _packaged_run(install, state, misroute=None):
    popen, logs = _Popen(), []
    rows: list = []
    _RECORDER["rows"] = rows
    try:
        host = _host(install, "packaged", state, popen, logs)
        host.start()
        host.tick()
        if misroute is not None:
            misroute(install)
        host.stop("guard")
    finally:
        _RECORDER["rows"] = None
    return rows


def _offending(rows, install):
    return sorted(r for r in _writes_under(rows, install) if not _coupled(r))


def test_packaged_run_writes_nothing_under_a_read_only_install(read_only_install, tmp_path,
                                                              monkeypatch):
    monkeypatch.setenv(sh.HANDOFF_ENV, SHELL_TOKEN)
    state = tmp_path / "Roaming" / "Amberstone" / "backend"
    rows = _packaged_run(read_only_install, state)
    assert _offending(rows, read_only_install) == []
    assert _writes_under(rows, state), "the run did write - into the state root"
    assert not (read_only_install / "ops" / "runtime" / "dash_token.txt").exists()


def test_guard_positive_control_catches_a_misrouted_write(read_only_install, tmp_path,
                                                         monkeypatch):
    monkeypatch.setenv(sh.HANDOFF_ENV, SHELL_TOKEN)
    state = tmp_path / "state"

    def misroute(install):
        # The pre-WA9 status path: a write relative to the install root.
        try:
            sh.atomic_write_json(install / "ops" / "runtime" / "launcher_status.json", {})
        except OSError:
            pass   # POSIX refuses it; the attempt is still recorded

    rows = _packaged_run(read_only_install, state, misroute=misroute)
    bad = _offending(rows, read_only_install)
    assert any(b.startswith("ops/runtime") for b in bad), bad


def test_install_coupled_set_is_exactly_what_a_packaged_run_touches(read_only_install, tmp_path,
                                                                   monkeypatch):
    monkeypatch.setenv(sh.HANDOFF_ENV, SHELL_TOKEN)
    rows = _packaged_run(read_only_install, tmp_path / "state")
    touched = {c for c in INSTALL_COUPLED
               for r in _writes_under(rows, read_only_install) if _covers(c, r)}
    assert touched == INSTALL_COUPLED, (
        f"no longer touched: {sorted(INSTALL_COUPLED - touched)} - shrink INSTALL_COUPLED")


# ------------------------------------------------------------ 4. routed service writers


def _probe(code: str, state: Path) -> dict:
    child_env = dict(os.environ, **{rp.STATE_ROOT_ENV: str(state)})
    for name in ("RC_LIVECLIENT_RELAY_LOG", "RC_VISION_SERVER_LOG", "RC_DS_LOG_FILE"):
        child_env.pop(name, None)
    child_env.setdefault("RC_VISION_TOKEN", "t" * 32)
    out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=child_env,
                         capture_output=True, text=True, timeout=120, check=False)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_routed_paths_resolve_under_the_state_root(tmp_path):
    state = tmp_path / "state"
    code = (
        "import json, sys\n"
        "sys.path.insert(0, '.')\n"
        "from core import vision_token\n"
        "import tools.hotkey_listener as hk\n"
        "from tools import liveclient_relay as relay\n"
        "from vision_server import _config as vc\n"
        "from agents.daemon_slayer import server as ds\n"
        "import tools.start_daemon_slayer as sds\n"
        "print(json.dumps({\n"
        " 'vision_token': str(vision_token._CONFIG_PATH),\n"
        " 'toggle': hk.TOGGLE_SIGNAL_FILE, 'panel': hk.PANEL_CYCLE_SIGNAL_FILE,\n"
        " 'visible': hk.VISIBLE_TOGGLE_SIGNAL_FILE, 'hk_log': str(hk._log_path()),\n"
        " 'relay_log': str(relay._log_file()),\n"
        " 'relay_token': str(relay._token_candidates()[0]),\n"
        " 'vision_log': str(vc._log_target()), 'ds_log': str(ds.log_file_target()),\n"
        " 'ds_startup': str(sds._LOG_FILE)}))\n")
    got = _probe(code, state)
    # Anchor: a probe that lost its rows would pass the loop below vacuously.
    assert {"vision_token", "relay_log", "vision_log", "ds_log", "ds_startup",
            "toggle", "panel", "visible", "hk_log"} <= set(got)
    for key, value in got.items():
        assert Path(value).is_relative_to(state), f"{key} -> {value} is not under the state root"
    # lcu_agent opens its log at import and starts no work: probe it alone.
    lcu = _probe("import json, sys\nsys.path.insert(0, '.')\nimport tools.lcu_agent as a\n"
                 "print(json.dumps({'log': str(a._LOG_FILE), "
                 "'token': str(a._token_candidates()[0])}))\n", state)
    for key, value in lcu.items():
        assert Path(value).is_relative_to(state), f"lcu_agent {key} -> {value}"


def test_routed_paths_stay_in_the_checkout_without_a_state_root(tmp_path):
    child_env = dict(os.environ)
    child_env.pop(rp.STATE_ROOT_ENV, None)
    child_env.setdefault("RC_VISION_TOKEN", "t" * 32)
    # vision_token writes nothing at import (the service modules open their
    # logs at import, so they are probed only against a tmp state root).
    code = ("import json, sys\nsys.path.insert(0, '.')\nfrom core import vision_token\n"
            "print(json.dumps([str(vision_token._CONFIG_PATH)]))\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=child_env,
                         capture_output=True, text=True, timeout=120, check=False)
    assert out.returncode == 0, out.stderr[-2000:]
    (token,) = json.loads(out.stdout.strip().splitlines()[-1])
    assert Path(token) == ROOT / "config" / "vision_token.txt"


def test_host_and_resolver_name_the_same_switch():
    assert sh.STATE_ROOT_ENV == rp.STATE_ROOT_ENV == "RC_STATE_ROOT"


# ------------------------------------------------------------ 5. census ratchet

# Runtime write sites (write_text / write_bytes / open(..., 'w'|'a'|'x') /
# os.replace / mkdir / sqlite3.connect / FileHandler / json.dump /
# atomic_write) in the packaged closure, counted per line, in files that do
# not route through core.runtime_paths. Frozen files count too (their edits
# are operator asks, docs/PACKAGING_PLAN.md WA9). Re-derive with `_census()`;
# it may only go DOWN (route a writer, then lower the pins).
# s185 C49: 603 / 189 -> 586 / 188 (ops/rc_transactional_deploy.py resolves its
# key through core/runtime_paths.py now; its 17 sites leave the census).
# S144-P-1378: 586 / 188 -> 578 / 189 (several core modules and tools append through
# core/jsonl_append.py; its open_log_sink() creates the folder and opens the log
# at the path its caller gives, so that one shared file joins the census).
# s203 C16b: 578 -> 574 (the TFT round store asks core/runtime_paths.py for its
# folder through tft/rounds/location.py).
CENSUS_SITES_PIN = 574
CENSUS_FILES_PIN = 189

_WRITE_RE = re.compile(r"\.write_text\(|\.write_bytes\(|\bopen\([^)]*['\"][wax]b?\+?['\"]|"
                       r"os\.replace\(|\.mkdir\(|sqlite3\.connect\(|FileHandler\(|"
                       r"json\.dump\(|atomic_write")
_EXCLUDED_PREFIXES = ("tests/", "scripts/", "docs/", "ops/fleet_kit/", "ops/loop/", "oss/",
                      "mc/", "rc-shell/", "rc-gep/", "tools/")
_SERVICE_TOOLS = {"tools/lcu_agent.py", "tools/hotkey_listener.py",
                  "tools/liveclient_relay.py", "tools/start_daemon_slayer.py"}


def _closure():
    """Every module of the packaged closure, as {path: source}."""
    files = subprocess.run(["git", "ls-files", "*.py"], cwd=str(ROOT), capture_output=True,
                           text=True, check=True).stdout.split()
    out = {}
    for rel in files:
        if "/tests/" in rel or rel.rsplit("/", 1)[-1].startswith("test_") or \
                (rel.startswith(_EXCLUDED_PREFIXES) and rel not in _SERVICE_TOOLS):
            continue
        try:
            out[rel] = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return out


def _census():
    sites, per_file = 0, {}
    for rel, text in _closure().items():
        if "runtime_paths" in text:
            continue
        n = sum(1 for line in text.splitlines()
                if _WRITE_RE.search(line) and not line.lstrip().startswith("#"))
        if n:
            per_file[rel] = n
            sites += n
    return sites, per_file


def test_census_ratchet():
    sites, per_file = _census()
    assert sites <= CENSUS_SITES_PIN, (
        f"{sites} unrouted runtime write sites > pin {CENSUS_SITES_PIN}: route the new writer "
        "through core.runtime_paths")
    assert len(per_file) <= CENSUS_FILES_PIN
    assert sites > 0, "an empty census would pass vacuously; the scan is broken"


# The line census cannot see a writer that is GIVEN its folder: a class that
# writes in the `data_dir` its caller passes has no install path of its own.
# tests/_wa9_passed_folders.py follows install folders through calls between
# modules, and these are the calls left, per file. A count may only go down: let
# the writer ask core.runtime_paths itself and drop the argument.
PASSED_FOLDER_PINS = {
    "agents/_supervisor_common.py": 1,
    "agents/supervisor.py": 1,
    "app/_game_lifecycle.py": 6,
    "coaches/_base_coach.py": 1,
    "coaches/sr_user_builds.py": 1,
    "core/anvil_shadow.py": 1,
    "core/aram_coach_shadow.py": 1,
    "core/arena_coach_shadow.py": 1,
    "core/augment_shadow.py": 1,
    "core/champ_select_shadow.py": 1,
    "core/coach_trace.py": 1,
    "core/death_recap.py": 1,
    "core/det_coach_shadow.py": 1,
    "core/ds_calibration.py": 1,
    "core/ds_coach_shadow.py": 1,
    "core/hz_choice_shadow.py": 1,
    "core/live_benchmark_band_shadow.py": 1,
    "core/replay_narrative_shadow.py": 1,
    "core/tft_worker.py": 2,
    "lcu/lcu_postgame_collector.py": 1,
    "main.py": 1,
    "ops/phase3_file_audit.py": 2,
    "performance_tracker.py": 1,
    "tools/lcu_agent.py": 1,
    "web_dashboard.py": 1,
}


def test_passed_folder_census():
    sites = PassedFolders(_closure()).sites()
    left = Counter(site.rel for site in sites)
    assert left, "an empty census would pass vacuously; the walk is broken"
    over = [f"{s.rel}:{s.line} {s.callee}" for s in sites
            if left[s.rel] > PASSED_FOLDER_PINS.get(s.rel, 0)]
    assert not over, f"an install folder is handed to a writer: {over}"
    assert left == PASSED_FOLDER_PINS, "a site is gone: lower its pin"


_PASSING = {
    "app/life.py": "from pathlib import Path\nfrom core import worker\n"
                   "ROOT = Path(__file__).parent.parent\n\n"
                   "def go():\n    worker.Worker(1, data_dir=ROOT / 'data')\n",
    "core/worker.py": "from src.rec import Recorder\n\nclass Worker:\n"
                      "    def __init__(self, n, data_dir=None):\n        self._dir = data_dir\n\n"
                      "    def go(self):\n        Recorder(self._dir)\n",
    "src/rec.py": "from src.db import Db\n\nclass Recorder:\n"
                  "    def __init__(self, folder):\n        self._at = folder / 'tft'\n\n"
                  "    def go(self):\n        Db.open(self._at / 'a.db')\n",
    "src/db.py": "import sqlite3\n\nclass Db:\n    def __init__(self, path):\n"
                 "        self.path = path\n\n    @classmethod\n    def open(cls, path):\n"
                 "        return cls(path)\n\n"
                 "    def go(self):\n        sqlite3.connect(str(self.path))\n",
}


def test_passed_folder_census_follows_a_folder_through_every_hop():
    """Control: the shape of the round recorder before s203 C16b, three calls deep."""
    got = [(s.rel, s.callee) for s in PassedFolders(_PASSING).sites()]
    assert got == [("app/life.py", "worker.Worker"), ("core/worker.py", "Recorder"),
                   ("src/rec.py", "Db.open")]


@pytest.mark.parametrize(("rel", "old", "new"), [
    ("src/db.py", "sqlite3.connect(str(self.path))", "open(self.path)"),  # only read
    ("app/life.py", "Path(__file__).parent.parent", "state_root()"),  # already routed
])
def test_passed_folder_census_ignores_readers_and_routed_folders(rel, old, new):
    assert old in _PASSING[rel]
    assert not PassedFolders({**_PASSING, rel: _PASSING[rel].replace(old, new)}).sites()


# ------------------------------------------------------------ 6. dash token file


def test_packaged_provisioning_writes_no_dash_token_file(tmp_path):
    install, state = tmp_path / "install", tmp_path / "state"
    install.mkdir()
    report = first_run.provision(install, state_root=state, dash_token_file=False,
                                 environ={}, restrict=lambda h: True, verify=lambda h: True)
    assert not (state / "ops" / "runtime" / "dash_token.txt").exists()
    assert not (install / "ops" / "runtime" / "dash_token.txt").exists()
    names = {r.name: r for r in report.results}
    assert names["dash_token"].state == "skipped"
    assert (state / "config" / "vision_token.txt").is_file(), "the vision token is per-user state"
    assert first_run.DASH_TOKEN_ENV not in report.env


def test_dev_provisioning_keeps_the_dash_token_file(tmp_path):
    report = first_run.provision(tmp_path, environ={}, dash_token_gate=True,
                                 restrict=lambda h: True, verify=lambda h: True)
    assert (tmp_path / "ops" / "runtime" / "dash_token.txt").is_file()
    assert first_run.DASH_TOKEN_ENV in report.env


def test_packaged_host_without_a_shell_secret_still_gates(tmp_path, monkeypatch):
    monkeypatch.delenv(sh.HANDOFF_ENV, raising=False)
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    install = _install(tmp_path)
    popen, logs = _Popen(), []
    host = _host(install, "packaged", tmp_path / "state", popen, logs)
    host.start()
    token = _env_of(popen, "RC_DASH_TOKEN")
    assert token and first_run.valid_token(token), "the gate fails closed on a per-run token"
    assert not any(token in line for line in logs)
    assert not list((tmp_path / "state").rglob("dash_token.txt"))
