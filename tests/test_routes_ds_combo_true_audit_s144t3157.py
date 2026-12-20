"""True-audit pass over dashboard/routes_ds_combo.py (S144-T-3157..3161).

Each class pins one measured defect of GET /api/ds-combo:
  * 3157 - a rune named twice (in ``runes``, or in ``runes`` and
    ``keystone``) had its proc damage added once per mention;
  * 3158 - a cache hit wrote to the client's socket while holding the cache
    lock, so one slow client stalled every other combo request;
  * 3159 - the engine's fail-soft "burst walker failed" result was cached, so
    one transient fault was replayed for the 5-minute TTL; and a clock
    stepped back kept an entry fresh for as long as the step;
  * 3160 - one item id the patch data does not know zeroed the whole combo;
  * 3161 - the item and rune lists had no length cap.
"""
from __future__ import annotations

import json
import threading
import types

import pytest

from agents.daemon_slayer import combo as engine_combo
from dashboard import routes_ds_combo as R
from tests._timing_budget import fleet_test_guard

_BASE = ("/api/ds-combo?champion=Lux&level=11&seq=Q,AA,W,E,R"
         "&target_armor=80&target_mr=60&target_max_hp=2000")


class _H:
    def __init__(self, path: str) -> None:
        self.path = path
        self.sends: list[tuple[int, bytes]] = []

    def _send(self, status: int, body: bytes, _ctype: str) -> None:
        self.sends.append((status, body))


def _get(extra: str = "", base: str = _BASE) -> tuple[int, dict]:
    h = _H(base + extra)
    R._serve_ds_combo(h)
    assert len(h.sends) == 1, h.sends
    return h.sends[0][0], json.loads(h.sends[0][1])


def _answer(body: dict) -> dict:
    return {k: v for k, v in body.items() if k not in ("elapsed_ms", "cached")}


@pytest.fixture(autouse=True)
def _fresh_cache():
    R._reset_caches()
    yield
    R._reset_caches()


# ------------------------------------------------------------------ 3157 runes
@pytest.mark.parametrize("extra", [
    "&runes=8112,8112",
    "&runes=8112&keystone=8112",
    "&runes=8112,08112,8112",
    "&keystone=8112,8112",
])
def test_a_rune_named_twice_counts_once(extra) -> None:
    _s, once = _get("&runes=8112")
    _s, bare = _get()
    assert once["totals"]["total_mitigated"] > bare["totals"]["total_mitigated"]
    _s, twice = _get(extra)
    assert _answer(twice) == _answer(once)


def test_two_different_runes_both_count() -> None:
    _s, one = _get("&runes=8112")
    _s, two = _get("&runes=8112&keystone=8128")
    assert two["totals"]["total_mitigated"] > one["totals"]["total_mitigated"]


def test_rune_parse_keeps_order_and_drops_what_is_not_an_id() -> None:
    assert R._parse_runes("8128, 8112 ,8128") == [8128, 8112]
    wide = "\uff18\uff11\uff11\uff12"  # full-width digits: int() reads 8112
    assert R._parse_runes(f"8_112,-8112,+8112,8112.0,{wide},abc,,") == []
    assert R._parse_runes("9" * 5000) == []


# ------------------------------------------------------------------- 3158 lock
def test_a_cache_hit_is_sent_without_holding_the_cache_lock() -> None:
    _get()
    held: list[bool] = []

    class _Probe(_H):
        def _send(self, status, body, ctype) -> None:
            held.append(R._CACHE_LOCK.locked())
            super()._send(status, body, ctype)

    h = _Probe(_BASE)
    R._serve_ds_combo(h)
    assert json.loads(h.sends[0][1])["cached"] is True
    assert held == [False]


