"""RM-2208: placing a bypass charges the session's scan budget.

`_bypass_targets` walks were charged to nothing, so one sub-agent command
could run the Stop hook past its 30 s limit and lose that Stop's report. Past
the budget a command is placed nowhere, [None], which `_bypass_hits_rc` counts
(fail closed): a bypass is reported, never dropped.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tests._timing_budget import fleet_test_guard
from tools import stop_claim_gate as gate

# The two commands the s197 landing verifier measured: 4096 and 16397 target
# walks, 9.9 s and 38 s on an idle box.
_POWERSHELL = (
    "function Invoke-C { param($m) $global:LASTEXITCODE=0; "
    "git commit --no-verify -m $m }; $a, $b = 'x','y'; Invoke-C $a; "
    "$s = $(git status)")
_CONTRIVED = "f() ( x=$(echo a; echo b); local C='git -C ../rc commit -n'; $C ); f"
_OLD_WALKS = {_POWERSHELL: 4096, _CONTRIVED: 16397}

_CHEAP = [
    "git commit --no-verify -m x",
    "git -C ../other commit -n -m x",
    "cd ../other && git push --no-verify",
    "C='git -C ../other commit -n'; $C",
    "bash -c 'git -C ../other commit --no-verify -m x'",
    # A layer inside this one drops a None its own walk placed (S144-Q-414).
    'f(){ cd "$1"; git commit -n; }; f ../other',
    "f(){ git -C ../other commit $1; }; f -n",
]


@pytest.fixture
def repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True)
    return tmp_path


@pytest.fixture
def walks(monkeypatch):
    """Count the target walks made."""
    made = []
    real = gate._bypass_targets_once

    def counted(command, cwd):
        made.append(command)
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_once", counted)
    return made


def _findings(repos, *commands, spent=0):
    sub = {"bypass": [("agent", c, (repos / "caller").as_posix(), str(i))
                      for i, c in enumerate(commands)],
           "scan_chars": spent}
    return [f["quote"] for f in gate._bypass_findings(
        sub, None, gate._git_common_dir(repos / "rc"))]


def _placed_with(command, cwd, used):
    """(answer, characters charged) of COMMAND in a scan that used USED."""
    scan = [used]
    token = gate._SCAN_CHARS.set(scan)
    try:
        return gate._bypass_targets(command, cwd), scan[0] - used
    finally:
        gate._SCAN_CHARS.reset(token)


@pytest.mark.parametrize("command", _CHEAP)
def test_every_target_walk_is_charged(command, repos, walks):
    cwd = (repos / "caller").as_posix()
    plain = gate._bypass_targets(command, cwd)
    made = len(walks)
    answer, charged = _placed_with(command, cwd, 0)
    assert answer == plain
    assert len(walks) == 2 * made
    per_walk = (gate.TARGET_WALK_CHARS[1]
                + gate.TARGET_WALK_READS * len(command))
    assert charged >= made * per_walk > 0


@pytest.mark.parametrize("command", [*_CHEAP, _POWERSHELL, _CONTRIVED])
def test_a_spent_budget_still_reports_the_bypass(command, repos, walks):
    quoted = [command[:300]]
    assert _findings(repos, command, spent=gate.SCAN_CHARS_MAX) == quoted
    assert walks == []


@pytest.mark.parametrize("command", _CHEAP)
def test_a_budget_spent_at_any_point_gives_none_or_the_whole_answer(
        command, repos):
    """A partial answer could hide a target, so there is none."""
    cwd = (repos / "caller").as_posix()
    whole, cost = _placed_with(command, cwd, 0)
    cut = 0
    for part in range(61):
        used = gate.SCAN_CHARS_MAX - cost * part // 60
        answer, _ = _placed_with(command, cwd, used)
        assert answer in ([None], whole), (part, answer)
        cut += answer != whole
    # Ending a call early leaves no reading mode behind.
    assert _placed_with(command, cwd, 0) == (whole, cost)
    # Positive control: the budget did end the call part way.
    assert cut or whole == [None]


@pytest.mark.parametrize("command", [_POWERSHELL, _CONTRIVED])
def test_the_measured_commands_stop_inside_the_budget(command, repos, walks):
    assert _findings(repos, command) == [command]
    assert 0 < len(walks) < _OLD_WALKS[command] / 3, len(walks)


def test_a_long_command_gets_fewer_walks(repos, walks):
    """A walk costs time with its command's length, so it charges for it."""
    pad = "\n".join(f"echo 'line {i}' > out{i}.txt; git status"
                    for i in range(110))
    assert len(_findings(repos, f"{_POWERSHELL}\n{pad}")) == 1
    assert 0 < len(walks) < 200, len(walks)


def test_both_measured_commands_finish_inside_the_hook_limit(repos):
    start = time.perf_counter()
    assert _findings(repos, _POWERSHELL, _CONTRIVED) == [_POWERSHELL, _CONTRIVED]
    elapsed = time.perf_counter() - start
    # 7.5 s on a full box; 48 s idle before. The hook has 30 s.
    assert elapsed < min(fleet_test_guard.budget(15.0), 30.0), elapsed


def test_one_budget_covers_every_command_of_a_session(repos, walks, monkeypatch):
    elsewhere = "git -C ../other commit -n -m x"
    assert _findings(repos, elsewhere) == []
    monkeypatch.setattr(gate, "SCAN_CHARS_MAX", 200_000)
    walks.clear()
    # _CONTRIVED uses it up, so the next command cannot be placed.
    assert _findings(repos, _CONTRIVED, elsewhere) == [_CONTRIVED, elsewhere]
    assert elsewhere not in walks


def test_the_findings_go_on_from_what_the_scan_used(repos, monkeypatch):
    """Through subagent_evidence: the scan's walks are not free again."""
    elsewhere = "git -C ../other commit -n -m x"
    transcript = repos / "s.jsonl"
    transcript.write_text("{}\n", encoding="utf-8")
    agents = repos / "s" / "subagents"
    agents.mkdir(parents=True)
    rows = [
        {"cwd": (repos / "caller").as_posix(), "message": {"content": [
            {"type": "tool_use", "id": "t1", "name": "Bash",
             "input": {"command": elsewhere}}]}},
        {"message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
    ]
    (agents / "agent-a1.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    rc_common = gate._git_common_dir(repos / "rc")
    sub = gate.subagent_evidence(str(transcript))
    assert [b[1] for b in sub["bypass"]] == [elsewhere]
    assert sub["scan_chars"] > 0
    assert gate._bypass_findings(sub, None, rc_common) == []
    monkeypatch.setattr(gate, "SCAN_CHARS_MAX", sub["scan_chars"])
    assert len(gate._bypass_findings(sub, None, rc_common)) == 1
    assert gate._SCAN_CHARS.get() is None


def test_an_unplaced_target_counts(repos, monkeypatch):
    rc_common = gate._git_common_dir(repos / "rc")
    monkeypatch.setattr(gate, "_bypass_targets", lambda _c, _d: [None])
    assert gate._bypass_hits_rc("git status", None, rc_common) is True


def test_outside_a_scan_there_is_no_budget(repos, monkeypatch):
    cwd = (repos / "caller").as_posix()
    monkeypatch.setattr(gate, "SCAN_CHARS_MAX", 0)
    answer = gate._bypass_targets("git -C ../other commit -n", cwd)
    assert [Path(t).name for t in answer] == ["other"]
