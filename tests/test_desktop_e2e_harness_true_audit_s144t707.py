"""First true-audit pass of tools/desktop_e2e/harness.py (s144 cycle 707).

The harness is the rails-gated core of the ADR-019 desktop E2E walk. Rail (f)
says every action is appended to `<run dir>/actions.jsonl` and `finish()`
writes a signed `report.json`; rail (e) says a secret is never logged. Each
test below pins one weakness found by the audit (S144-T-2830..2835):

- 2830: an evidence name could BE the rail-f log or the report (directly, by
  case, or by a Windows trailing dot / space alias), or a reserved device name
  or a character Windows refuses, so a screenshot could overwrite the audit log.
- 2831: `step()` put the raw step name into report.json, redacted only a TOP
  level str (a secret nested in a list / dict went to disk), and a detail value
  json cannot encode (a Path, NaN) appended the step and then broke `_log` and
  every later `finish()` - the run lost its signed report. A detail key named
  `at` / `action` / `step` overwrote a log field or raised TypeError.
- 2832: `finish()` caught only OSError around WM_CLOSE; the real backend's
  PostMessage raises pywintypes.error (not an OSError) on a dead handle, so the
  teardown stopped at that pid, later owned pids were never killed and no
  report was written.
- 2833: `launch("notepad.exe")` iterated the characters, so the deny-list saw
  "n" and the backend got a list of letters; an empty argv was an IndexError
  outside the refusal log.
- 2834: `click()` serialised the spec only AFTER the click, so a spec value json
  cannot encode performed the click and then lost its rail-f row.
- 2835: `wait_gone(pid, inf)` spun forever, so `finish(close_timeout=inf)` hung
  the teardown.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from tools.desktop_e2e import harness as hz
from tools.desktop_e2e import rails

SECRET = "sk-ant-api03-" + "A" * 40


class FakeBackend:
    """Minimal scripted backend; every call is recorded."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.alive: set[int] = set()
        self.next_pid = 2000
        self.foreground = 0
        self.close_raises: set[int] = set()

    def launch(self, argv):
        self.next_pid += 1
        self.alive.add(self.next_pid)
        self.foreground = self.next_pid
        self.calls.append(("launch", list(argv)))
        return self.next_pid

    def find_window(self, pid, timeout):
        return {"pid": pid}

    def window_pid(self, win):
        return win["pid"]

    def process_name(self, pid):
        return "notepad.exe"

    def running_process_names(self):
        return ["explorer.exe"]

    def foreground_pid(self):
        return self.foreground

    def focus(self, win):
        self.calls.append(("focus", win["pid"]))

    def click(self, win, spec):
        self.calls.append(("click", win["pid"]))

    def screenshot_desktop(self, path):
        Path(path).write_bytes(b"png")
        return (10, 10)

    def screenshot_window(self, win, path):
        Path(path).write_bytes(b"png")

    def close_window(self, win):
        if win["pid"] in self.close_raises:
            # pywintypes.error is NOT an OSError subclass.
            raise RuntimeError("Invalid window handle")
        self.calls.append(("close_window", win["pid"]))

    def pid_alive(self, pid):
        return pid in self.alive

    def kill(self, pid):
        self.calls.append(("kill", pid))
        self.alive.discard(pid)


@pytest.fixture
def h(tmp_path):
    return hz.Harness(backend=FakeBackend(), evidence_root=tmp_path / "walk",
                      run_id="ta-run", stop_paths=[tmp_path / "no.STOP"], env={})


def _actions(h):
    lines = (h.run_dir / "actions.jsonl").read_text(encoding="ascii").splitlines()
    return [json.loads(x) for x in lines]


# -- S144-T-2830: evidence names never alias the run's own records -------------

@pytest.mark.parametrize("bad", [
    "actions.jsonl", "ACTIONS.JSONL", "Report.Json", "report.json.sha256",
    "actions.jsonl.", "actions.jsonl ", "report.json. .", "x.png.", "x.png ",
    "CON", "nul.png", "com1.png", "LPT9", "aux .png",
    "a<b.png", "a>b.png", 'a"b.png', "a|b.png", "a?b.png", "a*b.png",
    "a\x00b.png", "a\nb.png", "a\x1fb.png", " ", "",
])
def test_evidence_name_cannot_alias_records_or_windows_reserved(h, bad):
    with pytest.raises(ValueError, match="bare file name"):
        h.screenshot_desktop(bad)
    assert not (h.run_dir / "actions.jsonl").read_bytes().startswith(b"png")


@pytest.mark.parametrize("good", [
    "desktop.png", "notepad.png", "con-test.png", "console.png",
    "com10.png", "report.png", "actions.png", "a b.png", "x.y.z.png",
])
def test_ordinary_evidence_names_still_work(h, good):
    assert h.screenshot_desktop(good) == (10, 10)
    assert (h.run_dir / good).read_bytes() == b"png"


def test_screenshot_window_refuses_the_action_log_name(h):
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    with pytest.raises(ValueError, match="bare file name"):
        h.screenshot_window(win, "actions.jsonl")
    assert _actions(h)[-1]["action"] == "find_window"


# -- S144-T-2831: step detail is redacted deep and always encodable ------------

def test_step_name_is_redacted_in_the_report(h):
    h.step(f"probe {SECRET}", ok=True)
    report = h.finish(ok=True, close_timeout=0)
    body = (h.run_dir / "report.json").read_text(encoding="ascii")
    assert SECRET not in body
    assert SECRET not in json.dumps(report)
    assert rails.REDACTED in report["steps"][0]["step"]


