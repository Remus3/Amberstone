"""S144-R-33 (b) - the home-summary cache and both /api/spike-curve caches age on ``time.monotonic()``.

Defect (measured at lane/queue eb9b9bbb2): three in-process TTL caches bound ``now = time.time()`` to a local,
then stored ``(now, ...)`` and aged entries with ``now - stamp``:

  * ``dashboard/routes_history.py`` ``_serve_home_summary`` (``_CACHE``, 25 s);
  * ``dashboard/routes_spike_curve.py`` ``_build_champ_curve`` (``_CHAMP_CURVE_CACHE``, 24 h);
  * ``dashboard/routes_spike_curve.py`` ``_serve_spike_curve`` / ``_response_cache_put`` (``_RESPONSE_CACHE``,
    300 s).

A backward wall-clock step of N seconds kept an entry alive for N plus its TTL; a forward step expired the whole
cache at once. The stamp never leaves the process, so the wall clock buys nothing. The S144-P-368 census
(tests/test_ttl_cache_monotonic_s144p368.py) could not see this shape (a stamp bound to a variable first); it is
widened in the same slice.

Each module's ``time`` binding is replaced by a fake whose wall and monotonic clocks move independently, so a
test steps one and holds the other. The DS engine is stubbed (``_load_snapshot`` / ``_snapshot_tag`` /
``_score_one`` / ``_team_curve`` / ``_load_id_to_slug``); these tests pin cache ageing, not curve numbers.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json

import pytest

from dashboard import routes_history as rh
from dashboard import routes_spike_curve as rsc

_STEP_S = 3600.0
_TAG = "patch-under-test"


class _Clock:
    """Stands in for a module's ``time`` binding: wall and monotonic move independently."""

    def __init__(self) -> None:
        self.wall = 1_800_000_000.0
        self.mono = 5_000.0

    def time(self) -> float:
        return self.wall

    def monotonic(self) -> float:
        return self.mono


class _Handler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.responses: list[tuple[int, bytes]] = []

    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.responses.append((status, body))


# -- home summary (routes_history) -------------------------------------------------------------


@pytest.fixture
def home(monkeypatch):
    rh._CACHE.clear()
    clock = _Clock()
    calls: list[str | None] = []

    def _build(mode_filter=None):
        calls.append(mode_filter)
        return {"n": len(calls)}

    monkeypatch.setattr(rh, "time", clock)
    monkeypatch.setattr(rh, "_build_home_summary", _build)
    yield clock, calls
    rh._CACHE.clear()


def _home_serve() -> int:
    h = _Handler("/api/home/summary")
    rh._serve_home_summary(h)
    status, body = h.responses[-1]
    assert status == 200, body
    return json.loads(body)["n"]


def test_home_backward_wall_step_does_not_keep_an_expired_entry(home):
    clock, calls = home
    assert _home_serve() == 1
    clock.wall -= _STEP_S
    clock.mono += rh._CACHE_TTL_S + 1.0
    assert _home_serve() == 2
    assert len(calls) == 2


def test_home_forward_wall_step_does_not_expire_a_fresh_entry(home):
    clock, calls = home
    assert _home_serve() == 1
    clock.wall += _STEP_S
    assert _home_serve() == 1
    assert len(calls) == 1


def test_home_stamp_is_monotonic(home):
    clock, _calls = home
    _home_serve()
    assert rh._CACHE[None][0] == clock.mono


# -- spike curve: per-champion curve cache -----------------------------------------------------


@pytest.fixture
def spike(monkeypatch):
    rsc._reset_caches()
    clock = _Clock()
    calls = {"score": 0, "team_curve": 0}

    def _score(*_a, **_k):
        calls["score"] += 1
        return 1.0

    def _team_curve(champ_ids, mode, id_to_slug):
        calls["team_curve"] += 1
        return [{"minute": m, "power": float(m)} for m in range(41)]

    monkeypatch.setattr(rsc, "time", clock)
    monkeypatch.setattr(rsc, "_load_snapshot", object)
    monkeypatch.setattr(rsc, "_snapshot_tag", lambda snap: _TAG)
    monkeypatch.setattr(rsc, "_score_one", _score)
    monkeypatch.setattr(rsc, "_load_id_to_slug", lambda: {n: f"champ{n}" for n in range(1, 20)})
    monkeypatch.setattr(rsc, "_team_curve", _team_curve)
    yield clock, calls
    rsc._reset_caches()


def _curve() -> None:
    rsc._build_champ_curve("champ1", "carry", "SR")


def test_champ_curve_backward_wall_step_does_not_keep_an_expired_entry(spike):
    clock, calls = spike
    _curve()
    first = calls["score"]
    assert first > 0
    clock.wall -= _STEP_S
    clock.mono += rsc._CHAMP_CURVE_TTL_S + 1.0
    _curve()
    assert calls["score"] == 2 * first


def test_champ_curve_forward_wall_step_does_not_expire_a_fresh_entry(spike):
    clock, calls = spike
    _curve()
    first = calls["score"]
    clock.wall += rsc._CHAMP_CURVE_TTL_S + _STEP_S
    _curve()
    assert calls["score"] == first


def test_champ_curve_stamp_is_monotonic(spike):
    clock, _calls = spike
    _curve()
    (stamp, _out, _tag), = rsc._CHAMP_CURVE_CACHE.values()
    assert stamp == clock.mono


# -- spike curve: response cache ---------------------------------------------------------------


def _spike_serve() -> dict:
    h = _Handler("/api/spike-curve?ally=1,2,3,4,5&enemy=6,7,8,9,10")
    rsc._serve_spike_curve(h)
    status, body = h.responses[-1]
    assert status == 200, body
    return json.loads(body)


def test_response_backward_wall_step_does_not_keep_an_expired_entry(spike):
    clock, calls = spike
    assert _spike_serve()["cached"] is False
    clock.wall -= _STEP_S
    clock.mono += rsc._RESPONSE_TTL_S + 1.0
    assert _spike_serve()["cached"] is False
    assert calls["team_curve"] == 4


def test_response_forward_wall_step_does_not_expire_a_fresh_entry(spike):
    clock, calls = spike
    assert _spike_serve()["cached"] is False
    clock.wall += _STEP_S
    assert _spike_serve()["cached"] is True
    assert calls["team_curve"] == 2


def test_response_write_ages_out_on_the_monotonic_clock(spike):
    """The write-time sweep in ``_response_cache_put`` drops by monotonic age, whatever the wall clock says."""
    clock, _calls = spike
    rsc._RESPONSE_CACHE["stale"] = (clock.mono - rsc._RESPONSE_TTL_S - 5.0, {"ok": True}, _TAG)
    rsc._RESPONSE_CACHE["fresh"] = (clock.mono - 1.0, {"ok": True}, _TAG)
    clock.wall -= _STEP_S
    _spike_serve()
    assert "stale" not in rsc._RESPONSE_CACHE
    assert "fresh" in rsc._RESPONSE_CACHE


def test_response_stamp_is_monotonic(spike):
    clock, _calls = spike
    _spike_serve()
    (stamp, _payload, _tag), = rsc._RESPONSE_CACHE.values()
    assert stamp == clock.mono
