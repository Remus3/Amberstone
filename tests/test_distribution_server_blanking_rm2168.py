"""RM-2168: a distribution build blanks the power-spike keys SERVER-SIDE.

The RM-2164 gate (web/js/lib/distribution.js) is client-only, so before this row
a distributed bundle still served the spike keys over the API to any client.
With the DISTRIBUTION_BUILD marker present (the same signal core/distribution.py
reads for the RM-2164 page stamp), every transport serves them nulled:

* HTTP /api/state and the SSE /api/state-stream (both go through
  dashboard/routes_state.py `_state_payload_cached`, whose builder is
  dashboard/_state_builder.py `build_state`);
* the WS /push feed (agents/agent2_backend/file_ingest.py `FileIngest`);
* GET /api/spike-markers (dashboard/routes_spike_markers.py) refuses outright.

Every distribution assertion walks the WHOLE payload (any depth), and each one
has a personal-tool control without the marker proving the keys still flow, so
an empty fixture cannot pass.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest

from agents.agent2_backend import file_ingest
from core import distribution
from dashboard import _deterministic_coaching, _state_builder, routes_spike_markers, routes_state
from tests._asyncio_isolation import run_coro

SPIKE_KEYS = ("powerspike_status", "next_spike", "power_spike_map", "spike_crossed")

_COACH = {
    "champion": "Ahri",
    "kda": "1/0/2",
    "powerspike_status": "L6 hit",
    "next_spike": "Item 2 in 1:10",
    "power_spike_map": "6 / 11 / 16",
    "spike_crossed": True,
    "overlay": {"spike_crossed": True, "widgets": [{"next_spike": "first_item"}]},
}

_DET = {
    "choices": [],
    "callouts": [
        {"line": "Your lvl-6 spike - look for all-in", "kind": "level_spike"},
        {"line": "2-item spike - force fights now", "kind": "item_spike"},
        {"line": "Drake spawns 5:00", "kind": "objective"},
    ],
    "lead_projection": {},
}


def _spike_values(node: object, found: list) -> list:
    """Collect (key, value) for every spike key with a non-null value, at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in SPIKE_KEYS and value is not None:
                found.append((key, value))
            _spike_values(value, found)
    elif isinstance(node, list):
        for value in node:
            _spike_values(value, found)
    return found


def _spike_callouts(state: dict) -> list:
    """Return the served callouts whose kind is a power-spike kind."""
    return [c for c in state.get("callouts") or []
            if isinstance(c, dict) and c.get("kind") in ("level_spike", "item_spike")]


@pytest.fixture
def marker_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point core.distribution at an empty install root with no env override."""
    monkeypatch.delenv(distribution.ENV_FLAG, raising=False)
    monkeypatch.setattr(distribution, "_PROJECT_ROOT", tmp_path)
    return tmp_path


@pytest.fixture
def distributed(marker_root: Path) -> Path:
    """Write the DISTRIBUTION_BUILD marker the way build_portable does."""
    marker_root.joinpath(distribution.MARKER_NAME).write_text("distribution\n", encoding="utf-8")
    assert distribution.is_distribution()
    return marker_root


@pytest.fixture
def state_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Feed build_state a non-live coach artifact carrying every spike key."""

    def _read_json(path: object) -> dict:
        if "health" in str(path):
            return {"mode": "client", "alive": True}
        return json.loads(json.dumps(_COACH))

    def _det(*_args: object, **_kwargs: object) -> dict:
        return json.loads(json.dumps(_DET))

    monkeypatch.setattr(_state_builder, "read_json", _read_json)
    monkeypatch.setattr(_state_builder, "lcu_summary", dict)
    monkeypatch.setattr(_state_builder, "liveclient_summary", dict)
    monkeypatch.setattr(_state_builder, "get_team_context", mock.Mock(return_value=None))
    monkeypatch.setattr(_state_builder, "validate_coaching_payload", mock.Mock(return_value=None))
    monkeypatch.setattr(_deterministic_coaching, "compute_deterministic", _det)
    monkeypatch.setattr(routes_state, "_STATE_CACHE_PAYLOAD", None)


class _Handler:
    def __init__(self, path: str = "/api/state") -> None:
        self.path = path
        self.sent: list = []

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.sent.append((code, body, ctype))


def _served_state() -> dict:
    """Serve /api/state through the real route and parse the body."""
    h = _Handler()
    routes_state._serve_state(h)
    code, body, _ctype = h.sent[0]
    assert code == 200, body
    return json.loads(body)


