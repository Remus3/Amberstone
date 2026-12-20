"""A damaged ingest state file never stops the LCU agent at boot.

S144-P-1343. ``_load_ingest_state`` runs first in ``loop``, outside any other
guard. ``json.loads`` raises RecursionError, not ValueError, on JSON nested too
deep, and ``.get`` raises AttributeError on a document that is not an object.
Either one ended the agent before its worker threads started, and the file was
still there on the next start.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

import tools.lcu_agent as agent

_DEEP = "[" * 200_000
_DAMAGED = [
    pytest.param(_DEEP, id="too-deep"),
    pytest.param("[]", id="list"),
    pytest.param("null", id="null"),
    pytest.param('"text"', id="string"),
    pytest.param("7", id="number"),
]


class _BootReached(Exception):
    """Raised by the stubbed sleep that ``loop`` enters once boot is done."""


@pytest.fixture
def state_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point every state path at tmp_path and start with no restored game."""
    path = tmp_path / "agent_state.json"
    monkeypatch.setattr(agent, "INGEST_STATE_FILE", path)
    monkeypatch.setattr(agent, "_DEFAULT_INGEST_STATE_FILE", path)
    monkeypatch.setattr(agent, "_LEGACY_INGEST_STATE_FILE", tmp_path / "old" / "agent_state.json")
    monkeypatch.setitem(agent._post_match_ingest_state, "last_game_id_ingested", None)
    return path


def test_the_deep_text_is_a_recursion_error() -> None:
    """The fixture reaches the fault it names."""
    with pytest.raises(RecursionError):
        json.loads(_DEEP)


@pytest.mark.parametrize("text", _DAMAGED)
def test_a_damaged_file_reads_as_fresh_and_is_logged(
        state_file: Path, caplog: pytest.LogCaptureFixture, text: str) -> None:
    state_file.write_bytes(text.encode("ascii"))
    with caplog.at_level(logging.ERROR, logger=agent.log.name):
        agent._load_ingest_state()
    assert agent._post_match_ingest_state["last_game_id_ingested"] is None
    assert "[ingest-state] load failed (continuing fresh)" in caplog.text


def test_a_damaged_legacy_file_is_not_migrated(state_file: Path) -> None:
    legacy = agent._LEGACY_INGEST_STATE_FILE
    legacy.parent.mkdir()
    legacy.write_bytes(_DEEP.encode("ascii"))
    agent._load_ingest_state()
    assert agent._post_match_ingest_state["last_game_id_ingested"] is None
    assert not state_file.exists()


@pytest.mark.parametrize("text", _DAMAGED)
def test_boot_reaches_the_worker_threads(
        state_file: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    """Drive the real ``loop`` with the threads and every outside call stubbed."""
    state_file.write_bytes(text.encode("ascii"))
    started: list[str] = []

    def fake_thread(*, name: str, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(start=lambda: started.append(name))

    def boot_done(_seconds: float) -> None:
        raise _BootReached

    for name in ("_recover_missed_ingest", "_install_draft_log_sink", "_sync_auto_accept_from_pref"):
        monkeypatch.setattr(agent, name, lambda: None)
    monkeypatch.setattr(agent, "threading", SimpleNamespace(Thread=fake_thread))
    monkeypatch.setattr(agent, "time", SimpleNamespace(sleep=boot_done))
    with pytest.raises(_BootReached):
        agent.loop()
    assert started == ["_state_push_loop", "_auto_features_loop", "_cmd_poll_loop"]
