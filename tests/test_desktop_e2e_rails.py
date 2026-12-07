"""Rails of the desktop E2E harness (`tools/desktop_e2e/`, ADR-019, s182).

The operator ordered a scripted desktop harness (pywinauto UIA + mss) like the
sibling project's. These tests drive `Harness` with a FAKE backend, so the
normal suite never imports pywinauto or mss and never touches a real window.
Every rail is enforced in code and proved here:

  (a) no input to a Riot / League / TFT / Vanguard process (deny-list by name),
      and no input at all while a game process runs;
  (b) structural: no LCU / matchmaking surface in the harness sources;
  (c) touch and close only processes the run started;
  (d) a STOP file under ops/loop/control/ halts every action;
  (e) never type a secret, and never log one;
  (f) every action is logged to the run's evidence folder, report.json hashes
      the evidence.
Each deny-list / enumeration assertion carries an anchor so an EMPTY list or
an EMPTY walk cannot pass.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

from tests import _repo_walk
from tools.desktop_e2e import harness as hz
from tools.desktop_e2e import rails

REPO = Path(__file__).resolve().parent.parent
PKG = REPO / "tools" / "desktop_e2e"


class FakeBackend:
    """Records every call; pids and names are scripted by the test."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.names: dict[int, str] = {}
        self.running: list[str] = ["explorer.exe", "LeagueClientUx.exe"]
        self.foreground = 0
        self.alive: set[int] = set()
        self.next_pid = 1000
        self.text = ""

    def launch(self, argv):
        self.next_pid += 1
        pid = self.next_pid
        self.names[pid] = Path(argv[0]).name
        self.alive.add(pid)
        self.foreground = pid
        self.calls.append(("launch", tuple(argv)))
        return pid

    def find_window(self, pid, timeout):
        self.calls.append(("find_window", pid))
        return {"pid": pid}

    def window_pid(self, win):
        return win["pid"]

    def process_name(self, pid):
        return self.names.get(pid, "unknown.exe")

    def running_process_names(self):
        return list(self.running)

    def foreground_pid(self):
        return self.foreground

    def focus(self, win):
        self.calls.append(("focus", win["pid"]))

    def click(self, win, spec):
        self.calls.append(("click", win["pid"], spec))

    def press_button(self, win, title):
        self.calls.append(("press_button", win["pid"], title))

    def type_keys(self, win, keys):
        self.text += keys
        self.calls.append(("type_keys", win["pid"], keys))

    def read_text(self, win, spec):
        self.calls.append(("read_text", win["pid"], spec))
        return self.text

    def screenshot_desktop(self, path):
        Path(path).write_bytes(b"\x89PNG fake desktop")
        self.calls.append(("screenshot_desktop", str(path)))
        return (1920, 1080)

    def virtual_screen_size(self):
        return (1920, 1080)

    def screenshot_window(self, win, path):
        Path(path).write_bytes(b"\x89PNG fake window")
        self.calls.append(("screenshot_window", win["pid"]))

    def close_window(self, win):
        self.calls.append(("close_window", win["pid"]))

    def pid_alive(self, pid):
        return pid in self.alive

    def kill(self, pid):
        self.calls.append(("kill", pid))
        self.alive.discard(pid)


@pytest.fixture
def stop_file(tmp_path):
    return tmp_path / "control" / rails.STOP_NAME


@pytest.fixture
def h(tmp_path, stop_file):
    be = FakeBackend()
    return hz.Harness(backend=be, evidence_root=tmp_path / "walk",
                      run_id="t-run", stop_paths=[stop_file], env={})


# -- (a) deny-list -------------------------------------------------------------

DENIED_EXES = [
    "LeagueClient.exe", "LeagueClientUx.exe", "LeagueClientUxRender.exe",
    "League of Legends.exe", "TFTClient.exe", "RiotClientServices.exe",
    "RiotClientUx.exe", "Riot Client.exe", "vgc.exe", "vgtray.exe",
]


