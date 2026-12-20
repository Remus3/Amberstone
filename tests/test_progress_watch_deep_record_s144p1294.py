"""progress_watch reads a too-deep progress record or state file as unreadable (S144-P-1294).

tools/progress_watch.py reads every ops/loop/control/progress/*.json file in
three places, each wrapped in a try that caught (OSError, UnicodeDecodeError,
ValueError) or (OSError, ValueError):

- scan(), whose docstring promises "Never raises on file content";
- _load_state(), the watcher's own state file (corrupt = fresh baseline);
- reap(), the RM-728 reaper's read of each candidate row.

A too-deeply nested JSON document raises RecursionError, which ValueError
does not catch. One such file in the progress dir escaped scan() and ended
the whole watch pass: no task was classified and no alert went out, so a
single bad record silenced every stale-job alert. In the reaper the same
error ended the pass before any later row was marked or recycled.

The fix adds RecursionError to the three caught sets, so a too-deep file is
named malformed / held like any other unreadable file. Measured on CPython
3.14: json.loads("[" * 200000 + "]" * 200000) raises RecursionError. A plain
RuntimeError (a programming error) still surfaces: RecursionError is a
RuntimeError subclass, so no catch is widened to RuntimeError.
"""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "rc_tools_progress_watch_s144p1294", _ROOT / "tools" / "progress_watch.py")
pw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pw)

NOW = 1_800_000_000.0
_DEEP = "[" * 200000 + "]" * 200000


def _iso_utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def _plant(d: Path, stem: str, *, status="running", age_s=0.0, raw=None) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{stem}.json"
    if raw is None:
        raw = json.dumps({"task": stem, "pct": 40, "step": "planted", "eta_s": 600,
                          "status": status, "updated": _iso_utc(NOW - age_s)})
    p.write_text(raw, encoding="ascii", newline="\n")
    return p


class _Outbox:
    def __init__(self):
        self.sent = []

    def __call__(self, text, key):
        self.sent.append(key)


def test_the_deep_document_really_is_too_deep_for_json():
    # The premise: without this, the tests below would prove nothing.
    with pytest.raises(RecursionError):
        json.loads(_DEEP)


def test_scan_names_a_too_deep_record_malformed_and_still_reads_the_rest(tmp_path):
    d = tmp_path / "progress"
    _plant(d, "good", age_s=10)
    _plant(d, "deep", raw=_DEEP)
    tasks, malformed, seen, state = pw.scan(d, NOW)
    assert seen == 2 and state == "ok"
    assert [m["file"] for m in malformed] == ["deep.json"]
    assert malformed[0]["reason"].startswith("RecursionError")
    verdicts = {t["task"]: t["verdict"] for t in tasks}
    assert verdicts == {"deep": "malformed", "good": "running"}


def test_run_still_alerts_a_stale_job_beside_a_too_deep_record(tmp_path):
    d, s = tmp_path / "progress", tmp_path / "runtime" / "progress_watch.json"
    _plant(d, "slow", age_s=10)
    pw.run(progress_dir=d, state_path=s, now=NOW, send=_Outbox())   # baseline
    _plant(d, "slow", age_s=2 * 600 + 60)                            # now stale
    _plant(d, "deep", raw=_DEEP)
    box = _Outbox()
    rep = pw.run(progress_dir=d, state_path=s, now=NOW, send=box)
    assert "progress_watch:slow:stale" in box.sent
    assert "progress_watch:deep:malformed" in box.sent
    assert rep["files_read"] == 1


def test_a_too_deep_state_file_is_a_fresh_baseline_not_a_crash(tmp_path):
    d, s = tmp_path / "progress", tmp_path / "runtime" / "progress_watch.json"
    _plant(d, "job", status="failed")
    s.parent.mkdir(parents=True)
    s.write_text(_DEEP, encoding="ascii", newline="\n")
    box = _Outbox()
    rep = pw.run(progress_dir=d, state_path=s, now=NOW, send=box)
    assert rep["baseline"] is True and rep["state_reset"] is True
    assert box.sent == []
    assert isinstance(json.loads(s.read_text(encoding="ascii")), dict)


def test_reap_holds_a_too_deep_row_and_still_marks_the_next(tmp_path):
    d = tmp_path / "ops" / "loop" / "control" / "progress"
    _plant(d, "a-deep", raw=_DEEP)
    p = _plant(d, "b-dead", age_s=2 * 600 + 60)
    rep = pw.reap(progress_dir=d, root=tmp_path, now=NOW, apply=True,
                  recycle=lambda _p: pytest.fail("nothing is old enough to recycle"),
                  alive=lambda _owner: False)
    assert {"file": "a-deep.json", "why": "unreadable (RecursionError)"} in rep["held"]
    assert rep["marked"] == ["b-dead"]
    assert json.loads(p.read_text(encoding="ascii"))["status"] == "failed"


def test_scan_deep_but_legal_record_is_still_read(tmp_path):
    # Near-miss positive control: nesting json CAN parse is not refused.
    d = tmp_path / "progress"
    doc = {"task": "nest", "pct": 1, "step": "x", "eta_s": 600, "status": "running",
           "updated": _iso_utc(NOW), "extra": json.loads("[" * 50 + "]" * 50)}
    _plant(d, "nest", raw=json.dumps(doc))
    tasks, malformed, _seen, _state = pw.scan(d, NOW)
    assert malformed == [] and tasks[0]["verdict"] == "running"


def test_scan_plain_runtime_error_still_surfaces(tmp_path, monkeypatch):
    d = tmp_path / "progress"
    _plant(d, "job", age_s=10)

    def bug(*_a, **_k):
        raise RuntimeError("programming error")

    monkeypatch.setattr(pw, "classify", bug)
    with pytest.raises(RuntimeError) as info:
        pw.scan(d, NOW)
    assert type(info.value) is RuntimeError
