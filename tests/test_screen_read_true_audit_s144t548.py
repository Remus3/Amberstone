"""s144 true-audit cycle 548 - dashboard/_screen_read.py (the SCREEN READ pill).

Each test drives the REAL ScreenReadVision reader (no stubbed read()) with the
Anthropic SDK, the :8889 frame fetch and the cost tracker replaced, so the
error code the pill shows is the one a live click would produce.

- S144-T-2162: no Anthropic key. read_api_key() never raises (it returns ""),
  so the old "build raised -> no_api_key" branch was unreachable for a missing
  key: the reader fetched a frame, sent an empty key to Sonnet, the auth error
  was swallowed inside _extract() and the pill said "no live frame - is a game
  running?". Now the reader refuses before any frame fetch -> no_api_key.
- S144-T-2163: a failed Sonnet call (API error, budget block, unparseable
  reply) returned None from _extract(), which read() passes straight through,
  so it too was reported as no_fresh_frame. Now it is vision_failed, and the
  raw API error text never reaches the doc.
- S144-T-2164: a non-str "note" (dict, list, number, bool) was str()-ed and
  shown on the pill as a Python repr ("{'a': 1}", "True"). Now empty_note.
- S144-T-2165: the note is a one-liner: whitespace runs (newlines, tabs)
  collapse to one space, control / format characters (NUL, U+202E) drop, and
  the cap never leaves a trailing space.
"""
from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from unittest import mock

import pytest

from dashboard import _screen_read

SECRET = "sk-ant-test-0000-not-a-real-key"  # rc-credential-scan: allow-fixture


class _Messages:
    def __init__(self, reply=None, raises=None):
        self.reply = reply
        self.raises = raises
        self.calls = 0

    def create(self, **_kw):
        self.calls += 1
        if self.raises is not None:
            raise self.raises
        return SimpleNamespace(content=[SimpleNamespace(text=self.reply)], usage=None)


def _client_factory(messages):
    def _make(api_key=None, base_url=None):
        return SimpleNamespace(api_key=api_key, base_url=base_url, messages=messages)
    return _make


@pytest.fixture
def harness(monkeypatch):
    """Real reader, fake SDK / frame / budget. Returns a configurator."""
    import anthropic

    from core import cost_tracker
    from modes import shared_vision

    state = SimpleNamespace(frames=0, messages=_Messages(reply='{"note": "x"}'),
                            frame="aGVsbG8=", allow=True)

    def _capture():
        state.frames += 1
        return state.frame

    tracker = SimpleNamespace(allow_call=lambda: state.allow,
                              record_call=lambda **_kw: None)
    monkeypatch.setattr(shared_vision, "_capture_screen", _capture)
    monkeypatch.setattr(cost_tracker, "get_tracker", lambda: tracker)

    def configure(*, key=SECRET, reply=None, raises=None):
        state.messages = _Messages(reply=reply, raises=raises)
        monkeypatch.setattr(anthropic, "Anthropic", _client_factory(state.messages))
        reader = _screen_read.ScreenReadVision(key)
        monkeypatch.setattr(_screen_read, "_build_reader", lambda: reader)
        return state

    return configure


# -- S144-T-2162: a missing key is no_api_key, before any frame fetch --------

@pytest.mark.parametrize("key", ["", "   "])
def test_missing_key_is_no_api_key_without_a_frame_fetch(harness, key):
    st = harness(key=key, reply='{"note": "x"}')
    out = _screen_read.run_screen_read()
    assert out["status"] == "error"
    assert out["error"] == "no_api_key"
    assert st.frames == 0, "a missing key must not fetch a frame"
    assert st.messages.calls == 0, "a missing key must not reach Sonnet"


def test_missing_key_end_to_end_through_build_reader(monkeypatch):
    """The production _build_reader with no key anywhere answers no_api_key."""
    import anthropic

    from coaches import _base_coach
    from modes import shared_vision

    frames = []
    monkeypatch.setattr(_base_coach, "read_api_key", lambda *a, **k: "")
    monkeypatch.setattr(anthropic, "Anthropic", _client_factory(_Messages(reply="{}")))
    monkeypatch.setattr(shared_vision, "_capture_screen", lambda: frames.append(1) or "aGk=")
    out = _screen_read.run_screen_read()
    assert out["error"] == "no_api_key"
    assert frames == []


# -- S144-T-2163: a failed Sonnet call is vision_failed ----------------------

