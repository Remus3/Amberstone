"""Second true-audit of dashboard/routes_ds_sweep.py (lane 8).

* S144-T-3170: one read error on the DDragon champion file pinned an empty
id map until that file changed;
* S144-T-3178: an engine fault was answered (and cached for 5 min) as
``no_points``, or as a curve with samples missing, with nothing logged;
* S144-T-3179: a cached curve outlived a change of the champion's archetype;
* S144-T-3180: the cache aged on the wall clock, so a clock stepped back
kept every entry alive until the clock caught up;
* S144-T-3181: level / max / step took ``int()`` spellings (non-ASCII
digits, underscores);
* S144-T-3182: a client that left was sent a second reply, and logged as a
route failure.
"""
from __future__ import annotations

import json
import logging
import types
from pathlib import Path

import pytest

from agents.daemon_slayer import dps_sweep
from dashboard import routes_ds_sweep as rt

_PATH = "/api/ds-sweep?"
_ARABIC_5 = "%D9%A5"
_FAULT = {"ok": False, "error": "DS engine compute failed"}


class _Handler:
    def __init__(self, query: str, gone: bool = False) -> None:
        self.path = _PATH + query
        self.gone = gone
        self.sent: list[tuple[int, dict]] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.sent.append((status, json.loads(body.decode("ascii"))))
        if self.gone:
            raise ConnectionResetError(10054, "reset by peer")


def _get(query: str) -> tuple[int, dict]:
    h = _Handler(query)
    rt._serve_ds_sweep(h)
    assert len(h.sent) == 1
    return h.sent[0]


@pytest.fixture(autouse=True)
def _clean():
    rt._reset_caches()
    yield
    rt._reset_caches()


# --- S144-T-3170 ----------------------------------------------------------


def test_id_map_read_error_is_retried_on_the_unchanged_file(
        tmp_path, monkeypatch) -> None:
    path = tmp_path / "ddragon_champions.json"
    path.write_bytes(b'{"data": {"Annie": {"key": "1", "id": "Annie"}}}')
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", path)
    monkeypatch.setattr(rt, "_ID_TO_SLUG", None)
    monkeypatch.setattr(rt, "_ID_TO_SLUG_SIG", None)

    def _held(*_a, **_k):
        raise PermissionError(13, "sharing violation")

    with monkeypatch.context() as held:
        held.setattr(Path, "read_text", _held)
        assert rt._load_id_to_slug() == {}
    assert rt._load_id_to_slug() == {1: "Annie"}


def test_id_map_parse_error_is_not_reread_until_the_file_changes(
        tmp_path, monkeypatch, caplog) -> None:
    path = tmp_path / "ddragon_champions.json"
    path.write_bytes(b'{"data": ')
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", path)
    monkeypatch.setattr(rt, "_ID_TO_SLUG", None)
    monkeypatch.setattr(rt, "_ID_TO_SLUG_SIG", None)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert rt._load_id_to_slug() == {}
        assert rt._load_id_to_slug() == {}
    assert len(caplog.records) == 1


# --- S144-T-3178 ----------------------------------------------------------


def _faulty(real, exc: Exception, when):
    calls = {"n": 0}

    def _call(*a, **k):
        calls["n"] += 1
        if when(calls["n"]):
            raise exc
        return real(*a, **k)

    return _call


@pytest.mark.parametrize(("exc", "when"), [
    (RuntimeError("boom"), lambda _n: True),
    (RuntimeError("boom"), lambda n: n == 4),
    (RuntimeError("boom"), lambda n: n == 13),
    (KeyError("type"), lambda _n: True),
], ids=["every-sample", "one-sample", "last-sample", "internal-keyerror"])
def test_an_engine_fault_is_a_503_and_recovers(
        monkeypatch, caplog, exc, when) -> None:
    with monkeypatch.context() as broken:
        broken.setattr(dps_sweep, "compute_dps",
                       _faulty(dps_sweep.compute_dps, exc, when))
        with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
            assert _get("champion=Caitlyn") == (503, _FAULT)
    assert len(caplog.records) == 1
    assert "Caitlyn" in caplog.text
    assert rt._CACHE == {}
    status, body = _get("champion=Caitlyn")
    assert (status, body["ok"], body["count"]) == (200, True, 13)


def test_a_level_axis_fault_is_a_503(monkeypatch) -> None:
    def _broken(*_a, **_k):
        raise KeyError("type")

    monkeypatch.setattr(dps_sweep, "compute_dps_curve", _broken)
    assert _get("champion=Caitlyn&axis=level") == (503, _FAULT)


@pytest.mark.parametrize("query", [
    "champion=NotAChampionXYZ",
    "champion=Caitlyn&item_ids=99999999",
    "champion=Caitlyn&item_ids=3031,99999999&axis=level",
])
def test_an_unknown_champion_or_item_stays_no_points(query) -> None:
    status, body = _get(query)
    assert (status, body["ok"], body["reason"]) == (200, False, "no_points")


# --- S144-T-3179 ----------------------------------------------------------


def test_an_archetype_change_is_served_at_once(monkeypatch) -> None:
    box = {"arch": "carry"}
    monkeypatch.setattr(rt, "_resolve_archetype", lambda _slug: box["arch"])
    carry = _get("champion=Caitlyn")[1]
    box["arch"] = "tank"
    tank = _get("champion=Caitlyn")[1]
    assert carry["item_ids"] == list(rt._ARCHETYPE_BUILDS["carry"])
    assert tank["item_ids"] == list(rt._ARCHETYPE_BUILDS["tank"])
    assert tank["cached"] is False
    assert tank["points"] != carry["points"]
    assert _get("champion=Caitlyn")[1]["cached"] is True


# --- S144-T-3180 ----------------------------------------------------------


def test_the_cache_ages_on_the_monotonic_clock(monkeypatch) -> None:
    clock = {"wall": 1e9, "mono": 50.0}
    monkeypatch.setattr(rt, "time", types.SimpleNamespace(
        time=lambda: clock["wall"], monotonic=lambda: clock["mono"]))
    assert _get("champion=Caitlyn")[1]["cached"] is False
    clock["wall"] -= 86400.0
    clock["mono"] += rt._CACHE_TTL_S - 1
    assert _get("champion=Caitlyn")[1]["cached"] is True
    clock["mono"] += 1
    assert _get("champion=Caitlyn")[1]["cached"] is False


# --- S144-T-3181 ----------------------------------------------------------


@pytest.mark.parametrize(("raw", "want"), [
    (_ARABIC_5, 11), ("1_8", 11), ("abc", 11), ("", 11), ("5.0", 11),
    ("9" * 5000, 11), ("7", 7), ("-3", 1), ("99", 18), ("007", 7),
    ("%2B7", 7),
])
def test_level_is_an_ascii_decimal_or_the_default(raw, want) -> None:
    assert _get(f"champion=Caitlyn&level={raw}")[1]["level"] == want


# --- S144-T-3182 ----------------------------------------------------------


@pytest.mark.parametrize("query", [
    "champion=Caitlyn", "champion=", "champion=Caitlyn&axis=zz",
])
def test_a_client_that_left_gets_one_reply_and_no_warning(
        query, caplog) -> None:
    h = _Handler(query, gone=True)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        rt._serve_ds_sweep(h)
    assert len(h.sent) == 1
    assert caplog.records == []


def test_a_client_that_left_does_not_lose_the_computed_curve() -> None:
    rt._serve_ds_sweep(_Handler("champion=Caitlyn", gone=True))
    assert _get("champion=Caitlyn")[1]["cached"] is True