def test_deny_list_is_present_and_non_empty():
    # Empty-enumeration anchor: an emptied tuple would make every name allowed.
    assert len(rails.DENY_PROCESS_PATTERNS) >= 7
    for pat in ("LeagueClient*", "League of Legends*", "TFTClient*",
                "RiotClient*", "Riot Client*", "vgc*", "vgtray*"):
        assert pat in rails.DENY_PROCESS_PATTERNS


@pytest.mark.parametrize("name", DENIED_EXES)
def test_deny_list_matches_every_riot_and_vanguard_exe(name):
    assert rails.is_denied_process(name)
    assert rails.is_denied_process(name.upper())
    assert rails.is_denied_process("Games\\Riot\\" + name)


@pytest.mark.parametrize("name", ["notepad.exe", "explorer.exe", "rc-shell.exe",
                                  "python.exe", "obs64.exe", ""])
def test_deny_list_allows_ordinary_processes(name):
    assert not rails.is_denied_process(name)


@pytest.mark.parametrize("name", DENIED_EXES)
def test_launch_of_a_denied_exe_is_refused(h, name):
    with pytest.raises(rails.DeniedProcess):
        h.launch([name])
    assert not any(c[0] == "launch" for c in h.backend.calls)


def test_input_to_a_denied_owned_process_is_refused(h):
    # Defense in depth: even a pid the run owns is refused if its image is a
    # Riot / Vanguard process (e.g. a launcher that re-execs).
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    h.backend.names[pid] = "LeagueClientUx.exe"
    with pytest.raises(rails.DeniedProcess):
        h.type_text(win, "hello")
    with pytest.raises(rails.DeniedProcess):
        h.click(win, {"class_name": "Edit"})
    assert not any(c[0] in ("type_keys", "click") for c in h.backend.calls)


def test_no_input_while_a_game_process_runs(h):
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    h.backend.running.append("League of Legends.exe")
    with pytest.raises(rails.GameRunning):
        h.type_text(win, "hello")
    with pytest.raises(rails.GameRunning):
        h.press_button(win, "Don't Save")
    assert not any(c[0] in ("type_keys", "press_button") for c in h.backend.calls)


def test_client_running_without_a_game_does_not_block_owned_input(h):
    # The League CLIENT may sit open all day; only an in-game process blocks.
    assert "LeagueClientUx.exe" in h.backend.running
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    h.type_text(win, "ok")
    assert ("type_keys", pid, "ok") in h.backend.calls


def test_keys_refused_when_foreground_is_not_owned(h):
    # Keystrokes go to the FOREGROUND window: if focus was stolen (say by the
    # League client), the run must not type into it.
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    h.backend.foreground = 4242
    h.backend.names[4242] = "LeagueClientUx.exe"
    with pytest.raises(rails.RailViolation):
        h.type_text(win, "hello")
    assert not any(c[0] == "type_keys" for c in h.backend.calls)


def test_keys_refused_when_foreground_is_an_ordinary_unowned_window(h):
    # Not a Riot process, just not ours (say the operator's editor): still no.
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    h.backend.foreground = 5151
    h.backend.names[5151] = "explorer.exe"
    with pytest.raises(rails.NotOwned):
        h.type_text(win, "hello")
    with pytest.raises(rails.NotOwned):
        h.click(win, {"class_name": "Edit"})
    assert not any(c[0] in ("type_keys", "click") for c in h.backend.calls)


def test_screenshot_of_desktop_is_allowed_while_client_runs(h):
    h.backend.running.append("League of Legends.exe")
    w, hgt = h.screenshot_desktop("desktop.png")
    assert (w, hgt) == (1920, 1080)
    assert (h.run_dir / "desktop.png").is_file()


# -- (b) no match surface --------------------------------------------------------

_MATCH_SURFACE = re.compile(
    r"lol-matchmaking|lol-lobby|ready-check|lol-champ-select|lcu_client|"
    r"riotclient|/lol-|accept_match|queue_match", re.I)


def test_harness_sources_carry_no_lcu_or_matchmaking_surface():
    files = sorted(PKG.glob("*.py"))
    assert len(files) >= 3, files  # anchor: the package really was read
    for f in files:
        body = f.read_text(encoding="utf-8")
        # The deny-list itself names Riot images by glob; strip quoted globs.
        body = re.sub(r'"[^"\n]*\*"', '""', body)
        hits = _MATCH_SURFACE.findall(body)
        assert not hits, f"{f.name}: {hits}"


