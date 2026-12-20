"""True-audit (s144 cycle 699, second pass) tests for dashboard.routes_personal_build.

Each test names the weakness it pins (S144-T ids in the cycle report):

- S144-T-2810: a compute result whose ``confidence`` is an unhashable value
  (a list or dict) raised TypeError from the cacheability check AFTER the body
  had already been serialized, so a well-formed strict-JSON payload became a
  500 "internal error" instead of a 200 that is simply not cached;
- S144-T-2811: the cache stored a SHALLOW copy of the compute result, so its
  nested lists / dicts were the very objects compute handed back. A later
  mutation of those objects (a producer that reuses or memoizes them) changed
  what every cache hit served, and a mutation to a non-finite float made the
  unguarded cache-hit serialization raise, turning every hit for that key into
  a 500 for the rest of the TTL.

compute_personal_build is monkeypatched: the route is under test, not the DB.
"""
from __future__ import annotations

import json

import pytest

from dashboard import routes_personal_build as rpb


def _strict_loads(raw: bytes):
    def _reject(tok):
        raise ValueError(f"non-strict JSON constant {tok}")

    return json.loads(raw.decode("utf-8"), parse_constant=_reject)


class _H:
    def __init__(self, qs: str):
        self.path = "/api/personal-build" + (f"?{qs}" if qs else "")
        self.calls: list[tuple[int, bytes, str]] = []

    def _send(self, status, body, ctype):
        self.calls.append((status, body, ctype))

    @property
    def status(self):
        return self.calls[-1][0]

    def json(self):
        return _strict_loads(self.calls[-1][1])


def _payload(champion, mode, confidence="ok"):
    return {
        "champion": str(champion).strip(),
        "champion_id": None,
        "mode": mode,
        "games": 20,
        "win_rate": 0.6,
        "baseline_win_rate": 0.5,
        "confidence": confidence,
        "items": [{"item_id": "3031", "games": 12, "win_rate": 0.75}],
        "most_common_build": ["3031", "3153"],
        "source": "rewind_history.db",
    }


@pytest.fixture(autouse=True)
def _clean_cache():
    rpb._reset_caches()
    yield
    rpb._reset_caches()


def _serve(qs):
    h = _H(qs)
    rpb._serve_personal_build(h)
    assert len(h.calls) == 1
    return h


# --- S144-T-2810 ----------------------------------------------------------

@pytest.mark.parametrize("bad_conf", [["ok"], {"level": "ok"}])
def test_unhashable_confidence_is_served_200_not_500(monkeypatch, bad_conf):
    calls = []

    def _compute(champion, mode):
        calls.append(champion)
        return _payload(champion, mode, confidence=bad_conf)

    monkeypatch.setattr(rpb.personal_build_wr, "compute_personal_build", _compute)
    h = _serve("champion=Vayne")
    assert h.status == 200
    body = h.json()
    assert body["confidence"] == bad_conf
    assert body["cached"] is False
    # Not a verdict about the data, so not cached: the next poll recomputes.
    h2 = _serve("champion=Vayne")
    assert h2.status == 200
    assert h2.json()["cached"] is False
    assert len(calls) == 2


def test_str_subclass_confidence_still_caches(monkeypatch):
    class _S(str):
        __slots__ = ()

    calls = []

    def _compute(champion, mode):
        calls.append(champion)
        return _payload(champion, mode, confidence=_S("thin"))

    monkeypatch.setattr(rpb.personal_build_wr, "compute_personal_build", _compute)
    assert _serve("champion=Vayne").status == 200
    h2 = _serve("champion=Vayne")
    assert h2.status == 200
    assert h2.json()["cached"] is True
    assert len(calls) == 1


# --- S144-T-2811 ----------------------------------------------------------

def test_cache_hit_is_decoupled_from_compute_result(monkeypatch):
    shared = _payload("Vayne", "sr")

    def _compute(champion, mode):
        return shared

    monkeypatch.setattr(rpb.personal_build_wr, "compute_personal_build", _compute)
    first = _serve("champion=Vayne").json()
    # The producer mutates the objects it returned (reuse / memoization).
    shared["items"][0]["win_rate"] = 0.01
    shared["most_common_build"].append("9999")
    hit = _serve("champion=Vayne")
    assert hit.status == 200
    body = hit.json()
    assert body["cached"] is True
    assert body["items"] == first["items"]
    assert body["most_common_build"] == first["most_common_build"]


def test_cache_hit_never_500s_after_producer_writes_nan(monkeypatch):
    shared = _payload("Vayne", "sr")

    def _compute(champion, mode):
        return shared

    monkeypatch.setattr(rpb.personal_build_wr, "compute_personal_build", _compute)
    assert _serve("champion=Vayne").status == 200
    shared["items"][0]["win_rate"] = float("nan")
    hit = _serve("champion=Vayne")
    assert hit.status == 200
    body = hit.json()
    assert body["cached"] is True
    assert body["items"][0]["win_rate"] == 0.75


def test_cache_hits_do_not_share_nested_objects(monkeypatch):
    monkeypatch.setattr(
        rpb.personal_build_wr, "compute_personal_build",
        lambda c, m: _payload(c, m))
    assert _serve("champion=Vayne").status == 200
    a = rpb._cache_get(("sr", "vayne"), rpb._clock())
    b = rpb._cache_get(("sr", "vayne"), rpb._clock())
    assert a is not None and b is not None
    a["items"][0]["win_rate"] = float("nan")
    a["most_common_build"].clear()
    hit = _serve("champion=Vayne")
    assert hit.status == 200
    assert hit.json()["items"][0]["win_rate"] == 0.75
    assert b["most_common_build"] == ["3031", "3153"]
