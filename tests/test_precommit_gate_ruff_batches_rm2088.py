"""RM-2088: the gate's ruff run survives a commit with very many .py files.

One ruff call over every staged .py file put more than a thousand paths on one
command line. Windows refuses a line over 32767 characters, so a large landing
commit was refused with "ruff ... not runnable (FileNotFoundError)". The paths
now go out in batches that share one time limit, and the findings are merged.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import precommit_gate as G  # noqa: E402

# G's own `subprocess` name only, never the shared module (RM-801).
from tests._module_view import bind_subprocess  # noqa: E402

WINDOWS_LIMIT = 32767
PATHS = 1500

requires_ruff = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None, reason="ruff is not installed")


def _stage(monkeypatch, root, names, text="x = 1\n"):
    """Files on disk plus the staged view the gate would have parsed for them."""
    for name in names:
        (root / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(G, "_staged_added", lambda _root: {
        name: {"ranges": [(1, 1)], "lines": [(1, text.rstrip("\n"))]} for name in names})
    monkeypatch.setattr(G, "_staged_new_paths", lambda _root: [])
    monkeypatch.setattr(G, "_root_from_command", lambda _command: str(root))
    monkeypatch.setattr(G, "_resolve_ruff", lambda: [sys.executable, "-m", "ruff"])


def _names(count, width=0):
    return [f"m{i:05d}{'_' * width}.py" for i in range(count)]


def _paths_of(argv):
    return [part for part in argv if part.endswith(".py")]


def _proc(argv, findings=(), stdout=None):
    text = json.dumps(list(findings)) if stdout is None else stdout
    return subprocess.CompletedProcess(argv, 0, stdout=text, stderr="synthetic stderr")


def _finding(root, name):
    return {"filename": str(root / name), "code": "F401", "message": "synthetic",
            "location": {"row": 1}}


def _record(monkeypatch, answer):
    """Replace the gate's child runner; answer(argv, call_index) -> process."""
    calls = []

    def fake(argv, **kw):
        calls.append((list(argv), kw))
        return answer(list(argv), len(calls) - 1)

    bind_subprocess(monkeypatch, G, run=fake)
    return calls


def test_1500_paths_go_out_in_several_calls_each_under_the_limit(monkeypatch, tmp_path):
    names = _names(PATHS, width=50)
    _stage(monkeypatch, tmp_path, names)
    calls = _record(monkeypatch, lambda argv, _i: _proc(argv))
    assert G._gate_commit("git commit", claude=False) == 0
    assert len(calls) >= 3
    assert [p for argv, _ in calls for p in _paths_of(argv)] == names
    longest = max(len(subprocess.list2cmdline(argv)) for argv, _ in calls)
    assert longest <= G.RUFF_ARGV_CHARS < WINDOWS_LIMIT


@pytest.mark.parametrize("which", [0, -1])
def test_a_finding_in_any_batch_blocks(which, monkeypatch, tmp_path, capsys):
    names = _names(PATHS, width=50)
    _stage(monkeypatch, tmp_path, names)
    bad = names[which]
    _record(monkeypatch, lambda argv, _i: _proc(
        argv, [_finding(tmp_path, bad)] if bad in argv else []))
    assert G._gate_commit("git commit", claude=False) == 2
    assert f"{bad}:1  ruff F401" in capsys.readouterr().err


def test_a_small_commit_is_still_one_call(monkeypatch, tmp_path):
    _stage(monkeypatch, tmp_path, _names(3))
    calls = _record(monkeypatch, lambda argv, _i: _proc(argv))
    assert G._gate_commit("git commit", claude=False) == 0
    assert len(calls) == 1


def test_a_path_over_the_budget_goes_out_alone(monkeypatch):
    monkeypatch.setattr(G, "RUFF_ARGV_CHARS", 40)
    paths = ["a.py", "b" * 60 + ".py", "c d.py", "e.py"]
    batches = list(G._ruff_batches(["ruff"], paths))
    assert [p for batch in batches for p in batch] == paths
    assert [paths[1]] in batches
    assert all(batches)


def test_a_later_timeout_blocks_and_keeps_the_earlier_finding(monkeypatch, tmp_path, capsys):
    names = _names(PATHS, width=50)
    _stage(monkeypatch, tmp_path, names)

    def answer(argv, index):
        if index:
            raise subprocess.TimeoutExpired(argv, 1)
        return _proc(argv, [_finding(tmp_path, names[0])])

    calls = _record(monkeypatch, answer)
    assert G._gate_commit("git commit", claude=False) == 2
    err = capsys.readouterr().err
    assert "ruff timed out / not runnable (TimeoutExpired)" in err
    assert f"{names[0]}:1  ruff F401" in err
    assert len(calls) == 2, "no batch is started after one timed out"


def test_the_batches_share_one_time_limit(monkeypatch, tmp_path):
    """The Claude hook has 60 s in all, so the limit is for the whole run."""
    _stage(monkeypatch, tmp_path, _names(PATHS, width=50))
    clock = [100.0]
    monkeypatch.setattr(G, "_monotonic", lambda: clock[0])

    def answer(argv, _index):
        clock[0] += 10
        return _proc(argv)

    calls = _record(monkeypatch, answer)
    assert G._gate_commit("git commit", claude=False) == 0
    limits = [kw["timeout"] for _, kw in calls]
    assert limits[:2] == [G.RUFF_TIMEOUT_S, G.RUFF_TIMEOUT_S - 10]


def test_one_unreadable_batch_warns_and_the_others_still_block(monkeypatch, tmp_path, capsys):
    names = _names(PATHS, width=50)
    _stage(monkeypatch, tmp_path, names)
    _record(monkeypatch, lambda argv, index: _proc(argv, stdout="not json") if index == 0
            else _proc(argv, [_finding(tmp_path, names[-1])] if names[-1] in argv else []))
    assert G._gate_commit("git commit", claude=False) == 2
    err = capsys.readouterr().err
    assert "no parseable JSON" in err and "synthetic stderr" in err
    assert f"{names[-1]}:1  ruff F401" in err


@requires_ruff
def test_real_ruff_over_more_paths_than_one_command_line_holds(monkeypatch, tmp_path, capsys):
    names = _names(400, width=90)
    assert sum(len(n) + 1 for n in names) > WINDOWS_LIMIT
    (tmp_path / "ruff.toml").write_text('lint.select = ["F"]\n', encoding="utf-8")
    _stage(monkeypatch, tmp_path, names)
    assert G._gate_commit("git commit", claude=False) == 0, capsys.readouterr().err
    (tmp_path / names[-1]).write_text("import os\n", encoding="utf-8")
    assert G._gate_commit("git commit", claude=False) == 2
    assert f"{names[-1]}:1  ruff F401" in capsys.readouterr().err
