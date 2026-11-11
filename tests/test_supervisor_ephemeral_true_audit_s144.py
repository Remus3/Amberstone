"""True-audit (lane 8, s144 cycle 307) of agents/_supervisor_ephemeral.py.

The Phase 3 dispatcher hands ``spawn_ephemeral_llm`` a task's id, op and
payload. The op and the payload come straight from POST /api/file-task
(agents/_supervisor_http.py ``_handle_file_task``: op is any non-empty string,
payload any JSON object), and a task id can come from a caller-chosen
``Scheduler.file_task(task_id=...)`` or a task_queue.jsonl row. Findings:

- S144-T-809: the per-task log path was ``LOG_ROOT / f"task-{task_id}.log"``
  with the raw id, so an id carrying a path separator or ``..`` wrote outside
  logs/agents/ (the agent-6 stub beside it already sanitised the same id).
- S144-T-810: task id and op went raw into the agent<N>.log rows and the
  agent-6 FAILED stub, so a newline in an op filed over HTTP forged an
  ``OK`` row (or a stub line) that the supervisor never wrote.
- S144-T-811: ``spawn_budget_usd`` / ``spawn_timeout_sec`` were passed
  through ``float()`` / ``int()`` unchecked: NaN, Infinity (Python's json
  accepts both), zero, negative, bool and an unbounded budget reached the
  CLI, or raised OverflowError / ValueError instead of the module's own
  failure type.
- S144-T-812: ``additional_dirs`` was iterated as given: a string became one
  ``--add-dir`` per character and an entry starting with ``-`` rode the argv
  as a flag.
- S144-T-813: a charter file that is not UTF-8 raised UnicodeDecodeError
  although the docstring promises EphemeralStubNotWired for an unreadable
  charter.
- S144-T-814: a launch whose stdout / stderr is None (no capture) raised
  TypeError on the result paths instead of reporting the run.
- S144-T-815: ``_format_task_prompt`` raised TypeError on a payload value json
  cannot encode (``_run_deterministic`` beside it already uses default=str).

Every spawn here is a FAKE ``fleet_route.spawn``; nothing starts a process.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from subprocess import CompletedProcess

import pytest

import agents._supervisor_ephemeral as se
import agents.supervisor as sup
from ops.loop import fleet_route
from tests._module_view import bind_which

_AGENT = "7"   # a real charter on disk; no agent-6 stub on failure


class _FakeSpawn:
    """Stand-in for ``fleet_route.spawn``; records every call."""

    def __init__(self, returncode=0, stdout="{}", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.calls: list[dict] = []

    def __call__(self, prompt, **kw):
        self.calls.append(kw)
        proc = CompletedProcess(args=["claude"], returncode=self.returncode,
                                stdout=self.stdout, stderr=self.stderr)
        return "usage", proc


@pytest.fixture
def env(tmp_path, monkeypatch):
    log_root = tmp_path / "logs" / "agents"
    monkeypatch.setattr(se, "LOG_ROOT", log_root)
    monkeypatch.setattr(se, "prune_task_logs", lambda *a, **k: 0)
    monkeypatch.setattr(se, "_PROJECT_ROOT", tmp_path)
    for mod in (se, sup):
        bind_which(monkeypatch, mod, lambda *_a, **_k: "/fake/claude")
    fake = _FakeSpawn()
    monkeypatch.setattr(fleet_route, "spawn", fake)
    return {"root": tmp_path, "logs": log_root, "fake": fake}


def _files_outside(root: Path, logs: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.is_file() and logs not in p.parents)


# ---------------------------------------------------------------- characterize

def test_normal_spawn_shape_is_unchanged(env):
    out = se.spawn_ephemeral_llm(_AGENT, "t-0123456789ab", "demo",
                                 {"spawn_budget_usd": 0.10, "spawn_timeout_sec": 60,
                                  "additional_dirs": ["docs", "agents/state"]})
    assert out["ok"] is True and out["exit_code"] == 0
    assert Path(out["task_log"]) == env["logs"] / "task-t-0123456789ab.log"
    kw = env["fake"].calls[0]
    assert kw["timeout"] == 60
    extra = list(kw["extra"])
    assert extra[extra.index("--max-budget-usd") + 1] == "0.10"
    assert [extra[i + 1] for i, a in enumerate(extra) if a == "--add-dir"] == [
        "docs", "agents/state"]
    rows = (env["logs"] / f"agent{_AGENT}.log").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 2 and " SPAWN " in rows[0] and " OK " in rows[1]


def test_defaults_apply_when_knobs_absent_or_null(env):
    se.spawn_ephemeral_llm(_AGENT, "t-a", "demo",
                           {"spawn_budget_usd": None, "spawn_timeout_sec": None})
    kw = env["fake"].calls[0]
    extra = list(kw["extra"])
    assert extra[extra.index("--max-budget-usd") + 1] == f"{se.DEFAULT_SPAWN_BUDGET_USD:.2f}"
    assert kw["timeout"] == se.DEFAULT_SPAWN_TIMEOUT_SEC


# ---------------------------------------------------------------- S144-T-809

@pytest.mark.parametrize("task_id", [
    "../../escaped", "..\\..\\escaped", "sub/dir/x", "a:b", "x" * 300,
])
def test_task_log_stays_inside_log_root(env, task_id):
    out = se.spawn_ephemeral_llm(_AGENT, task_id, "demo", {})
    task_log = Path(out["task_log"])
    assert task_log.parent == env["logs"]
    assert task_log.is_file()
    # Only portable name characters: a ":" is an NTFS alternate data stream.
    assert re.fullmatch(r"task-[A-Za-z0-9_.-]+\.log", task_log.name), task_log.name
    assert len(task_log.name) <= len("task-") + 64 + len(".log")
    assert _files_outside(env["root"], env["logs"]) == []


def test_safe_task_id_keeps_scheduler_ids_byte_identical():
    assert se._safe_task_id("t-0123456789ab") == "t-0123456789ab"
    assert se._safe_task_id("") == "unknown"
    assert se._safe_task_id("a/b\\c:d") == "a_b_c_d"


# ---------------------------------------------------------------- S144-T-810

_FORGED = "2026-01-01T00:00:00Z OK agent=7 task=forged elapsed=0.1s"


def test_op_newline_cannot_forge_an_agent_log_row(env):
    se.spawn_ephemeral_llm(_AGENT, "t-b", "demo\n" + _FORGED, {})
    rows = (env["logs"] / f"agent{_AGENT}.log").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 2, rows
    assert not any(r.startswith("2026-01-01T00:00:00Z") for r in rows)


def test_task_id_newline_cannot_forge_an_agent_log_row(env):
    env["fake"].returncode = 1
    env["fake"].stderr = "boom"
    with pytest.raises(se.EphemeralSpawnFailed):
        se.spawn_ephemeral_llm(_AGENT, "t-c\r\n" + _FORGED, "demo", {})
    rows = (env["logs"] / f"agent{_AGENT}.log").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 2, rows   # SPAWN + FAIL
    assert not any(r.startswith("2026-01-01T00:00:00Z") for r in rows)


def test_task_log_header_is_one_line_per_field(env):
    out = se.spawn_ephemeral_llm(_AGENT, "t-d", "demo\nexit_code: 0", {})
    text = Path(out["task_log"]).read_text(encoding="utf-8")
    assert [ln for ln in text.splitlines() if ln.startswith("exit_code:")] == [
        "exit_code: 0"]
    assert text.splitlines()[0] == "=== task t-d agent7 op=demo\\x0aexit_code: 0 ==="


def test_agent6_stub_fields_cannot_forge_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(se, "AGENT6_REPORTS_DIR", tmp_path)
    se._write_agent6_failure_stub(
        "t-e\n- exit_code: 0", "op\n- exit_code: 0",
        {"filed_at": "x\n- exit_code: 0"}, 1, tmp_path / "l.log", "ts")
    (stub,) = list(tmp_path.glob("*-FAILED-*.md"))
    lines = stub.read_text(encoding="utf-8").splitlines()
    assert [ln for ln in lines if ln.startswith("- exit_code:")] == ["- exit_code: 1"]


# ---------------------------------------------------------------- S144-T-811

_BAD_BUDGETS = [math.nan, math.inf, -math.inf, -1, 0, 0.0, True, False, "abc", "",
                [1], {"a": 1}, se.MAX_SPAWN_BUDGET_USD + 0.01 if hasattr(
                    se, "MAX_SPAWN_BUDGET_USD") else 10.01, 1e9, "nan", "inf"]
_BAD_TIMEOUTS = [math.nan, math.inf, -5, 0, 0.5, True, "x", "", [60],
                 (se.MAX_SPAWN_TIMEOUT_SEC + 1) if hasattr(
                     se, "MAX_SPAWN_TIMEOUT_SEC") else 3601, 10 ** 400, "Infinity"]


@pytest.mark.parametrize("value", _BAD_BUDGETS, ids=repr)
def test_bad_budget_is_refused_before_any_spawn(env, value):
    with pytest.raises(se.EphemeralSpawnFailed, match="spawn_budget_usd"):
        se.spawn_ephemeral_llm(_AGENT, "t-f", "demo", {"spawn_budget_usd": value})
    assert env["fake"].calls == []


@pytest.mark.parametrize("value", _BAD_TIMEOUTS, ids=lambda v: repr(v)[:20])
def test_bad_timeout_is_refused_before_any_spawn(env, value):
    with pytest.raises(se.EphemeralSpawnFailed, match="spawn_timeout_sec"):
        se.spawn_ephemeral_llm(_AGENT, "t-g", "demo", {"spawn_timeout_sec": value})
    assert env["fake"].calls == []


def test_refusal_is_logged_as_one_row(env):
    with pytest.raises(se.EphemeralSpawnFailed):
        se.spawn_ephemeral_llm(_AGENT, "t-h", "demo", {"spawn_budget_usd": "nan"})
    rows = (env["logs"] / f"agent{_AGENT}.log").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 1 and " REJECTED " in rows[0] and "spawn_budget_usd" in rows[0]


@pytest.mark.parametrize("budget,text", [
    (0.10, "0.10"), (0.15, "0.15"), (3.0, "3.00"), ("3", "3.00"), (2, "2.00")])
def test_good_budgets_pass(env, budget, text):
    se.spawn_ephemeral_llm(_AGENT, "t-i", "demo", {"spawn_budget_usd": budget})
    extra = list(env["fake"].calls[0]["extra"])
    assert extra[extra.index("--max-budget-usd") + 1] == text


@pytest.mark.parametrize("timeout,expect", [
    (60, 60), (1200, 1200), ("900", 900), (900.0, 900), (60.9, 60)])
def test_good_timeouts_pass(env, timeout, expect):
    se.spawn_ephemeral_llm(_AGENT, "t-j", "demo", {"spawn_timeout_sec": timeout})
    got = env["fake"].calls[0]["timeout"]
    assert got == expect and type(got) is int


def test_live_callers_values_are_inside_the_caps():
    # ops/phase3_file_audit.py files 3.00 / 1200; agent7 files 0.10 / 60.
    assert se.MAX_SPAWN_BUDGET_USD >= 3.0
    assert se.MAX_SPAWN_TIMEOUT_SEC >= 1200
    assert se.DEFAULT_SPAWN_BUDGET_USD <= se.MAX_SPAWN_BUDGET_USD
    assert se.DEFAULT_SPAWN_TIMEOUT_SEC <= se.MAX_SPAWN_TIMEOUT_SEC


# ---------------------------------------------------------------- S144-T-812

@pytest.mark.parametrize("dirs", [
    "some/dir", ["ok", 5], ["--model"], ["-x"], [""], ["ok", None], {"a": 1}, 7,
    ["ok\nnext"],
], ids=repr)
def test_bad_additional_dirs_are_refused_before_any_spawn(env, dirs):
    with pytest.raises(se.EphemeralSpawnFailed, match="additional_dirs"):
        se.spawn_ephemeral_llm(_AGENT, "t-k", "demo", {"additional_dirs": dirs})
    assert env["fake"].calls == []


@pytest.mark.parametrize("dirs", [None, [], ()])
def test_empty_additional_dirs_add_nothing(env, dirs):
    se.spawn_ephemeral_llm(_AGENT, "t-l", "demo", {"additional_dirs": dirs})
    assert "--add-dir" not in list(env["fake"].calls[0]["extra"])


# ---------------------------------------------------------------- S144-T-813

def test_undecodable_charter_is_stub_not_wired(env, monkeypatch):
    charter = env["root"] / "charter.md"
    charter.write_bytes(b"\xff\xfe\x80 not utf-8")
    monkeypatch.setitem(se.AGENT_CHARTERS, _AGENT, charter)
    with pytest.raises(se.EphemeralStubNotWired, match="charter unreadable"):
        se.spawn_ephemeral_llm(_AGENT, "t-m", "demo", {})
    assert env["fake"].calls == []


# ---------------------------------------------------------------- S144-T-814

def test_uncaptured_streams_on_success_report_the_run(env):
    env["fake"].stdout = None
    env["fake"].stderr = None
    out = se.spawn_ephemeral_llm(_AGENT, "t-n", "demo", {})
    assert out["ok"] is True and out["result"] == {"raw_stdout": ""}


def test_uncaptured_streams_on_failure_raise_the_module_error(env):
    env["fake"].returncode = 2
    env["fake"].stdout = None
    env["fake"].stderr = None
    with pytest.raises(se.EphemeralSpawnFailed, match="claude exit 2"):
        se.spawn_ephemeral_llm(_AGENT, "t-o", "demo", {})


# ---------------------------------------------------------------- S144-T-815

def test_prompt_survives_a_non_json_payload_value():
    text = se._format_task_prompt("7", "t-p", "demo", {"where": Path("x") / "y"})
    assert "## Payload" in text and "y" in text


def test_spawn_docstring_names_no_deleted_helper():
    doc = se.spawn_ephemeral_llm.__doc__ or ""
    for stale in ("_build_spawn_env", "--model <AGENT_MODELS", "streamed to"):
        assert stale not in doc, stale