# --------------------------------------------------------------------------- #
# HTTP /api/state + SSE (shared cached payload)
# --------------------------------------------------------------------------- #
@pytest.mark.usefixtures("state_inputs", "marker_root")
def test_personal_tool_still_serves_every_spike_key_over_http():
    state = _served_state()
    keys = {k for k, _v in _spike_values(state, [])}
    assert keys == set(SPIKE_KEYS), keys
    assert state["coach"]["powerspike_status"] == "L6 hit"
    assert state["coach"]["overlay"]["widgets"][0]["next_spike"] == "first_item"
    assert len(_spike_callouts(state)) == 2


@pytest.mark.usefixtures("state_inputs", "distributed")
def test_distribution_build_serves_no_spike_value_over_http():
    state = _served_state()
    assert _spike_values(state, []) == []
    # the keys stay on the envelope as a permanent null (B2 / B4 precedent)
    for key in SPIKE_KEYS:
        assert key in state["coach"]
        assert state["coach"][key] is None
    assert _spike_callouts(state) == []
    # descriptive state and non-spike callouts are untouched
    assert state["coach"]["kda"] == "1/0/2"
    assert [c["kind"] for c in state["callouts"]] == ["objective"]


@pytest.mark.usefixtures("state_inputs", "distributed")
def test_distribution_build_sse_payload_carries_no_spike_value():
    state = json.loads(routes_state._state_payload_cached())
    assert _spike_values(state, []) == []
    assert _spike_callouts(state) == []


@pytest.mark.usefixtures("state_inputs", "distributed")
def test_build_state_itself_blanks_so_every_consumer_inherits():
    state = _state_builder.build_state()
    assert _spike_values(state, []) == []


# --------------------------------------------------------------------------- #
# WS /push (file_ingest broadcasts the raw coaching artifact)
# --------------------------------------------------------------------------- #
class _FakeWS:
    def __init__(self) -> None:
        self.frames: list = []

    async def broadcast_push(self, envelope: dict) -> None:
        self.frames.append(json.loads(json.dumps(envelope)))


def _push_coach(tmp_path: Path) -> dict:
    src = tmp_path / "coach_src" / "coaching_data.json"
    src.parent.mkdir()
    src.write_text(json.dumps(_COACH), encoding="utf-8")
    ws = _FakeWS()
    ingest = file_ingest.FileIngest(ws)
    run_coro(ingest._check_one(src, "coaching_data.json", mode="sr", envelope_type="state"))
    assert len(ws.frames) == 1
    return ws.frames[0]


@pytest.mark.usefixtures("marker_root")
def test_personal_tool_ws_push_still_carries_spike_keys(tmp_path):
    frame = _push_coach(tmp_path)
    assert {k for k, _v in _spike_values(frame, [])} == set(SPIKE_KEYS)


@pytest.mark.usefixtures("distributed")
def test_distribution_build_ws_push_carries_no_spike_value(tmp_path):
    frame = _push_coach(tmp_path)
    assert _spike_values(frame, []) == []
    assert frame["payload"]["kda"] == "1/0/2"


# --------------------------------------------------------------------------- #
# GET /api/spike-markers
# --------------------------------------------------------------------------- #
_MARKERS = "/api/spike-markers?champion=Jinx&level=8&item_count=1"


@pytest.mark.usefixtures("marker_root")
def test_personal_tool_still_serves_spike_markers():
    routes_spike_markers._reset_caches()
    h = _Handler(_MARKERS)
    routes_spike_markers._serve_spike_markers(h)
    code, body, _ctype = h.sent[0]
    assert code == 200, body
    assert json.loads(body)["champion"] == "Jinx"


@pytest.mark.usefixtures("distributed")
def test_distribution_build_refuses_spike_markers():
    routes_spike_markers._reset_caches()
    h = _Handler(_MARKERS)
    routes_spike_markers._serve_spike_markers(h)
    assert len(h.sent) == 1
    code, body, _ctype = h.sent[0]
    assert code == 404
    parsed = json.loads(body)
    assert parsed == {"ok": False, "error": "not available in this build"}


# --------------------------------------------------------------------------- #
# the helper itself
# --------------------------------------------------------------------------- #
def test_blank_spike_keys_is_a_noop_off_distribution_and_never_mutates():
    src = json.loads(json.dumps(_COACH))
    assert distribution.blank_spike_keys(src, distribution=False) is src
    out = distribution.blank_spike_keys(src, distribution=True)
    assert _spike_values(out, []) == []
    assert src == _COACH, "the input was mutated"


def test_spike_key_list_matches_the_rm2168_row():
    assert set(distribution.SPIKE_KEYS) == set(SPIKE_KEYS)
