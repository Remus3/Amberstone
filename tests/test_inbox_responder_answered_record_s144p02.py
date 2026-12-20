"""S144-P-02: an answered record that cannot be read is never replaced or read as empty.

tools/inbox_responder.py keeps the list of notes already answered. Two faults
made a damaged list worse than a missing one:

- record_responded read an unreadable record as an empty one and wrote the new
  name over it. Every earlier name was lost, so the next tick would answer the
  whole back catalogue.
- _answered read a record with no usable `answered` list as "nothing answered
  yet" (an object without the key, a string), or raised (a list, a null).

Now only a missing file means "nothing answered". Anything else that does not
hold a list of names is unreadable: the tick answers nothing, the delivery
stops before a byte reaches a sibling, and the file is left as it is. The
runner names the fault instead of reporting an empty inbox. A byte order mark
is accepted, because deleting one entry by hand is a sanctioned operator act.

No process, no live inbox: tmp roots only.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import inbox_responder as decider  # noqa: E402
from tools import inbox_responder_runner as runner  # noqa: E402

OLD = "2026-09-07-1800-from-RSC-old.md"
NEW = "2026-09-07-1900-from-RSC-new.md"

_DEEP = b"[" * 200000 + b"]" * 200000

UNREADABLE = {
    "cut-off": b'{"answered": ["' + OLD.encode("ascii"),
    "empty-file": b"",
    "zero-bytes": b"\x00" * 64,
    "bad-byte": b'{"answered": ["\xff"]}',
    "too-deep": _DEEP,
    "top-level-list": json.dumps([OLD]).encode("ascii"),
    "top-level-null": b"null",
    "no-answered-key": b"{}",
    "answered-null": b'{"answered": null}',
    "answered-string": json.dumps({"answered": OLD}).encode("ascii"),
    "answered-object": json.dumps({"answered": {OLD: 1}}).encode("ascii"),
    "entry-not-a-string": json.dumps({"answered": [OLD, 5]}).encode("ascii"),
    "entry-unhashable": json.dumps({"answered": [[OLD]]}).encode("ascii"),
}


def _record(root: Path, blob: bytes) -> Path:
    path = decider.responder_state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    return path


def _inbox(root: Path, *names: str) -> Path:
    box = root / "moon_sync_inbox"
    box.mkdir()
    for name in names:
        (box / name).write_bytes(b"body")
    return box


@pytest.fixture(params=sorted(UNREADABLE))
def damaged(request, tmp_path):
    return _record(tmp_path, UNREADABLE[request.param])


# --- the decider -------------------------------------------------------------


def test_a_damaged_record_is_never_replaced(damaged, tmp_path):
    before = damaged.read_bytes()
    with pytest.raises(RuntimeError, match="not replaced"):
        decider.record_responded(tmp_path, NEW)
    assert damaged.read_bytes() == before
    assert [p.name for p in damaged.parent.iterdir()] == [damaged.name]


def test_a_damaged_record_leaves_nothing_pending(damaged, tmp_path):
    box = _inbox(tmp_path, OLD, NEW)
    assert decider.pending_notes(box, tmp_path, participants=("RSC",)) == []


def test_a_locked_record_is_not_a_missing_one(tmp_path, monkeypatch):
    path = _record(tmp_path, json.dumps({"answered": [OLD]}).encode("ascii"))
    before = path.read_bytes()
    real = Path.read_text

    def locked(self, *args, **kwargs):
        if self == path:
            raise PermissionError(13, "Access is denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", locked)
    # A lock can hide the file from exists() too, which used to read as absent.
    monkeypatch.setattr(Path, "exists", lambda self, **_kw: False)
    box = _inbox(tmp_path, OLD)
    assert decider.pending_notes(box, tmp_path, participants=("RSC",)) == []
    with pytest.raises(RuntimeError, match="not replaced"):
        decider.record_responded(tmp_path, NEW)
    assert path.read_bytes() == before


def test_a_missing_record_still_means_nothing_answered(tmp_path):
    box = _inbox(tmp_path, OLD)
    assert decider.pending_notes(box, tmp_path, participants=("RSC",)) == [OLD]
    decider.record_responded(tmp_path, OLD)
    assert decider.pending_notes(box, tmp_path, participants=("RSC",)) == []


def test_an_empty_list_is_a_good_record(tmp_path):
    path = _record(tmp_path, b'{"answered": []}')
    box = _inbox(tmp_path, OLD)
    assert decider.pending_notes(box, tmp_path, participants=("RSC",)) == [OLD]
    decider.record_responded(tmp_path, NEW)
    assert json.loads(path.read_bytes()) == {"answered": [NEW]}


def test_a_record_saved_by_hand_with_a_byte_order_mark_is_read(tmp_path):
    path = _record(tmp_path, b"\xef\xbb\xbf" + json.dumps({"answered": [OLD]}).encode("ascii"))
    box = _inbox(tmp_path, OLD, NEW)
    assert decider.pending_notes(box, tmp_path, participants=("RSC",)) == [NEW]
    decider.record_responded(tmp_path, NEW)
    assert json.loads(path.read_bytes()) == {"answered": sorted([OLD, NEW])}


# --- the runner --------------------------------------------------------------


def test_delivery_stops_before_a_byte_reaches_the_sibling(tmp_path):
    path = _record(tmp_path, UNREADABLE["cut-off"])
    before = path.read_bytes()
    dest = tmp_path / "sibling_inbox"
    dest.mkdir()
    result = SimpleNamespace(root=tmp_path, cycle_id="c1", agreement_id="a" * 12,
                             sender="RSC", ts="T", dry=False)
    with pytest.raises(RuntimeError, match="not replaced"):
        runner._deliver(result, dest, "reply.md", "body\n", NEW, {}, None, datetime.now())
    assert list(dest.iterdir()) == []
    assert path.read_bytes() == before
    assert not runner.deliveries_path(tmp_path).exists()
    # The reply itself is kept: the outbox copy is written first.
    assert (runner.outbox_dir(tmp_path, "c1") / "reply.md").read_bytes() == b"body\n"


def _cycle(monkeypatch, root: Path, inbox: Path) -> tuple:
    """Return (termination, detail) of one run_once over the real note listing."""
    monkeypatch.setattr(runner, "load_agreement", lambda root, participants, now: (
        {"counterparties": ["RSC"], "grammar": runner.GRAMMAR_A5, "hop_budget": 1,
         "note": "n", "window_open": "x", "window_close": "y"}, None))
    monkeypatch.setattr(runner, "window_open", lambda rec, ts: True)
    monkeypatch.setattr(runner, "agreement_id_of", lambda rec: "a" * 12)
    seen = {}

    def _terminate(result, termination, detail, **_kw):
        seen["t"] = (termination, detail)
        return result

    def _never(*_args, **_kwargs):
        raise AssertionError("the cycle went past the pending gate")

    monkeypatch.setattr(runner, "_terminate", _terminate)
    monkeypatch.setattr(runner, "_finish", lambda result: result)
    monkeypatch.setattr(runner, "attempts_of", _never)
    runner.run_once(cycle_id="c", root=root, repo_root=root, inbox=inbox,
                    participants={"RSC": root}, spawner=_never, parent_env={},
                    now=datetime.now, measure_runner=_never, export=None, slot_root=None,
                    config=runner.RunnerConfig(), dry=False, log_root=root)
    return seen["t"]


def test_the_runner_names_a_damaged_record(damaged, tmp_path, monkeypatch):
    assert damaged.exists()
    box = _inbox(tmp_path, OLD)
    assert _cycle(monkeypatch, tmp_path, box) == ("runner-failed", "answered-record-unreadable")


def test_the_runner_still_reports_an_empty_inbox(tmp_path, monkeypatch):
    _record(tmp_path, json.dumps({"answered": [OLD]}).encode("ascii"))
    box = _inbox(tmp_path, OLD)
    assert _cycle(monkeypatch, tmp_path, box) == ("empty", "none_pending")
