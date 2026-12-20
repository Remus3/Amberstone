"""S144-P-1369: two JSON readers survive a record the parser gives up on.

``json.loads`` raises ``RecursionError`` on a record nested too deep and a plain
``ValueError`` on an integer with too many digits. Both readers caught only
``json.JSONDecodeError``:

- ``spawn_ephemeral_llm`` raised after a run that had exited 0, so the dispatcher
  stored a finished, paid run as failed. The raw text is the documented fallback.
- ``/api/decisions/log`` answered an error for the whole log instead of skipping
  the one line, as it does for a torn one.

No test starts a process: ``fleet_route.spawn`` is a fake.
"""
from __future__ import annotations

import json
from subprocess import CompletedProcess
from typing import Any

import pytest

import agents._supervisor_ephemeral as se
import agents.supervisor as sup
import dashboard.routes_diag as rd
from ops.loop import fleet_route
from tests._module_view import bind_which

_DEEP = 200_000
UNREADABLE = {
    "too_deep": '{"id":"bad","a":' + "[" * _DEEP + "]" * _DEEP + "}",
    "too_many_digits": '{"id":"bad","a":' + "9" * 5000 + "}",
    "torn": '{"id":"bad","a":',
}
each_unreadable = pytest.mark.parametrize("text", UNREADABLE.values(), ids=UNREADABLE.keys())


@pytest.fixture
def spawn(tmp_path, monkeypatch):
    """Return a function that runs one fake spawn with the given stdout."""
    monkeypatch.setattr(se, "LOG_ROOT", tmp_path / "logs")
    monkeypatch.setattr(se, "prune_task_logs", lambda *_a, **_k: 0)
    monkeypatch.setattr(se, "_PROJECT_ROOT", tmp_path)
    for mod in (se, sup):
        bind_which(monkeypatch, mod, lambda *_a, **_k: "/fake/claude")

    def run(stdout: str) -> dict[str, Any]:
        proc = CompletedProcess(args=["claude"], returncode=0, stdout=stdout, stderr="")
        monkeypatch.setattr(fleet_route, "spawn", lambda *_a, **_k: ("usage", proc))
        return se.spawn_ephemeral_llm("7", "t-1", "demo", {})

    return run


@each_unreadable
def test_a_finished_run_keeps_its_raw_text(spawn, tmp_path, text):
    out = spawn(text + "\n")
    assert out["ok"] is True
    # Compared as a bool: a diff of two long strings would swamp the report.
    assert (out["result"] == {"raw_stdout": text}) is True
    rows = (tmp_path / "logs" / "agent7.log").read_text(encoding="utf-8").splitlines()
    assert [" SPAWN " in rows[0], " OK " in rows[-1], len(rows)] == [True, True, 2]


def test_a_readable_result_is_still_parsed(spawn):
    assert spawn('{"result":"done"}')["result"] == {"result": "done"}


class _Handler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.sent: tuple[int, bytes, str] | None = None

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.sent = (status, body, ctype)


@each_unreadable
def test_the_decisions_log_skips_only_the_bad_line(tmp_path, monkeypatch, text):
    log = tmp_path / "decisions_log.jsonl"
    log.write_bytes(f'{{"id":"d1"}}\n{text}\n{{"id":"d2"}}\n'.encode("ascii"))
    monkeypatch.setattr(rd, "_LOG_PATH", log)
    h = _Handler("/api/decisions/log?limit=20")
    rd._serve_decisions_log(h)
    status, body, _ctype = h.sent
    assert status == 200
    assert [e["id"] for e in json.loads(body)["entries"]] == ["d2", "d1"]
