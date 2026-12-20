"""S144-P-1284: two hand-editable lane control files read through a BOM.

`ops/loop/lane_backoff.read_json` reads a lane's back-off state file, which the module
docstring says may be hand-edited ("a hand-edited or mangled state field reads as its
default"). PowerShell 5.1 `Set-Content -Encoding UTF8` and Notepad write a UTF-8 BOM, and
json.loads raises ValueError on a str that starts with U+FEFF, so a BOM state file read as
{}: a skipping lane whose streak then broke logged no "resume" line and its stale state
file stayed on disk; an ongoing episode restarted its skip count. A state file nested past
the JSON recursion limit raised RecursionError out of every check (never rewritten).

`ops/loop/lane_launcher.resolve_worktree_base` reads the per-host, hand-edited
`ops/lane_worktrees.json`; a BOM there dropped the operator's `base` silently and the lane
worktrees resolved to the sidecar or `<repo parent>` fallback instead.
"""
from __future__ import annotations

import json
from pathlib import Path

from ops.loop import lane_backoff
from ops.loop import lane_launcher as launcher

BOM = b"\xef\xbb\xbf"


def _cyc(n, own=0):
    return {"cycle": n, "run_id": f"s144d{n:03d}-abc", "outcome": "completed",
            "own_commits": own, "new_commits": own}


def _write_cycles(path: Path, recs) -> Path:
    path.write_bytes("".join(json.dumps(r) + "\n" for r in recs).encode("ascii"))
    return path


def _ledger(path: Path) -> list:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="ascii").splitlines() if ln]


def test_read_json_reads_a_bom_led_state_file(tmp_path):
    p = tmp_path / "s.json"
    p.write_bytes(BOM + b'{"skipping": true, "skips": 4}')
    assert lane_backoff.read_json(p) == {"skipping": True, "skips": 4}


def test_read_json_keeps_its_defaults(tmp_path):
    """Positive controls: absent, junk and non-object still read {}; a plain file reads."""
    assert lane_backoff.read_json(tmp_path / "absent.json") == {}
    junk = tmp_path / "junk.json"
    junk.write_bytes(b"{not json")
    assert lane_backoff.read_json(junk) == {}
    arr = tmp_path / "arr.json"
    arr.write_bytes(BOM + b"[1, 2]")
    assert lane_backoff.read_json(arr) == {}
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"\xff\xfe{}")
    assert lane_backoff.read_json(bad) == {}
    plain = tmp_path / "plain.json"
    plain.write_bytes(b'{"run_id": "x"}')
    assert lane_backoff.read_json(plain) == {"run_id": "x"}


def test_read_json_reads_a_deeply_nested_state_file_as_empty(tmp_path):
    """json.loads raises RecursionError (not ValueError) past the nesting limit; it
    escaped read_json and so every check() raised while the file stayed as it was."""
    p = tmp_path / "s.json"
    p.write_bytes(b"[" * 200000 + b"]" * 200000)
    assert lane_backoff.read_json(p) == {}


def test_a_bom_skipping_state_resumes_with_a_line_and_is_dropped(tmp_path):
    """The end-to-end defect: a hand-saved (BOM) skipping state read as {}, so when the
    streak broke check() returned early - no resume line, and the stale file stayed."""
    cycles = _write_cycles(tmp_path / "c.jsonl", [_cyc(1), _cyc(2), _cyc(3)])
    state = tmp_path / "s.json"
    ledger = tmp_path / "l.jsonl"
    out = lane_backoff.check(tmp_path, "ds", cycles_path=cycles, state_path=state, ledger_path=ledger,
                   now=1.0, git_blobs=lambda *_a, **_k: {})
    assert out["skip"] is True
    assert out["event"] == "skip"
    # the operator re-saves the state file by hand with a BOM
    state.write_bytes(BOM + state.read_bytes())
    _write_cycles(cycles, [_cyc(1), _cyc(2), _cyc(3), _cyc(4, own=1)])
    out = lane_backoff.check(tmp_path, "ds", cycles_path=cycles, state_path=state, ledger_path=ledger,
                   now=2.0, git_blobs=lambda *_a, **_k: {})
    assert out == {"skip": False, "reason": "", "event": "resume"}
    assert [r["event"] for r in _ledger(ledger)] == ["skip", "resume"]
    assert not state.exists()


def test_a_bom_state_keeps_its_skip_episode(tmp_path):
    """An ongoing episode re-read through a BOM keeps its count and logs no second line
    inside the relog hour."""
    cycles = _write_cycles(tmp_path / "c.jsonl", [_cyc(1), _cyc(2), _cyc(3)])
    state = tmp_path / "s.json"
    ledger = tmp_path / "l.jsonl"
    lane_backoff.check(tmp_path, "ds", cycles_path=cycles, state_path=state, ledger_path=ledger,
             now=1.0, git_blobs=lambda *_a, **_k: {})
    state.write_bytes(BOM + state.read_bytes())
    out = lane_backoff.check(tmp_path, "ds", cycles_path=cycles, state_path=state, ledger_path=ledger,
                   now=2.0, git_blobs=lambda *_a, **_k: {})
    assert out["skip"] is True
    assert out["event"] is None
    assert json.loads(state.read_bytes())["skips"] == 2
    assert [r["event"] for r in _ledger(ledger)] == ["skip"]


def test_worktree_base_reads_a_bom_led_config(tmp_path):
    cfg = tmp_path / "lane_worktrees.json"
    cfg.write_bytes(BOM + json.dumps({"base": str(tmp_path / "from_cfg")}).encode("ascii"))
    got = launcher.resolve_worktree_base(env={}, config=cfg, repo_root=Path(launcher.REPO_ROOT))
    assert got == tmp_path / "from_cfg"


def test_worktree_base_plain_config_still_reads(tmp_path):
    """Positive control: the no-BOM config resolves exactly as before."""
    cfg = tmp_path / "lane_worktrees.json"
    cfg.write_bytes(json.dumps({"base": str(tmp_path / "plain")}).encode("ascii"))
    got = launcher.resolve_worktree_base(env={}, config=cfg, repo_root=Path(launcher.REPO_ROOT))
    assert got == tmp_path / "plain"