# -- (c) owned processes only ----------------------------------------------------

def test_actions_on_an_unowned_window_are_refused(h):
    stranger = {"pid": 777}
    h.backend.names[777] = "notepad.exe"
    h.backend.foreground = 777
    for act in (lambda: h.type_text(stranger, "x"),
                lambda: h.click(stranger, {"class_name": "Edit"}),
                lambda: h.press_button(stranger, "OK"),
                lambda: h.close(stranger)):
        with pytest.raises(rails.NotOwned):
            act()
    with pytest.raises(rails.NotOwned):
        h.find_window(777)
    assert not any(c[0] in ("type_keys", "click", "press_button", "close_window")
                   for c in h.backend.calls)


def test_finish_closes_only_owned_processes(h):
    pid = h.launch(["notepad.exe"])
    h.backend.alive.add(888)  # a process the run did NOT start
    report = h.finish(ok=True, close_timeout=0)
    killed = [c[1] for c in h.backend.calls if c[0] == "kill"]
    assert killed == [pid]
    assert 888 in h.backend.alive
    assert report["owned_pids"] == [pid]


# -- (d) STOP file -----------------------------------------------------------------

def test_stop_file_halts_every_action(h, stop_file):
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    stop_file.parent.mkdir(parents=True, exist_ok=True)
    stop_file.write_text("stop", encoding="ascii")
    n_before = len(h.backend.calls)
    for act in (lambda: h.launch(["notepad.exe"]),
                lambda: h.find_window(pid),
                lambda: h.type_text(win, "x"),
                lambda: h.click(win, {}),
                lambda: h.press_button(win, "OK"),
                lambda: h.read_text(win, {}),
                lambda: h.screenshot_desktop("d.png"),
                lambda: h.screenshot_window(win, "w.png"),
                lambda: h.close(win)):
        with pytest.raises(rails.KillSwitchEngaged):
            act()
    assert len(h.backend.calls) == n_before


def test_stop_name_lives_under_ops_loop_control():
    paths = rails.stop_paths(REPO)
    assert paths, "no STOP path resolved"
    for p in paths:
        assert p.name == rails.STOP_NAME == "desktop_e2e.STOP"
        assert p.parent.parts[-3:] == ("ops", "loop", "control")


# -- (e) secrets -----------------------------------------------------------------

_FAKE_KEY = "sk-ant-api03-" + "A" * 90 + "AA"  # rc-credential-scan: allow-fixture


def test_secret_like_text_is_never_typed(h):
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    with pytest.raises(rails.SecretRefused):
        h.type_text(win, "key=" + _FAKE_KEY)
    assert not any(c[0] == "type_keys" for c in h.backend.calls)
    log = (h.run_dir / "actions.jsonl").read_text(encoding="utf-8")
    assert _FAKE_KEY not in log
    assert "AAAAAAAAAAAAAAAA" not in log


def test_env_secret_values_are_never_typed(tmp_path, stop_file):
    be = FakeBackend()
    harness = hz.Harness(backend=be, evidence_root=tmp_path / "walk", run_id="e",
                         stop_paths=[stop_file],
                         env={"RC_DB_PASSWORD": "hunter2hunter2", "PATH": "C:\\x"})
    pid = harness.launch(["notepad.exe"])
    win = harness.find_window(pid)
    with pytest.raises(rails.SecretRefused):
        harness.type_text(win, "pw hunter2hunter2")
    harness.type_text(win, "C:\\x is fine")  # non-secret env value is fine
    log = (harness.run_dir / "actions.jsonl").read_text(encoding="utf-8")
    assert "hunter2hunter2" not in log


def test_redact_masks_secret_spans():
    out = rails.redact("token " + _FAKE_KEY + " end", env={})
    assert _FAKE_KEY not in out and out.startswith("token ") and out.endswith(" end")


