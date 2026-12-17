"""S144-T-2679 - second lane 8 true audit of agents/agent2_backend/file_ingest.py.

First pass: tests/test_file_ingest_true_audit_s144t584.py.

Measured defect pinned here (each test marked RED was red against HEAD):

FileIngest._check_one used ``self._last_mode is None`` for two different
things - "no health.json seen yet" (the first sight must seed silently) and
"the last health.json had no usable mode" (mode key missing, "", or not a
str, which _compute_effective_mode reads as None). So one health.json
without a usable mode in the middle of a session:

* fired the hook as (prev, None). agents/supervisor.py _on_mode_transition
  normalises None to "" and reads game -> "" as GAME END: it files a
  post-game summary and schedules the auto-analyze mid-game;
* then SUPPRESSED the next real transition, because prev_mode was None
  again. A client -> (no mode) -> game sequence never fired game-start, so
  the warm Agent 7 prime was skipped and a pending auto-analyze was never
  cancelled.

The fix: an effective mode of None is UNKNOWN, not a mode. It neither fires
the hook nor replaces the last known mode; the first known mode seeds
silently as before.
"""
from __future__ import annotations

import json

import pytest

from agents.agent2_backend import file_ingest as fi
from tests._asyncio_isolation import run_coro


class _WS:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def broadcast_push(self, env: dict) -> None:
        self.sent.append(env)


@pytest.fixture(autouse=True)
def _no_lcu(monkeypatch):
    # Never reach a real LCU from a test: no lobby, no phase overlay.
    monkeypatch.setattr(fi, "_lcu_summary", lambda: {"phase": "None"})


def _feed(tmp_path, healths: list[dict]) -> tuple[list[tuple], list[dict]]:
    """Write each health dict in turn (distinct size each time) and tick it."""
    p = tmp_path / "health.json"
    seen: list[tuple] = []
    ws = _WS()
    ingest = fi.FileIngest(ws, on_mode_transition=lambda a, b: seen.append((a, b)))
    for i, body in enumerate(healths):
        doc = dict(body)
        doc["pad"] = "x" * i          # new size => new version every write
        p.write_text(json.dumps(doc), encoding="utf-8")
        run_coro(ingest._check_one(p, "health", mode="any",
                                   envelope_type="health"))
    return seen, ws.sent


# RED at HEAD: (client, None) fired, then None -> game was suppressed.
@pytest.mark.parametrize("unknown", [
    {},                    # mode key missing
    {"mode": ""},          # empty
    {"mode": None},        # null
    {"mode": True},        # not a str
    {"mode": 3},
])
def test_unknown_mode_between_client_and_game_still_fires_game_start(tmp_path, unknown):
    seen, sent = _feed(tmp_path, [{"mode": "client"}, unknown, {"mode": "game"}])
    assert seen == [("client", "game")]
    assert len(sent) == 3          # every version is still broadcast


# RED at HEAD: (game, None) fired - read by the supervisor as a game end.
def test_unknown_mode_mid_game_is_not_a_game_end(tmp_path):
    seen, _ = _feed(tmp_path, [{"mode": "game"}, {}, {"mode": "game"}])
    assert seen == []


# RED at HEAD: (in_progress, None) fired, then None -> client was suppressed,
# so the real game end went to the hook as the wrong pair.
def test_real_game_end_after_unknown_is_reported_from_the_last_known_mode(tmp_path):
    seen, _ = _feed(tmp_path, [{"mode": "in_progress"}, {"mode": ""},
                               {"mode": "client"}])
    assert seen == [("in_progress", "client")]


# Characterization (green at HEAD too): the first KNOWN mode seeds silently,
# even when unknown readings came first.
def test_first_known_mode_seeds_silently_after_unknown_readings(tmp_path):
    seen, _ = _feed(tmp_path, [{}, {"mode": False}, {"mode": "client"},
                               {"mode": "game"}])
    assert seen == [("client", "game")]


# Characterization: repeated unknown readings never fire anything.
def test_only_unknown_readings_fire_nothing(tmp_path):
    seen, sent = _feed(tmp_path, [{}, {"mode": ""}, {"mode": None}])
    assert seen == []
    assert len(sent) == 3


# Characterization: the LCU phase overlay still makes a mode-less health.json
# known, so champ select fires from client as before.
def test_lcu_phase_overlay_still_counts_as_a_known_mode(tmp_path, monkeypatch):
    phases = iter([{"phase": "None"}, {"phase": "ChampSelect"}])
    monkeypatch.setattr(fi, "_lcu_summary", lambda: next(phases))
    seen, _ = _feed(tmp_path, [{"mode": "client"}, {}])
    assert seen == [("client", "champ_select")]