def test_nested_secret_in_step_detail_is_redacted_on_disk(h):
    h.step("nested", ok=True, got=[f"key {SECRET}"], meta={"k": SECRET},
           pair=("x", SECRET))
    h.finish(ok=True, close_timeout=0)
    for name in ("actions.jsonl", "report.json"):
        assert SECRET not in (h.run_dir / name).read_text(encoding="ascii"), name


def test_unencodable_step_detail_never_costs_the_report(h):
    h.step("odd", ok=True, path=Path("x") / "y", nan=math.nan, inf=-math.inf,
           blob=b"\x00\xff", obj=object(), keys={1: "a", (2, 3): "b"})
    report = h.finish(ok=True, close_timeout=0)
    raw = (h.run_dir / "report.json").read_text(encoding="ascii")
    on_disk = json.loads(raw, parse_constant=lambda c: pytest.fail(c))
    assert on_disk == report
    row = report["steps"][0]
    assert row["step"] == "odd"
    assert isinstance(row["path"], str)
    assert isinstance(row["nan"], str) and isinstance(row["inf"], str)
    for line in (h.run_dir / "actions.jsonl").read_text(encoding="ascii").splitlines():
        json.loads(line, parse_constant=lambda c: pytest.fail(c))


@pytest.mark.parametrize("key", ["at", "action", "step"])
def test_step_detail_key_never_overwrites_a_record_field(h, key):
    h.step("named", ok=False, **{key: "spoof"})
    row = _actions(h)[-1]
    assert row["action"] == "step"
    assert row["step"] == "named"
    assert row["at"] != "spoof"
    assert row[f"detail_{key}"] == "spoof"
    assert h.steps[-1]["step"] == "named"
    assert h.steps[-1][f"detail_{key}"] == "spoof"


def test_valid_step_detail_is_unchanged(h):
    h.step("plain", ok=True, width=1920, ratio=0.5, flag=False, none=None,
           virtual=[1920, 1080], text="hello world", nested={"a": [1, "b"]})
    row = h.steps[-1]
    assert row == {"step": "plain", "ok": True, "width": 1920, "ratio": 0.5,
                   "flag": False, "none": None, "virtual": [1920, 1080],
                   "text": "hello world", "nested": {"a": [1, "b"]}}


# -- S144-T-2832: teardown survives a non-OSError close failure ----------------

def test_finish_kills_every_pid_and_writes_report_when_close_raises(h):
    p1 = h.launch(["notepad.exe"])
    w1 = h.find_window(p1)
    p2 = h.launch(["notepad.exe"])
    h.find_window(p2)
    h.backend.close_raises.add(p1)
    report = h.finish(ok=True, close_timeout=0.01)
    assert ("kill", p1) in h.backend.calls
    assert ("kill", p2) in h.backend.calls
    assert report["still_alive"] == []
    assert (h.run_dir / "report.json").is_file()
    failed = [r for r in _actions(h) if r["action"] == "teardown_close_failed"]
    assert failed and failed[0]["pid"] == p1
    assert failed[0]["error"] == "RuntimeError"
    assert w1["pid"] == p1


# -- S144-T-2833: launch treats a lone str as one argv item ---------------------

@pytest.mark.parametrize("argv", ["notepad.exe", Path("notepad.exe"), b"notepad.exe"])
def test_launch_lone_argv_is_one_item(h, argv):
    h.launch(argv)
    assert h.backend.calls[-1] == ("launch", ["notepad.exe"])


@pytest.mark.parametrize("argv", ["LeagueClient.exe", Path("Riot Games") / "vgc.exe"])
def test_launch_lone_denied_argv_is_refused(h, argv):
    with pytest.raises(rails.DeniedProcess):
        h.launch(argv)
    assert not any(c[0] == "launch" for c in h.backend.calls)


def test_launch_empty_argv_is_refused_before_the_backend(h):
    with pytest.raises(ValueError, match="argv"):
        h.launch([])
    assert h.backend.calls == []


# -- S144-T-2834: click logs its row whatever the spec holds --------------------

def test_click_with_unencodable_spec_still_logs_the_click(h):
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    h.click(win, {"path": Path("a"), "n": math.nan})
    assert ("click", pid) in h.backend.calls
    row = _actions(h)[-1]
    assert row["action"] == "click" and row["pid"] == pid
    json.loads(row["spec"], parse_constant=lambda c: pytest.fail(c))


def test_click_spec_secret_is_redacted(h):
    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid)
    h.click(win, {"title": SECRET})
    assert SECRET not in (h.run_dir / "actions.jsonl").read_text(encoding="ascii")


# -- S144-T-2835: a non-finite wait never hangs the teardown --------------------

@pytest.mark.parametrize("bad", [math.inf, -math.inf, math.nan])
def test_wait_gone_refuses_a_non_finite_timeout(h, bad):
    pid = h.launch(["notepad.exe"])
    with pytest.raises(ValueError, match="timeout"):
        h.wait_gone(pid, bad)


@pytest.mark.parametrize("bad", [math.inf, math.nan])
def test_finish_with_non_finite_close_timeout_kills_instead_of_hanging(h, bad):
    pid = h.launch(["notepad.exe"])
    h.find_window(pid)
    report = h.finish(ok=True, close_timeout=bad)
    assert ("kill", pid) in h.backend.calls
    assert report["still_alive"] == []