def test_a_stalled_client_does_not_block_another_request() -> None:
    _get()
    sending, release = threading.Event(), threading.Event()

    class _Slow(_H):
        def _send(self, status, body, ctype) -> None:
            sending.set()
            release.wait(30)
            super()._send(status, body, ctype)

    slow = threading.Thread(
        target=R._serve_ds_combo, args=(_Slow(_BASE),), daemon=True)
    quick = threading.Thread(
        target=R._serve_ds_combo, args=(_H(_BASE),), daemon=True)
    slow.start()
    try:
        assert sending.wait(fleet_test_guard.budget(30))
        quick.start()
        quick.join(fleet_test_guard.budget(5))
        assert not quick.is_alive()
    finally:
        release.set()
        slow.join(30)


# ------------------------------------------------------------------ 3159 cache
def test_an_engine_fault_is_not_replayed_from_the_cache(monkeypatch) -> None:
    def _boom(*_a, **_k):
        raise OSError("synthetic transient fault")

    with monkeypatch.context() as m:
        m.setattr(engine_combo, "compute_burst_damage", _boom)
        status, body = _get()
        assert status == 200
        assert body["hits"] == []
        assert body["notes"] == ["burst walker failed - see logs"]
        assert len(R._CACHE) == 0
    _s, body = _get()
    assert body["cached"] is False
    assert body["count"] == 5


@pytest.mark.parametrize(("later", "cached"), [
    (1000.0, True), (1299.0, True), (1300.0, False), (999.0, False),
    (-5000.0, False),
])
def test_an_entry_is_fresh_only_from_its_stamp_to_the_ttl(
        monkeypatch, later, cached) -> None:
    clock = {"t": 1000.0}
    monkeypatch.setattr(
        R, "time", types.SimpleNamespace(time=lambda: clock["t"]))
    _get()
    clock["t"] = later
    _s, body = _get()
    assert body["cached"] is cached


def test_a_write_drops_an_entry_stamped_in_the_future() -> None:
    R._CACHE[("future",)] = (1e12, {"ok": True})
    _get()
    assert ("future",) not in R._CACHE
    assert len(R._CACHE) == 1


# ------------------------------------------------------------------ 3160 items
@pytest.mark.parametrize("extra", [
    "&items=6655,junk", "&items=6655.0,6655", "&items=,6655,-1,",
])
def test_a_token_that_is_not_an_item_id_is_dropped(extra) -> None:
    _s, good = _get("&items=6655")
    _s, mixed = _get(extra)
    assert good["count"] == 5
    assert _answer(mixed) == _answer(good)


def test_an_unknown_item_id_is_left_out_and_the_reply_says_so() -> None:
    _s, good = _get("&items=6655")
    _s, mixed = _get("&items=6655,0,999999")
    assert mixed["hits"] == good["hits"]
    assert mixed["totals"] == good["totals"]
    assert good["notes"] == []
    assert mixed["notes"] == ["2 unknown item id(s) ignored"]


def test_a_known_item_kept_twice_still_counts_twice() -> None:
    # Positive control: the filter is not a dedupe (two components are legal).
    _s, one = _get("&items=1052")
    _s, two = _get("&items=1052,1052")
    assert two["totals"]["total_raw"] > one["totals"]["total_raw"]


# ------------------------------------------------------------------- 3161 caps
@pytest.mark.parametrize(("name", "start"), [("items", 1001), ("runes", 8000)])
def test_an_oversized_list_is_a_400_before_any_compute(
        monkeypatch, name, start) -> None:
    calls: list[int] = []

    def _fake(*_a):
        calls.append(1)
        return {"ok": True, "hits": [], "notes": [], "count": 0}

    monkeypatch.setattr(R, "_compute", _fake)
    ids = [str(start + i) for i in range(17)]
    status, body = _get(f"&{name}=" + ",".join(ids))
    assert status == 400
    assert body == {"ok": False,
                    "error": f"{name}: 17 values exceeds the limit of 16"}
    assert calls == []
    status, _body = _get(f"&{name}=" + ",".join(ids[:16]))
    assert status == 200
    assert calls == [1]
