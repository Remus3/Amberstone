"""Second true-audit of dashboard/routes_ds_relscore.py (lane 8).

  * S144-T-3164 (this route's site): a cache hit was sent while holding the
    cache lock, so one slow client blocked every other request;
  * S144-T-3189: while a rebuild for a new patch was failing, the answer from
    the old snapshot was cached under the NEW patch, so it was still served
    for up to the TTL after the rebuild had succeeded;
  * S144-T-3190: the cache aged on the wall clock, so a clock stepped back
    kept every entry alive until the clock caught up;
  * S144-T-3191: a client that left was sent a second reply, and logged as a
    route failure;
  * S144-T-3192: ``str.upper()`` maps the long s U+017F to "S", so a
    non-ASCII mode was ranked as SR.

The snapshot and the ranker are stubbed; ranking numbers are pinned by
tests/test_routes_ds_relscore.py and its siblings.
"""
from __future__ import annotations

import json
import logging
import types

import pytest

import agents.daemon_slayer.rank as rank_mod
from agents.daemon_slayer.data_loader import DataSnapshot
from core.failed_load_gate import FailedLoadGate
from dashboard import routes_ds_relscore as rt

_OLD, _NEW = "91.1.1", "91.2.1"
_GOLD = {_OLD: 1000, _NEW: 2000}
_QUERY = "champion=Caitlyn"


class _Handler:
    def __init__(self, query: str, gone: bool = False) -> None:
        self.path = "/api/ds-relscore?" + query
        self.gone = gone
        self.sent: list[tuple[int, dict]] = []
        self.lock_held: list[bool] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.lock_held.append(rt._CACHE_LOCK.locked())
        self.sent.append((status, json.loads(body.decode("ascii"))))
        if self.gone:
            raise ConnectionResetError(10054, "reset by peer")


def _get(query: str = _QUERY) -> tuple[int, dict]:
    h = _Handler(query)
    rt._serve_ds_relscore(h)
    assert len(h.sent) == 1
    return h.sent[0]


@pytest.fixture(autouse=True)
def engine(tmp_path, monkeypatch):
    """A pointer file, a loader that can be made to fail, a one-row ranker."""
    box = types.SimpleNamespace(load_fails=False, ranks=0)

    def _point(patch: str) -> None:
        (tmp_path / "current.txt").write_bytes(patch.encode("ascii"))

    def _load(_cls, data_root=None):
        if box.load_fails:
            raise ValueError("torn extract")
        patch = (data_root / "current.txt").read_text(encoding="ascii")
        return types.SimpleNamespace(
            patch=patch, champions={"Caitlyn": {}}, items={})

    def _rank(snapshot, **_kw):
        box.ranks += 1
        return types.SimpleNamespace(ranked=[types.SimpleNamespace(
            item_id="3031", item_name="Infinity Edge", delta_dps=10.0,
            gold=_GOLD[snapshot.patch])])

    box.point = _point
    _point(_OLD)
    monkeypatch.setattr(rt, "_DS_DIR", tmp_path)
    monkeypatch.setattr(rt, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    monkeypatch.setattr(DataSnapshot, "load", classmethod(_load))
    monkeypatch.setattr(rank_mod, "rank_items", _rank)
    rt._reset_caches()
    yield box
    rt._reset_caches()


# --- S144-T-3164 ----------------------------------------------------------


def test_no_reply_is_sent_under_the_cache_lock() -> None:
    miss, hit = _Handler(_QUERY), _Handler(_QUERY)
    rt._serve_ds_relscore(miss)
    rt._serve_ds_relscore(hit)
    assert (miss.sent[0][1]["cached"], hit.sent[0][1]["cached"]) == (
        False, True)
    assert miss.lock_held == hit.lock_held == [False]


# --- S144-T-3189 ----------------------------------------------------------


def _gold(body: dict) -> int:
    return body["rows"][0]["gold"]


def test_an_old_patch_answer_is_not_cached_as_the_new_patch(engine) -> None:
    assert _gold(_get()[1]) == _GOLD[_OLD]
    engine.point(_NEW)
    engine.load_fails = True
    status, body = _get()
    assert (status, _gold(body), body["cached"]) == (200, _GOLD[_OLD], False)
    engine.load_fails = False
    status, body = _get()
    assert (status, _gold(body), body["cached"]) == (200, _GOLD[_NEW], False)
    assert _get()[1]["cached"] is True


def test_a_snapshot_with_no_patch_is_still_cached(engine) -> None:
    """The injection seam: an assigned object need not name a patch."""
    bare = types.SimpleNamespace(champions={"Caitlyn": {}}, items={})
    rt._SNAPSHOT = bare
    six = "3031,3036,3006,3072,3094,3033"
    bare.items = {k: {} for k in six.split(",")}
    query = f"{_QUERY}&items={six}"
    assert _get(query)[1]["cached"] is False
    assert _get(query)[1]["cached"] is True


# --- S144-T-3190 ----------------------------------------------------------


def test_the_cache_ages_on_the_monotonic_clock(monkeypatch) -> None:
    clock = {"wall": 1e9, "mono": 50.0}
    monkeypatch.setattr(rt, "time", types.SimpleNamespace(
        time=lambda: clock["wall"], monotonic=lambda: clock["mono"]))
    assert _get()[1]["cached"] is False
    clock["wall"] -= 86400.0
    clock["mono"] += rt._CACHE_TTL_S - 1
    assert _get()[1]["cached"] is True
    clock["mono"] += 1
    assert _get()[1]["cached"] is False


# --- S144-T-3191 ----------------------------------------------------------


@pytest.mark.parametrize("query", [
    _QUERY, "champion=", _QUERY + "&mode=zz", "champion=Nobody",
    _QUERY + "&items=" + ",".join(["1"] * 17),
])
def test_a_client_that_left_gets_one_reply_and_no_warning(
        query, caplog) -> None:
    h = _Handler(query, gone=True)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        rt._serve_ds_relscore(h)
    assert len(h.sent) == 1
    assert caplog.records == []


def test_a_client_that_left_does_not_lose_the_computed_rows(engine) -> None:
    rt._serve_ds_relscore(_Handler(_QUERY, gone=True))
    assert _get()[1]["cached"] is True
    assert engine.ranks == 1


def test_a_read_error_in_the_compute_is_still_a_503(
        monkeypatch, caplog) -> None:
    """Control: only the send may be read as a client that has gone."""
    def _held(*_a, **_k):
        raise PermissionError(13, "sharing violation")

    monkeypatch.setattr(rank_mod, "rank_items", _held)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert _get() == (503, {"ok": False,
                                "error": "DS engine compute failed"})
    assert len(caplog.records) == 1
    assert "PermissionError" in caplog.records[0].getMessage()
    assert rt._CACHE == {}


# --- S144-T-3192 ----------------------------------------------------------


def test_a_non_ascii_mode_is_refused_not_folded(engine) -> None:
    status, body = _get(_QUERY + "&mode=%C5%BFr")
    assert (status, body["error"]) == (400, "unsupported mode")
    assert engine.ranks == 0
    assert _get(_QUERY + "&mode=sr")[0] == 200
