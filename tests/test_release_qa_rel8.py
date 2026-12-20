"""REL-8 (ADR-021 D8, s185 C46): release-QA helpers and the three POSITIVE CONTROLS.

The positive controls run real processes on this machine (never the app,
League, the Riot client or a game) and prove each detector the release-QA
workflow relies on actually fires:

- a deliberately leaky process makes ``tools/perf/soak.py`` exit 1 (breach),
  while an idle process under the same budgets passes;
- a deliberately orphaned child makes ``process_inventory.py --expect-empty``
  exit 1, and passes once it is gone;
- a listener on 0.0.0.0 fails the loopback check, one on 127.0.0.1 passes.

The rest are unit tests of ``tools/perf/release_qa.py``, the new
``process_inventory`` checks (``--allow-names``, ``--require-ports``) and the
synthetic Live Client game loop ``tools/perf/fake_game_loop.py``.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tests._timing_budget import fleet_test_guard
from tools.perf import fake_game_loop as fgl
from tools.perf import process_inventory as inv
from tools.perf import release_qa as rqa
from tools.perf import soak

psutil = pytest.importorskip("psutil")

ROOT = Path(__file__).resolve().parents[1]
PERF = ROOT / "tools" / "perf"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
BUDGETS = soak.load_budgets()


def _popen(args, **kw):
    """Start a windowless child with a text stdout pipe."""
    return subprocess.Popen(
        [str(a) for a in args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        text=True,
        creationflags=NO_WINDOW,
        **kw,
    )


def _run_tool(script, *args, timeout=120):
    return subprocess.run(
        [sys.executable, str(PERF / script), *[str(a) for a in args]],
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=ROOT,
        creationflags=NO_WINDOW,
        check=False,
    )


def _kill(pid):
    with contextlib.suppress(psutil.Error):
        p = psutil.Process(pid)
        p.kill()
        p.wait(fleet_test_guard.budget(10))


def _end(proc):
    """End a child of this test through its Popen, so the object knows it is gone."""
    try:
        proc.kill()
        proc.wait(fleet_test_guard.budget(30))
    finally:
        proc.stdout.close()


@contextlib.contextmanager
def _child(code, *argv):
    """Run python -c code; yield (proc, first stdout line); always reaped."""
    proc = _popen([sys.executable, "-c", code, *argv])
    try:
        line = proc.stdout.readline().strip()
        yield proc, line
    finally:
        _end(proc)


def _short_budgets(tmp_path, **over):
    """The REAL budgets file with only the warm-up / window shortened."""
    data = json.loads((PERF / "budgets.json").read_text(encoding="ascii"))
    data["budgets"].update({"leak_warmup_s": 0, "leak_min_window_s": 2, **over})
    path = tmp_path / "budgets.json"
    path.write_text(json.dumps(data), encoding="ascii")
    return path


def _summary(out_root):
    found = sorted(Path(out_root).glob("*/summary.json"))
    assert found, f"no summary under {out_root}"
    return json.loads(found[-1].read_text(encoding="ascii"))


# ------------------------------------------------- positive control 1: leak

LEAKER = r"""
import os, sys, time
keep, handles = [], []
d = sys.argv[1]
sys.stdout.write("ready\n"); sys.stdout.flush()
for i in range(1200):
    keep.append(("x" * (2 << 20)).encode())
    handles.append(open(os.path.join(d, "h%d" % i), "w"))
    time.sleep(0.1)
