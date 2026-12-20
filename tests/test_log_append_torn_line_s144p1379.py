"""S144-P-1379 and part of S144-P-1378: a damaged line in a log costs that line only.

A write the disk cut short leaves half a record and no newline. The next append
went straight after it, so both became one line no reader could use. Five
writers still did that: the replay pull log, the headless refusal log, the
replay growth log and the verdict logs of two watchers.

The pull log's reader also gave up the whole log for one byte that is not UTF-8,
and raised on a line nested too deep; its report raised on a row that is not an
object.

All tests use ``tmp_path``.
"""
from __future__ import annotations

import importlib
import json
import logging

import pytest

from core import operator_notify, rofl_archive
from tools import lcu_push_watcher, live_flip_watcher, rofl_dedupe

headless_env = importlib.import_module("ops.loop.headless_env")

HALF = b'{"at": "half", "account": "A#1", "match_i'


# The folder the two replay writers are pointed at, set by the ``log`` fixture.
REPLAYS: dict = {}


def _pull(tag):
    rofl_archive.record_pull_observation(REPLAYS["dir"], tag, ["NA1_1"], now=1.0)


def _refusal(tag):
    headless_env._log_refusal(tag, "unset")


def _growth(tag):
    rofl_dedupe.append_sample(REPLAYS["dir"], tag)


def _push(tag):
    lcu_push_watcher._emit({"verdict": "PASS", "champion": tag, "mode": "sr"})


def _flip(tag):
    live_flip_watcher._emit(
        tag, "sr", "ad", {"flip_ready": [], "check": [], "n_moved": 0}, ["Lux"])


# writer -> (log path under tmp_path, the key that holds the tag)
LOGS = {
    _pull: ("replays/pull_log.jsonl", "account"),
    _refusal: ("logs/headless_route.log", "caller"),
    _growth: ("data/rofl_archive_growth.jsonl", "at"),
    _push: ("push.jsonl", "champion"),
    _flip: ("flip.jsonl", "champ"),
}

WRITERS = pytest.mark.parametrize("write", list(LOGS), ids=lambda fn: fn.__name__.strip("_"))


@pytest.fixture
def log(tmp_path, monkeypatch, write):
    """Point all five writers at ``tmp_path``; return this writer's log."""
    replays = tmp_path / "replays"
    replays.mkdir()
    monkeypatch.setitem(REPLAYS, "dir", replays)
    monkeypatch.setattr(headless_env, "REFUSAL_LOG", tmp_path / LOGS[_refusal][0])
    monkeypatch.setattr(rofl_dedupe, "__file__", str(tmp_path / "tools" / "rofl_dedupe.py"))
    monkeypatch.setattr(operator_notify, "notify", lambda *_a, **_k: (True, "stub"))
    for module, name in ((lcu_push_watcher, "push"), (live_flip_watcher, "flip")):
        monkeypatch.setattr(module, "_VERDICT_MD", tmp_path / f"{name}.md")
        monkeypatch.setattr(module, "_VERDICT_JSONL", tmp_path / f"{name}.jsonl")
    path = tmp_path / LOGS[write][0]
    path.parent.mkdir(exist_ok=True)
    return path


def _tags(path, write):
    """The tag of each readable row, None for a line that is not JSON."""
    out = []
    for line in path.read_bytes().split(b"\n")[:-1]:
        try:
            out.append(json.loads(line)[LOGS[write][1]])
        except ValueError:
            out.append(None)
    return out


@WRITERS
def test_the_record_after_the_half_is_read_back(log, write):
    write("one")
    with log.open("ab") as fh:
        fh.write(HALF)
    write("two")
    assert _tags(log, write) == ["one", None, "two"]
    assert log.read_bytes().split(b"\n")[1] == HALF, "the half stays, on its own line"


@WRITERS
def test_a_healthy_log_gets_no_blank_line(log, write):
    log.touch()
    write("one")
    write("two")
    data = log.read_bytes()
    assert _tags(log, write) == ["one", "two"]
    assert (data.count(b"\n"), data.count(b"\r")) == (2, 0)


@pytest.mark.parametrize("write", [_refusal])
def test_the_refused_rotation_note_is_read_back_too(log, write, monkeypatch):
    log.write_bytes(HALF)
    monkeypatch.setattr(headless_env, "REFUSAL_LOG_MAX_BYTES", 1)
    monkeypatch.setattr(headless_env._log_rotation(), "try_rotate",
                        lambda *_a, **_k: PermissionError(32, "held"))
    write("two")
    assert _tags(log, write) == [None, "headless_env", "two"]


@pytest.mark.parametrize("bad", [b'{"account": "\xff"}', b"[" * 200_000, b"5", b'["A#1"]'],
                         ids=["non-utf8", "too-deep", "number", "list"])
def test_one_bad_line_does_not_hide_the_pull_log(tmp_path, caplog, bad):
    path = tmp_path / rofl_archive._PULL_LOG
    rofl_archive.record_pull_observation(tmp_path, "A#1", ["NA1_1"], now=1.0)
    with path.open("ab") as fh:
        fh.write(bad + b"\n")
    rofl_archive.record_pull_observation(tmp_path, "A#1", ["NA1_2"], now=2.0)
    with caplog.at_level(logging.WARNING, logger="rc.rofl_archive"):
        rows = rofl_archive.load_pull_observations(tmp_path)
    assert [r["match_ids"] for r in rows] == [["NA1_1"], ["NA1_2"]]
    assert "line 2" in caplog.text, "the lost line is named"
    assert rofl_archive.pull_rotation_report(tmp_path)["A#1"]["rotated"] is True
