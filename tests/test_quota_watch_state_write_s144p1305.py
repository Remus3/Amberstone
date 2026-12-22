"""S144-P-1305: the Claude quota watcher writes its state file atomically, and a
state-write fault no longer raises out of main().

tools/claude_quota_watch.py runs every two hours from a scheduled task under
pythonw.exe, so a traceback is silent and the run is lost. After the toast,
main() recorded the alerted reset with a bare mkdir plus Path.write_text:
- not atomic (CLAUDE.md hard rule): a write cut short left a truncated file,
  which _load_state reads as no state, so the next run toasted again;
- an OSError (the .config path is a file, a locked or read-only state file)
  raised out of main();
- json.dumps of the state raised RecursionError when the state file held a
  record nested deep enough to load but not to dump. Measured on CPython 3.14:
  10000 nested objects load and do not dump. On 3.12, which CI runs, no such
  depth was found (2500 does both, 3000 does neither), so the test below hands
  main() the loaded state instead of reading it from the file.
The write now goes through core.polled_json.atomic_write_text (bytes, so LF),
and OSError / ValueError / RecursionError on it reads as "not recorded": the
toast already fired, and the next run toasts again, as an unreadable state
file always has. Any other exception still surfaces. Paths are tmp; nothing
live is read or run.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tests._module_view import bind_subprocess
from tools import claude_quota_watch as cqw

ACCT = "acct-a-synthetic"
RESET = "2026-12-20T00:00:00Z"
DEPTH = 100_000


@pytest.fixture
def watch(tmp_path, monkeypatch):
    """The watcher pointed at a tmp state file, a high-quota reply and a toast recorder."""
    state = tmp_path / "cfg" / "state.json"
    toasts: list[tuple] = []
    reply = json.dumps({"accounts": [
        {"name": ACCT, "quota": {"unified7d": 0.95, "unified7dReset": RESET}}]})

    def fake_run(*_a, **_k):
        return SimpleNamespace(stdout=reply, returncode=0)

    monkeypatch.setattr(cqw, "STATE", state)
    monkeypatch.setattr(cqw, "ACCT_A", ACCT)
    monkeypatch.setattr(cqw, "ACCT_B", "acct-b-synthetic")
    bind_subprocess(monkeypatch, cqw, run=fake_run)
    monkeypatch.setattr(cqw.operator_notify, "notify",
                        lambda *a, **k: toasts.append((a, k)))
    return SimpleNamespace(state=state, toasts=toasts, tmp=tmp_path)


# --- positive control: the healthy path records the reset as LF bytes --------

def test_state_is_recorded_once_per_reset_as_lf_bytes(watch):
    cqw.main()
    cqw.main()
    assert len(watch.toasts) == 1
    raw = watch.state.read_bytes()
    assert b"\r" not in raw
    assert json.loads(raw.decode("utf-8")) == {"alerted_reset": RESET}


def test_the_write_goes_through_the_atomic_helper(watch, monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(cqw.polled_json, "atomic_write_text",
                        lambda path, content: calls.append((path, content)))
    cqw.main()
    assert calls == [(watch.state, json.dumps({"alerted_reset": RESET}))]
    assert not watch.state.exists()


def test_no_scratch_file_is_left_beside_the_state(watch):
    cqw.main()
    assert sorted(p.name for p in watch.state.parent.iterdir()) == ["state.json"]


# --- the faults: each reads as "not recorded", never a traceback ----------------

def test_a_state_dir_that_is_a_file_does_not_raise(watch):
    watch.state.parent.write_text("not a dir", encoding="utf-8")
    cqw.main()
    assert len(watch.toasts) == 1
    assert watch.state.parent.read_text(encoding="utf-8") == "not a dir"


def test_an_unrecorded_reset_toasts_again_next_run(watch):
    watch.state.parent.write_text("not a dir", encoding="utf-8")
    cqw.main()
    cqw.main()
    assert len(watch.toasts) == 2


def test_a_replace_fault_leaves_the_old_state_intact(watch, monkeypatch):
    watch.state.parent.mkdir()
    old = json.dumps({"alerted_reset": "older-reset"})
    watch.state.write_text(old, encoding="utf-8")

    def denied(*_a, **_k):
        raise PermissionError("synthetic: destination locked")

    monkeypatch.setattr(cqw.polled_json.os, "replace", denied)
    monkeypatch.setattr(cqw.polled_json.time, "sleep", lambda _s: None)
    cqw.main()
    assert len(watch.toasts) == 1
    assert watch.state.read_text(encoding="utf-8") == old
    assert sorted(p.name for p in watch.state.parent.iterdir()) == ["state.json"]


def test_a_state_too_deep_to_dump_does_not_raise(watch, monkeypatch):
    deep: object = 1
    for _ in range(DEPTH):
        deep = {"a": deep}
    with pytest.raises(RecursionError):  # precondition: it does not dump
        json.dumps(deep)
    monkeypatch.setattr(cqw, "_load_state", lambda: {"extra": deep})
    watch.state.parent.mkdir()
    body = "the state on disk"
    watch.state.write_text(body, encoding="utf-8")
    cqw.main()
    assert len(watch.toasts) == 1
    assert watch.state.read_text(encoding="utf-8") == body


# --- negative control: only the named fault classes are swallowed --------------

def test_an_unexpected_writer_error_still_surfaces(watch, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("synthetic: not a write fault")

    monkeypatch.setattr(cqw.polled_json, "atomic_write_text", boom)
    with pytest.raises(RuntimeError, match="not a write fault"):
        cqw.main()
