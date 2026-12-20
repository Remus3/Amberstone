"""One unreadable message or reply never ends the phase watcher's session.

S144-P-1342. ``json.loads`` raises RecursionError, not ValueError, on JSON
nested too deep, and ``int`` raises OverflowError on the float a ``1e999``
literal becomes. Either one left the message reader of tools/phase_watcher.py
and closed the LCU socket. An upload reply that is not JSON left
``handle_event`` after the debounce slot was spent, so the second monitor and
the sidecar of that phase were lost.
"""
from __future__ import annotations

import http.client
import importlib.util
import io
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

_WATCHER = Path(__file__).resolve().parents[1] / "tools" / "phase_watcher.py"
_DEEP = "[" * 200_000
_LOBBY = "/lol-lobby/v2/lobby"
_GAMEFLOW = "/lol-gameflow/v1/gameflow-phase"


@pytest.fixture
def watcher() -> ModuleType:
    """Load a fresh copy, so the queue-id cache starts empty."""
    spec = importlib.util.spec_from_file_location("_phase_watcher_s144p1342", _WATCHER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _event(topic: str, data_json: str) -> str:
    return f'[8, "OnJsonApiEvent", {{"uri": "{topic}", "eventType": "Update", "data": {data_json}}}]'


def _monitors() -> list[dict]:
    return [
        {"b64": "AA==", "format": "jpeg", "width": 1920, "height": 1080, "monitor": "game"},
        {"b64": "AA==", "format": "jpeg", "width": 1920, "height": 1280, "monitor": "dashboard"},
    ]


class _CutShort(io.BytesIO):
    """An open response whose connection closes before the whole body arrives."""

    def read(self, _size: int | None = -1) -> bytes:
        raise http.client.IncompleteRead(b"{")


def test_the_deep_text_is_a_recursion_error() -> None:
    """The fixture reaches the fault it names."""
    with pytest.raises(RecursionError):
        json.loads(_DEEP)


@pytest.mark.parametrize("raw", [_DEEP, _DEEP.encode(), _event(_LOBBY, _DEEP)])
def test_a_too_deep_message_is_garbage(watcher: ModuleType, raw: str | bytes) -> None:
    assert watcher.parse_wamp_event(raw) is None


@pytest.mark.parametrize("literal", ["1e999", "-1e999", "NaN"])
def test_a_queue_id_that_is_not_finite_is_no_queue(watcher: ModuleType, literal: str) -> None:
    data = json.loads(f'{{"gameConfig": {{"queueId": {literal}}}}}')
    watcher._last_queue_id_cache["queue_id"] = 420
    assert watcher.classify_lobby(data) is None
    assert watcher._last_known_queue_id(_LOBBY, data) == 420


def test_the_session_outlives_unreadable_messages(
        watcher: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Drive the real loop: one socket, and the event after the bad ones is handled."""
    messages = [
        _DEEP,
        _event(_LOBBY, '{"gameConfig": {"queueId": 1e999}}'),
        _event(_GAMEFLOW, '"ChampSelect"'),
    ]
    connects: list[str] = []
    handled: list[tuple[str, object]] = []

    class FakeSocket:
        def __init__(self, **_kwargs: object) -> None:
            self._left = iter(messages)

        def connect(self, url: str, **_kwargs: object) -> None:
            connects.append(url)
            if len(connects) > 1:
                raise KeyboardInterrupt

        def send(self, _frame: str) -> None:
            return None

        def recv(self) -> str:
            message = next(self._left, None)
            if message is None:
                raise KeyboardInterrupt
            return message

    monkeypatch.setitem(sys.modules, "websocket", SimpleNamespace(WebSocket=FakeSocket))
    monkeypatch.setattr(watcher, "ensure_lcu", lambda: True)
    monkeypatch.setattr(watcher.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        watcher, "handle_event",
        lambda topic, data, _qid, **_kw: handled.append((topic, data)))

    with pytest.raises(KeyboardInterrupt):
        watcher._wamp_loop(tmp_path)

    assert len(connects) == 1
    assert handled[-1] == (_GAMEFLOW, "ChampSelect")


@pytest.mark.parametrize("bad", [
    io.BytesIO(b"<html>busy</html>"), io.BytesIO(b""), io.BytesIO(b"\xff\xfe"),
    io.BytesIO(_DEEP.encode()), _CutShort(),
], ids=["html", "empty", "not-utf8", "too-deep", "cut-short"])
def test_an_unreadable_upload_reply_costs_one_monitor(
        watcher: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
        bad: io.BytesIO) -> None:
    replies = iter([bad, io.BytesIO(b'{"ok": true}')])
    monkeypatch.setattr(watcher, "capture_both_monitors", _monitors)
    monkeypatch.setattr(watcher, "_open_local", lambda _req, **_kw: next(replies))

    frames = watcher.handle_event(
        _GAMEFLOW, "ChampSelect", 420,
        debouncer=watcher.Debouncer(), sidecar_dir=tmp_path)

    assert [f["monitor"] for f in frames] == ["dashboard"]
    (sidecar,) = tmp_path.glob("*.json")
    assert [f["monitor"] for f in json.loads(sidecar.read_bytes())["frames"]] == ["dashboard"]


def test_two_good_replies_keep_both_monitors(
        watcher: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(watcher, "capture_both_monitors", _monitors)
    monkeypatch.setattr(watcher, "_open_local", lambda _req, **_kw: io.BytesIO(b'{"ok": true}'))
    frames = watcher.handle_event(
        _GAMEFLOW, "ChampSelect", 420,
        debouncer=watcher.Debouncer(), sidecar_dir=tmp_path)
    assert [f["monitor"] for f in frames] == ["game", "dashboard"]