"""

IDLE = r"""
import sys, time
sys.stdout.write("ready\n"); sys.stdout.flush()
time.sleep(300)
"""


def test_positive_control_a_leaky_process_fails_the_soak(tmp_path):
    budgets = _short_budgets(tmp_path)
    hdir = tmp_path / "handles"
    hdir.mkdir()
    with _child(LEAKER, hdir) as (proc, line):
        assert line == "ready"
        r = _run_tool(
            "soak.py", "--pid", proc.pid, "--duration", "3", "--interval", "0.25",
            "--warmup", "0", "--budgets", budgets, "--out-root", tmp_path / "leak",
        )
    assert r.returncode == soak.EXIT_BREACH, r.stdout + r.stderr
    s = _summary(tmp_path / "leak")
    assert s["verdict"] == "breach"
    text = " ".join(s["breaches"])
    assert "private bytes slope" in text
    assert "monotonic handle growth" in text or "handle slope" in text


def test_negative_control_an_idle_process_passes_the_same_soak(tmp_path):
    budgets = _short_budgets(tmp_path)
    with _child(IDLE) as (proc, line):
        assert line == "ready"
        time.sleep(0.5)  # let the interpreter settle after its first write
        r = _run_tool(
            "soak.py", "--pid", proc.pid, "--duration", "3", "--interval", "0.25",
            "--warmup", "0", "--budgets", budgets, "--out-root", tmp_path / "idle",
        )
    assert r.returncode == soak.EXIT_PASS, r.stdout + r.stderr
    assert _summary(tmp_path / "idle")["verdict"] == "pass"


# ----------------------------------------------- positive control 2: orphan

ORPHANER = r"""
import subprocess, sys
p = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=0x08000000 if sys.platform == "win32" else 0)
sys.stdout.write("%d\n" % p.pid); sys.stdout.flush()
"""


def _long_lived_copy(app_dir):
    """Copy a stock long-running binary INTO app_dir; return its argv."""
    if sys.platform == "win32":
        src = Path(os.environ.get("SYSTEMROOT","C:\\Windows")) / "System32" / "PING.EXE"
        dst = app_dir / "qa_orphan.exe"
        argv = [dst, "-n", "120", "127.0.0.1"]
    else:
        src = Path(shutil.which("sleep") or "/bin/sleep")
        # Keep the stock name: a multicall sleep (uutils coreutils, the
        # ubuntu-26.04 default) picks its applet from argv[0], so a copy under
        # another name exits at once and the "orphan" is never running
        # (s187 CI: process_count 0, zero violations).
        dst = app_dir / "sleep"
        argv = [dst, "120"]
    shutil.copy2(src, dst)
    return argv


def test_positive_control_an_orphaned_child_fails_expect_empty(tmp_path):
    app = tmp_path / "install"
    app.mkdir()
    argv = _long_lived_copy(app)
    parent = _popen([sys.executable, "-c", ORPHANER, *argv])
    child_pid = int(parent.stdout.readline().strip())
    parent.stdout.close()
    parent.wait(fleet_test_guard.budget(30))  # the parent is gone: the child is an orphan
    try:
        assert psutil.pid_exists(child_pid)
        # pid_exists is also true for a zombie: the orphan must be RUNNING, or
        # the exe-dir selection below can only come back empty.
        assert psutil.Process(child_pid).status() != psutil.STATUS_ZOMBIE
        r = _run_tool(
            "process_inventory.py", "--exe-dir", app, "--expect-empty",
            "--out", tmp_path / "inv.json",
        )
        assert r.returncode == inv.EXIT_VIOLATION, r.stdout + r.stderr
        snap = json.loads((tmp_path / "inv.json").read_text(encoding="ascii"))
        pids = [p["pid"] for p in snap["processes"]]
        assert child_pid in pids
        # A Windows console child brings its own conhost.exe even with
        # CREATE_NO_WINDOW (measured here); it is selected as a descendant.
        others = {p["name"].lower() for p in snap["processes"] if p["pid"] != child_pid}
        assert others <= {"conhost.exe"}, others
        assert any("still running" in v for v in snap["violations"])
    finally:
        _kill(child_pid)
    r = _run_tool("process_inventory.py", "--exe-dir", app, "--expect-empty")
    assert r.returncode == inv.EXIT_OK, r.stdout + r.stderr


# --------------------------------------- positive control 3: wildcard listener

LISTENER = r"""
import socket, sys, time
s = socket.socket()
s.bind((sys.argv[1], 0))
s.listen(1)
sys.stdout.write("%d\n" % s.getsockname()[1]); sys.stdout.flush()
time.sleep(300)
"""


def test_positive_control_a_wildcard_listener_fails_the_loopback_check(tmp_path):
    with _child(LISTENER, "0.0.0.0") as (proc, line):
        port = int(line)
        r = _run_tool("process_inventory.py", "--pid", proc.pid, "--out", tmp_path / "w.json")
    assert r.returncode == inv.EXIT_VIOLATION, r.stdout + r.stderr
    snap = json.loads((tmp_path / "w.json").read_text(encoding="ascii"))
    assert any(f"0.0.0.0:{port}" in v and "non-loopback" in v for v in snap["violations"])


def test_negative_control_a_loopback_listener_passes(tmp_path):
    with _child(LISTENER, "127.0.0.1") as (proc, line):
        port = int(line)
        r = _run_tool(
            "process_inventory.py", "--pid", proc.pid, "--require-ports", port,
            "--out", tmp_path / "l.json",
        )
    assert r.returncode == inv.EXIT_OK, r.stdout + r.stderr
    snap = json.loads((tmp_path / "l.json").read_text(encoding="ascii"))
    assert [(x["ip"], x["port"]) for x in snap["listeners"]] == [("127.0.0.1", port)]


# ----------------------------------------- process_inventory: the new checks


def _snap(names, listeners=()):
    procs = [{"pid": 10 + i, "name": n} for i, n in enumerate(names)]
    return {
        "processes": procs,
        "listeners": list(listeners),
        "_selected": {p["pid"] for p in procs},
    }


def test_allow_names_flags_an_unexpected_process_case_insensitively():
    snap = _snap(["Amberstone.exe", "python.exe", "evil.exe"])
    bad = inv.evaluate(snap, expect_empty=False, allow_names=["amberstone.exe", "PYTHON.EXE"])
    assert bad == ["unexpected process evil.exe pid 12"]
    assert inv.evaluate(snap, expect_empty=False) == []  # no allow list = no name check


def test_require_ports_flags_a_missing_listener():
    lst = [{"pid": 10, "ip": "127.0.0.1", "port": 8888, "proto": "tcp", "loopback": True, "on_watched_port": False}]
    snap = _snap(["Amberstone.exe"], lst)
    assert inv.evaluate(snap, expect_empty=False, require_ports=[8888]) == []
    assert inv.evaluate(snap, expect_empty=False, require_ports=[8888, 8889]) == [
        "no listener on required port 8889",
    ]


# ------------------------------------------------------------ release_qa.py


def test_judge_ready_against_the_budget():
    cap = BUDGETS["cold_start_to_window_s_max"]
    ok = {"schema": 1, "window_s": cap - 0.5, "services_s": 30.0}
    assert rqa.judge_ready(ok, BUDGETS) == []
    slow = dict(ok, window_s=cap + 0.01)
    assert rqa.judge_ready(slow, BUDGETS) == [f"cold start to window {cap + 0.01} s >= {cap} s"]
    # The budget is "under" the cap, so equal breaches (as soak's state budgets).
    assert rqa.judge_ready(dict(ok, window_s=cap), BUDGETS) == [f"cold start to window {cap} s >= {cap} s"]
    assert rqa.judge_ready({"schema": 2, "window_s": 1}, BUDGETS) == ["ready file schema 2 != 1"]
    assert rqa.judge_ready({"schema": 1}, BUDGETS) == ["ready file has no numeric window_s"]


def test_wait_ready_cli(tmp_path):
    f = tmp_path / "ready.json"
    f.write_text(json.dumps({"schema": 1, "window_s": 1.5, "services_s": 9.0}), encoding="ascii")
    assert rqa.main(["wait-ready", "--file", str(f), "--timeout", "2", "--out", str(tmp_path / "r.json")]) == 0
    assert json.loads((tmp_path / "r.json").read_text(encoding="ascii"))["violations"] == []
    f.write_text(json.dumps({"schema": 1, "window_s": 99.0}), encoding="ascii")
    assert rqa.main(["wait-ready", "--file", str(f), "--timeout", "2"]) == 1
    assert rqa.main(["wait-ready", "--file", str(tmp_path / "never.json"), "--timeout", "0.5"]) == 1


def test_installer_size_cli(tmp_path):
    exe = tmp_path / "Amberstone Setup.exe"
    exe.write_bytes(b"\0" * 2048)
    assert rqa.main(["installer-size", "--file", str(exe)]) == 0
    tiny = _short_budgets(tmp_path, installer_mb_max=0.001)
    assert rqa.main(["installer-size", "--file", str(exe), "--budgets", str(tiny)]) == 1
    assert rqa.main(["installer-size", "--file", str(tmp_path / "none.exe")]) == 1


def test_find_uninstall_entries_matches_the_install_dir_only():
    entries = [
        {"key": "a", "DisplayName": "Amberstone 1.0.0", "UninstallString": '"C:\\T\\Inst\\Uninstall Amberstone.exe" /currentuser'},
        {"key": "b", "DisplayName": "Other", "UninstallString": '"C:\\Program Files\\Other\\u.exe"'},
        {"key": "c", "DisplayName": "Amberstone 1.0.0", "UninstallString": '"C:\\T\\Inst2\\Uninstall Amberstone.exe"'},
    ]
    got = rqa.find_uninstall_entries(entries, "c:\\t\\inst")
    assert [e["key"] for e in got] == ["a"]
    assert rqa.find_uninstall_entries(entries, "C:\\nonexistent") == []


def test_judge_install_present_and_absent():
    full = {"dir": True, "exe": True, "uninstaller": True, "registry": 1, "shortcut": True}
    assert rqa.judge_install(full, "present") == []
    assert rqa.judge_install(dict(full, registry=0), "present") == ["no HKCU uninstall entry for the install dir"]
    gone = {"dir": False, "exe": False, "uninstaller": False, "registry": 0, "shortcut": False}
    assert rqa.judge_install(gone, "absent") == []
    assert rqa.judge_install(dict(gone, shortcut=True), "absent") == ["Start-menu shortcut still present"]
    assert rqa.judge_install(dict(gone, shortcut=None), "absent") == []


def test_check_path_cli(tmp_path):
    d = tmp_path / "userdata"
    d.mkdir()
    assert rqa.main(["check-path", "--path", str(d), "--expect", "present"]) == 0
    assert rqa.main(["check-path", "--path", str(d), "--expect", "absent", "--timeout", "0.3"]) == 1
    d.rmdir()
    assert rqa.main(["check-path", "--path", str(d), "--expect", "absent"]) == 0


def test_quit_and_wait_measures_from_the_quit_command():
    clock = {"t": 100.0}
    launched = []
    snaps = iter([["1 selected process(es) still running"], ["listener still on port 8888"], [], []])

    def tick(dt):
        clock["t"] += dt

    timer = rqa.PollClock(clock=lambda: clock["t"], sleep=tick, poll_s=1.0)
    summary, bad = rqa.quit_and_wait(
        launch=lambda: launched.append(clock["t"]),
        check=lambda: next(snaps),
        budget_s=5.0,
        timeout_s=15.0,
        timer=timer,
    )
    assert launched == [100.0]
    assert bad == []
    assert summary["quit_to_zero_s"] == 2.0
    snaps = iter([["x"]] * 100)
    summary, bad = rqa.quit_and_wait(
        launch=lambda: None, check=lambda: next(snaps), budget_s=5.0, timeout_s=15.0, timer=timer,
    )
    assert summary["quit_to_zero_s"] is None
    assert bad[0].startswith("still not empty after 15.0 s")


def test_quit_and_wait_flags_a_slow_quit():
    clock = {"t": 0.0}
    snaps = iter([["x"]] * 7 + [[]])
    timer = rqa.PollClock(clock=lambda: clock["t"], sleep=lambda dt: clock.__setitem__("t", clock["t"] + dt), poll_s=1.0)
    summary, bad = rqa.quit_and_wait(
        launch=lambda: None, check=lambda: next(snaps), budget_s=5.0, timeout_s=15.0, timer=timer,
    )
    assert summary["quit_to_zero_s"] == 7.0
    assert bad == ["quit to zero processes 7.0 s >= 5.0 s"]


# ------------------------------------------------------- fake_game_loop.py


def test_game_state_is_synthetic_and_advances():
    a = fgl.game_state(30.0)
    b = fgl.game_state(400.0)
    assert a["gameData"]["gameTime"] == 30.0
    assert b["gameData"]["gameTime"] == 400.0
    assert b["activePlayer"]["level"] >= a["activePlayer"]["level"]
    assert b["activePlayer"]["currentGold"] != a["activePlayer"]["currentGold"]
    assert len(a["allPlayers"]) == 10
    assert {p["team"] for p in a["allPlayers"]} == {"ORDER", "CHAOS"}
    assert a["activePlayer"]["riotId"] == a["allPlayers"][0]["riotId"] == "Demo#AMB1"
    names = [e["EventName"] for e in b["events"]["Events"]]
    assert names[0] == "GameStart" and "MinionsSpawning" in names
    assert len(b["events"]["Events"]) > len(a["events"]["Events"])


def test_game_state_wraps_to_a_new_game():
    s = fgl.game_state(fgl.DEFAULT_GAME_LENGTH_S + 12.0)
    assert s["gameData"]["gameTime"] == 12.0
    assert [e["EventName"] for e in s["events"]["Events"]] == ["GameStart"]


def test_fake_loop_bind_host_is_fixed_loopback_with_no_override():
    assert fgl.HOST == "127.0.0.1"
    with pytest.raises(SystemExit) as exc:
        fgl.main(["--host", "0.0.0.0", "--plain-http", "--duration", "1"])
    assert exc.value.code == 2


def _get(url, ctx=None):
    with urllib.request.urlopen(url, timeout=10, context=ctx) as resp:  # noqa: S310 - loopback test server
        return resp.status, json.loads(resp.read().decode("utf-8"))


@contextlib.contextmanager
def _serve(tmp_path, *extra):
    ready = tmp_path / "fake_ready.json"
    proc = _popen([
        sys.executable, PERF / "fake_game_loop.py", "--port", "0", "--duration", "60",
        "--ready-file", ready, "--cert-dir", tmp_path / "cert", *extra,
    ])
    try:
        deadline = time.monotonic() + fleet_test_guard.budget(30)
        while not ready.exists() and time.monotonic() < deadline and proc.poll() is None:
            time.sleep(0.1)
        assert ready.exists(), "the fake loop never became ready"
        yield json.loads(ready.read_text(encoding="ascii"))
    finally:
        _end(proc)


def test_fake_loop_serves_the_live_client_routes_over_http(tmp_path):
    with _serve(tmp_path, "--plain-http") as info:
        assert info["host"] == "127.0.0.1"
        base = f"http://127.0.0.1:{info['port']}/liveclientdata"
        code, data = _get(base + "/allgamedata")
        assert code == 200 and "activePlayer" in data and "gameData" in data
        assert _get(base + "/activeplayername")[1] == "Demo#AMB1"
        assert len(_get(base + "/playerlist")[1]) == 10
        assert "Events" in _get(base + "/eventdata")[1]
        assert "gameTime" in _get(base + "/gamestats")[1]
        with pytest.raises(urllib.error.HTTPError) as err:
            _get(base + "/nope")
        assert err.value.code == 404


def test_fake_loop_serves_https_like_the_real_live_client(tmp_path):
    if fgl.cert_tool() is None:
        pytest.skip("neither the cryptography package nor an openssl binary is available")
    with _serve(tmp_path) as info:
        assert info["scheme"] == "https"
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # the real :2999 is self-signed too
        code, data = _get(f"https://127.0.0.1:{info['port']}/liveclientdata/gamestats", ctx)
        assert code == 200 and data["gameMode"] == "CLASSIC"