def test_escape_keys_neutralises_send_keys_specials():
    assert rails.escape_keys("a+b^c%d~e(f)g{h}") == (
        "a{+}b{^}c{%}d{~}e{(}f{)}g{{}h{}}")
    assert rails.escape_keys("plain text 123") == "plain text 123"


# -- (f) evidence ------------------------------------------------------------------

def test_every_action_is_logged_and_report_hashes_evidence(h):
    h.screenshot_desktop("desktop.png")
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    h.type_text(win, "RC smoke")
    assert h.read_text(win, {"class_name": "Edit"}) == "RC smoke"
    h.screenshot_window(win, "notepad.png")
    h.close(win)
    h.backend.alive.discard(pid)
    report = h.finish(ok=True, close_timeout=0)
    lines = (h.run_dir / "actions.jsonl").read_text(encoding="utf-8").splitlines()
    acts = [json.loads(x)["action"] for x in lines]
    for a in ("screenshot_desktop", "launch", "find_window", "type_text",
              "read_text", "screenshot_window", "close"):
        assert a in acts, acts
    on_disk = json.loads((h.run_dir / "report.json").read_text(encoding="utf-8"))
    assert on_disk == report
    assert report["ok"] is True and report["run_id"] == "t-run"
    for name in ("desktop.png", "notepad.png", "actions.jsonl"):
        want = hashlib.sha256((h.run_dir / name).read_bytes()).hexdigest()
        assert report["files"][name] == want
    side = (h.run_dir / "report.json.sha256").read_text(encoding="ascii").split()[0]
    assert side == hashlib.sha256((h.run_dir / "report.json").read_bytes()).hexdigest()


def test_evidence_names_cannot_escape_the_run_dir(h):
    for bad in ("../x.png", "..\\x.png", "C:\\x.png", "/x.png", "sub/x.png"):
        with pytest.raises(ValueError, match="bare file name"):
            h.screenshot_desktop(bad)


def test_default_evidence_root_is_the_sidecar_walk_folder(monkeypatch, tmp_path):
    side = tmp_path / "Sidecars" / "RC"
    monkeypatch.setenv("RC_SCRATCH_DIR", str(side / "Scratch"))
    assert hz.default_evidence_root() == side / "Walk"
    assert hz.default_venv_dir() == side / "Tools" / "desktop_e2e_venv"


# -- import containment ----------------------------------------------------------

_GUI_IMPORT = re.compile(r"^\s*(?:import|from)\s+(pywinauto|mss)\b", re.M)


def test_pywinauto_and_mss_are_imported_only_under_tools_desktop_e2e():
    files = _repo_walk.repo_files(REPO, ("*.py",))
    assert len(files) > 500, len(files)  # anchor: a real walk, not an empty one
    importers = []
    for f in files:
        try:
            body = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _GUI_IMPORT.search(body):
            importers.append(_repo_walk.relative_posix(f))
    # Anchor: the harness itself must be FOUND as an importer, so a broken
    # pattern or a walk that skipped tools/ cannot read as clean.
    assert "tools/desktop_e2e/backend.py" in importers, importers
    outside = [p for p in importers if not p.startswith("tools/desktop_e2e/")]
    assert not outside, outside


def test_importing_the_harness_does_not_import_gui_modules():
    import importlib
    # Robust to another test having already imported a GUI module: assert the
    # harness import adds NONE, rather than skipping (an always-passing guard).
    before = {mod for mod in ("pywinauto", "mss") if mod in sys.modules}
    importlib.reload(hz)
    after = {mod for mod in ("pywinauto", "mss") if mod in sys.modules}
    assert after <= before, f"importing the harness pulled in GUI module(s): {sorted(after - before)}"


def test_requirements_tools_file_is_exact_pinned():
    req = PKG / "requirements-tools.txt"
    pins = [ln.strip() for ln in req.read_text(encoding="ascii").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]
    assert pins, "empty requirements-tools.txt"
    for ln in pins:
        assert re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][A-Za-z0-9_.]*", ln), ln
    names = {ln.split("==")[0].lower() for ln in pins}
    assert {"pywinauto", "mss", "comtypes", "pywin32", "pillow"} <= names
    assert "obsws-python" not in names