def test_api_error_is_vision_failed_not_no_fresh_frame(harness, caplog):
    raw = "Error code: 400 - credit balance is too low"
    harness(raises=RuntimeError(raw))
    with caplog.at_level(logging.DEBUG):
        out = _screen_read.run_screen_read()
    assert out["status"] == "error"
    assert out["error"] == "vision_failed"
    assert raw not in json.dumps(out)


def test_budget_block_is_vision_failed(harness):
    st = harness(reply='{"note": "x"}')
    st.allow = False
    out = _screen_read.run_screen_read()
    assert out["error"] == "vision_failed"
    assert st.messages.calls == 0


@pytest.mark.parametrize("reply", ["not json at all", "", "```json\n{bad\n```"])
def test_unparseable_reply_is_vision_failed(harness, reply):
    harness(reply=reply)
    assert _screen_read.run_screen_read()["error"] == "vision_failed"


def test_no_frame_is_still_no_fresh_frame(harness):
    st = harness(reply='{"note": "x"}')
    st.frame = None
    out = _screen_read.run_screen_read()
    assert out["error"] == "no_fresh_frame"
    assert st.messages.calls == 0


def test_ok_reply_through_the_real_reader(harness):
    harness(reply='{"note": "Ward the river before drake"}')
    out = _screen_read.run_screen_read()
    assert out["status"] == "ok"
    assert out["text"] == "Ward the river before drake"
    assert out["error"] is None


@pytest.mark.parametrize("reply", ['["a list"]', '"a bare string"', "42", "true"])
def test_non_object_reply_is_empty_note(harness, reply):
    """Sonnet answered but not with an object: empty_note, never a crash."""
    harness(reply=reply)
    out = _screen_read.run_screen_read()
    assert out["status"] == "error"
    assert out["error"] == "empty_note"


@pytest.mark.parametrize("reply", ['["a list"]', "42"])
def test_extract_maps_a_non_object_to_an_empty_dict(harness, reply):
    """The override's own contract: _extract hands back a dict or raises."""
    harness(reply=reply)
    reader = _screen_read._build_reader()
    assert reader._extract("aGk=") == {}


def test_null_reply_is_vision_failed(harness):
    """A JSON null is no result at all - the call produced nothing usable."""
    harness(reply="null")
    assert _screen_read.run_screen_read()["error"] == "vision_failed"


def test_key_never_reaches_the_doc_or_the_log(harness, caplog):
    harness(raises=RuntimeError("upstream refused the request"))
    with caplog.at_level(logging.DEBUG):
        out = _screen_read.run_screen_read()
    assert SECRET not in json.dumps(out)
    assert SECRET not in caplog.text


# -- S144-T-2164: a non-str note is empty_note, never a repr -----------------

def _stub(raw):
    r = mock.MagicMock()
    r.read.return_value = raw
    return r


@pytest.mark.parametrize("note", [{"a": 1}, ["x", "y"], 42, 3.5, True, ["", ""]])
def test_non_str_note_is_empty_note(note):
    with mock.patch.object(_screen_read, "_build_reader", return_value=_stub({"note": note})):
        out = _screen_read.run_screen_read()
    assert out["status"] == "error"
    assert out["error"] == "empty_note"
    assert out["text"] == ""


# -- S144-T-2165: the note is one clean line ---------------------------------

@pytest.mark.parametrize(("note", "want"), [
    ("Back\n\noff\t now", "Back off now"),
    ("Hold\x00 wave\u202e here", "Hold wave here"),
    ("  \u200bspaced   out\r\n", "spaced out"),
    ("Push \u200b now", "Push now"),
    ("\x00\x01\u202e", None),
])
def test_note_is_one_clean_line(note, want):
    with mock.patch.object(_screen_read, "_build_reader", return_value=_stub({"note": note})):
        out = _screen_read.run_screen_read()
    if want is None:
        assert out["error"] == "empty_note"
    else:
        assert out["status"] == "ok"
        assert out["text"] == want


def test_cap_never_ends_on_whitespace():
    note = "word " * 100
    with mock.patch.object(_screen_read, "_build_reader", return_value=_stub({"note": note})):
        out = _screen_read.run_screen_read()
    assert out["status"] == "ok"
    assert 0 < len(out["text"]) <= _screen_read._TEXT_CAP
    assert out["text"] == out["text"].strip()


def test_cap_is_exact_on_a_long_unbroken_note():
    note = "a" * 1000
    with mock.patch.object(_screen_read, "_build_reader", return_value=_stub({"note": note})):
        out = _screen_read.run_screen_read()
    assert out["text"] == "a" * _screen_read._TEXT_CAP
