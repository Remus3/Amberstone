"""Second true-audit of dashboard/routes_ds_profile.py (lane 8).

* S144-T-3183: one read error on the DDragon champion file pinned an empty
id map until that file changed;
* S144-T-3164 (this route's site): a cache hit was sent while holding the
cache lock, so one slow client blocked every other request;
* S144-T-3185: a numeric champion asked for before the mirror was ever read
was answered ``no_profile``, as if the champion had no data;
* S144-T-3186: the cache aged on the wall clock, so a clock stepped back
kept every entry alive until the clock caught up;
* S144-T-3187: a client that left was sent a second reply, and logged as a
route failure.
"""
from __future__ import annotations

import json
import logging
import types
from pathlib import Path

import pytest

from dashboard import routes_ds_profile as rt

_ANNIE = b'{"data": {"Annie": {"key": "1", "id": "Annie"}}}'
_FAULT = {"ok": False, "error": "DS engine compute failed"}


class _Handler:
    def __init__(self, query: str, gone: bool = False) -> None:
        self.path = "/api/ds-profile?" + query
        self.gone = gone
        self.sent: list[tuple[int, dict]] = []
        self.lock_held: list[bool] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.lock_held.append(rt._CACHE_LOCK.locked())
        self.sent.append((status, json.loads(body.decode("ascii"))))
        if self.gone:
            raise ConnectionResetError(10054, "reset by peer")


def _get(query: str) -> tuple[int, dict]:
    h = _Handler(query)
    rt._serve_ds_profile(h)
    assert len(h.sent) == 1
    return h.sent[0]


@pytest.fixture(autouse=True)
def _clean():
    rt._reset_caches()
    yield
    rt._reset_caches()


@pytest.fixture
def champs_file(tmp_path, monkeypatch):
    path = tmp_path / "ddragon_champions.json"
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", path)
    for name in ("_ID_TO_SLUG", "_ID_TO_SLUG_SIG", "_AXIS_MAX",
                 "_AXIS_MAX_SLUGS"):
        monkeypatch.setattr(rt, name, None)
    return path


def _held(*_a, **_k):
    raise PermissionError(13, "sharing violation")


# --- S144-T-3183 ----------------------------------------------------------


def test_id_map_read_error_is_retried_on_the_unchanged_file(
        champs_file, monkeypatch) -> None:
    champs_file.write_bytes(_ANNIE)
    with monkeypatch.context() as held:
        held.setattr(Path, "read_text", _held)
        assert rt._load_id_to_slug() == {}
    assert rt._load_id_to_slug() == {1: "Annie"}


def test_id_map_parse_error_is_not_reread_until_the_file_changes(
        champs_file, caplog) -> None:
    champs_file.write_bytes(b'{"data": ')
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert rt._load_id_to_slug() == {}
        assert rt._load_id_to_slug() == {}
    assert len(caplog.records) == 1


# --- S144-T-3164 ----------------------------------------------------------


def test_no_reply_is_sent_under_the_cache_lock() -> None:
    miss, hit = _Handler("champion=Vayne"), _Handler("champion=Vayne")
    rt._serve_ds_profile(miss)
    rt._serve_ds_profile(hit)
    assert (miss.sent[0][1]["cached"], hit.sent[0][1]["cached"]) == (
        False, True)
    assert miss.lock_held == hit.lock_held == [False]


# --- S144-T-3185 ----------------------------------------------------------


def test_a_numeric_champion_with_no_map_is_a_503_and_recovers(
        champs_file, monkeypatch) -> None:
    champs_file.write_bytes(_ANNIE)
    with monkeypatch.context() as held:
        held.setattr(Path, "read_text", _held)
        assert _get("champion=1") == (503, _FAULT)
    assert rt._CACHE == {}
    status, body = _get("champion=1")
    assert (status, body["ok"], body["champion"]) == (200, True, "Annie")


def test_an_unknown_numeric_key_with_a_map_stays_no_profile(
        champs_file) -> None:
    champs_file.write_bytes(_ANNIE)
    status, body = _get("champion=99999")
    assert (status, body["reason"], body["champion"]) == (
        200, "no_profile", "99999")


# --- S144-T-3186 ----------------------------------------------------------


def test_the_cache_ages_on_the_monotonic_clock(monkeypatch) -> None:
    clock = {"wall": 1e9, "mono": 50.0}
    monkeypatch.setattr(rt, "time", types.SimpleNamespace(
        time=lambda: clock["wall"], monotonic=lambda: clock["mono"]))
    assert _get("champion=Vayne")[1]["cached"] is False
    clock["wall"] -= 86400.0
    clock["mono"] += rt._CACHE_TTL_S - 1
    assert _get("champion=Vayne")[1]["cached"] is True
    clock["mono"] += 1
    assert _get("champion=Vayne")[1]["cached"] is False


# --- S144-T-3187 ----------------------------------------------------------


@pytest.mark.parametrize("query", [
    "champion=Vayne", "champion=", "champion=Vayne&mode=zz",
    "champion=NotAChampionXYZ",
])
def test_a_client_that_left_gets_one_reply_and_no_warning(
        query, caplog) -> None:
    h = _Handler(query, gone=True)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        rt._serve_ds_profile(h)
    assert len(h.sent) == 1
    assert caplog.records == []


def test_a_client_that_left_does_not_lose_the_computed_profile() -> None:
    rt._serve_ds_profile(_Handler("champion=Vayne", gone=True))
    assert _get("champion=Vayne")[1]["cached"] is True
