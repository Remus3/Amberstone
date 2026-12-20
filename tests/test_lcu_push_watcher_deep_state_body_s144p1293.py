"""lcu_push_watcher._fetch_state treats a too-deep /api/state body as unreadable (S144-P-1293).

_fetch_state is the best-effort context read _emit makes before it writes a
finalized A1 verdict. It caught (OSError, ValueError, HTTPException) around
json.loads of the dashboard body, but a too-deeply nested body raises
RecursionError, which ValueError does not catch. That escaped _fetch_state,
then _emit, BEFORE the verdict jsonl and markdown were written, so the
watcher lost the one verdict it exists to record and its poll loop died.

The fix adds RecursionError to the caught set, so a too-deep body reads as
None like any other unreadable body. Measured on CPython 3.14:
json.loads("[" * 200000 + "]" * 200000) raises RecursionError. A plain
RuntimeError (a programming error) still surfaces: RecursionError is a
RuntimeError subclass, so the catch must not be widened to RuntimeError.
"""
from __future__ import annotations

import json

import pytest

import tools.lcu_push_watcher as w
from tests._module_view import bind_urlopen

_DEEP = b"[" * 200000 + b"]" * 200000


class _Resp:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _serve(monkeypatch, body: bytes) -> None:
    assert bind_urlopen(monkeypatch, w, lambda *_a, **_k: _Resp(body)) >= 1


def test_the_deep_body_really_is_too_deep_for_json():
    # The premise: without this, the tests below would prove nothing.
    with pytest.raises(RecursionError):
        json.loads(_DEEP.decode("ascii"))


def test_fetch_state_too_deep_body_is_none(monkeypatch):
    _serve(monkeypatch, _DEEP)
    assert w._fetch_state() is None


def test_fetch_state_deep_but_legal_object_is_still_returned(monkeypatch):
    # Near-miss positive control: nesting json CAN parse is not refused.
    body = b'{"mode_key": "aram", "x": ' + b"[" * 50 + b"]" * 50 + b"}"
    _serve(monkeypatch, body)
    state = w._fetch_state()
    assert isinstance(state, dict) and state["mode_key"] == "aram"


def test_fetch_state_plain_runtime_error_still_surfaces(monkeypatch):
    def bug(*_a, **_k):
        raise RuntimeError("programming error")

    bind_urlopen(monkeypatch, w, bug)
    with pytest.raises(RuntimeError) as info:
        w._fetch_state()
    assert type(info.value) is RuntimeError


def test_emit_still_writes_both_verdict_files_on_a_too_deep_state_body(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "_VERDICT_MD", tmp_path / "v.md")
    monkeypatch.setattr(w, "_VERDICT_JSONL", tmp_path / "v.jsonl")
    monkeypatch.setattr(w.operator_notify, "notify", lambda *_a, **_k: (True, "held"))
    _serve(monkeypatch, _DEEP)
    rec = {"verdict": "PASS", "restart_reason": "port_change", "port_before": 1,
           "port_after": 2, "champion": None, "mode": None, "matched": ["m"]}
    w._emit(rec)
    assert (tmp_path / "v.md").read_text(encoding="utf-8").startswith("# LCU push watcher")
    row = json.loads((tmp_path / "v.jsonl").read_text(encoding="utf-8"))
    assert row["verdict"] == "PASS"
    assert row["mode"] is None and row["champion"] is None
