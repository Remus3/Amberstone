"""Second true-audit of dashboard/routes_ds_matchup.py (lane 8).

  * S144-T-3188: a read error on the DDragon mirror was remembered as if the
    file had been read, so numeric keys stayed unresolved until it changed;
    and a junk mirror entry (a bool or float key, a dict id) became a champion;
  * S144-T-3199: a malformed engine reply (no_matchup) was cached, so it was
    still served for up to the TTL after the engine answered properly;
  * S144-T-3200: a client that left was sent a second reply, and logged as a
    route failure;
  * S144-T-3201: ``str.upper()`` maps the long s U+017F to "S", so a
    non-ASCII mode was computed as SR;
  * S144-T-3202: the cache age was read off the wall clock, so a clock set
    back kept an entry past the TTL.

The engine is stubbed at ``core.daemon_slayer_client.matchup``; the numbers
are pinned by tests/test_routes_ds_matchup.py.
"""
from __future__ import annotations

import json
import logging
import pathlib
import types

import pytest

from core import daemon_slayer_client
from dashboard import routes_ds_matchup as rt

_PATH = "/api/ds-matchup?champ_a=Vayne&champ_b=Lux"
_GOOD = {
    "verdict": "trade", "net_swing": 0.2,
    "pct_a_removed": 0.35, "pct_b_removed": 0.55,
    "dmg_a_to_b": 412.7, "dmg_b_to_a": 268.3,
    "a_can_full_combo": True, "b_can_full_combo": False, "notes": [],
}


class _Handler:
    def __init__(self, path: str, gone: bool = False) -> None:
        self.path = path
        self.gone = gone
        self.sends: list[tuple[int, bytes]] = []

    def _send(self, status: int, body: bytes, _ctype: str) -> None:
        self.sends.append((status, body))
        if self.gone:
            raise ConnectionResetError(10054, "reset by peer")


def _get(path: str = _PATH) -> tuple[int, dict]:
    h = _Handler(path)
    rt._serve_ds_matchup(h)
    ((status, body),) = h.sends
    return status, json.loads(body)


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    box = types.SimpleNamespace(reply=dict(_GOOD), raises=None, calls=0)

    def _matchup(_a, _b, **_kw):
        box.calls += 1
        if box.raises is not None:
            raise box.raises
        return box.reply

    monkeypatch.setattr(daemon_slayer_client, "matchup", _matchup)
    rt._reset_caches()
    yield box
    rt._reset_caches()


# --- S144-T-3188 ----------------------------------------------------------


@pytest.fixture
def mirror(tmp_path, monkeypatch):
    path = tmp_path / "ddragon_champions.json"
    path.write_bytes(b'{"data": {"Vayne": {"key": "67", "id": "Vayne"}}}')
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", path)
    monkeypatch.setattr(rt, "_ID_TO_SLUG", None)
    return path


def test_id_map_read_error_is_retried_on_the_unchanged_file(
        mirror, monkeypatch) -> None:
    def _locked(*_a, **_k):
        raise PermissionError(13, "sharing violation")

    with monkeypatch.context() as m:
        m.setattr(pathlib.Path, "read_text", _locked)
        assert rt._resolve_champion("67") == "67"
    assert rt._resolve_champion("67") == "Vayne"


def test_a_torn_mirror_is_not_reread_until_it_changes(
        mirror, monkeypatch) -> None:
    """Control: bad content is a fact about the file, unlike a read error."""
    mirror.write_bytes(b'{"data": {"Vay')
    real, reads = pathlib.Path.read_text, []

    def _counting(self, *a, **k):
        reads.append(self)
        return real(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", _counting)
    for _ in range(3):
        assert rt._resolve_champion("67") == "67"
    assert reads == [mirror]


@pytest.mark.parametrize("entry", [
    {"key": True, "id": "Junk"},
    {"key": 1.9, "id": "Junk"},
    {"key": "-1", "id": "Junk"},
    {"key": "\u0661", "id": "Junk"},
    {"key": "0", "id": "Junk"},
    {"key": "1", "id": {"x": 1}},
    {"key": "1", "id": "Bad\nSlug"},
    {"key": "9" * 10, "id": "Junk"},
])
def test_a_junk_mirror_entry_is_not_a_champion(mirror, entry) -> None:
    good = {"key": "67", "id": "Vayne"}
    mirror.write_bytes(json.dumps({"data": {"J": entry, "V": good}}).encode())
    assert rt._load_id_to_slug() == {67: "Vayne"}


def test_an_int_mirror_key_still_resolves(mirror) -> None:
    mirror.write_bytes(b'{"data": {"V": {"key": 67, "id": "Vayne"}}}')
    assert rt._load_id_to_slug() == {67: "Vayne"}


# --- S144-T-3199 ----------------------------------------------------------


@pytest.mark.parametrize("bad", [{"junk": 1}, dict(_GOOD, net_swing=None)])
def test_a_malformed_reply_is_not_cached(engine, bad) -> None:
    engine.reply = bad
    for _ in range(2):
        status, body = _get()
        assert (status, body["reason"], body["cached"]) == (
            200, "no_matchup", False)
    engine.reply = dict(_GOOD)
    assert _get()[1]["ok"] is True
    assert _get()[1]["cached"] is True
    assert engine.calls == 3


# --- S144-T-3200 ----------------------------------------------------------


@pytest.mark.parametrize("path", [
    _PATH, _PATH + "&mode=zz", "/api/ds-matchup?champ_b=Lux"])
@pytest.mark.parametrize("reply", [_GOOD, None, {"junk": 1}])
def test_a_client_that_left_gets_one_reply_and_no_failure_line(
        engine, caplog, path, reply) -> None:
    engine.reply = reply
    h = _Handler(path, gone=True)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        rt._serve_ds_matchup(h)
    assert len(h.sends) == 1
    assert not [r for r in caplog.records if "failed" in r.getMessage()]


def test_a_cached_reply_to_a_client_that_left_is_one_reply(engine) -> None:
    _get()
    h = _Handler(_PATH, gone=True)
    rt._serve_ds_matchup(h)
    assert [status for status, _body in h.sends] == [200]


def test_a_client_that_left_does_not_lose_the_answer(engine) -> None:
    rt._serve_ds_matchup(_Handler(_PATH, gone=True))
    assert _get()[1]["cached"] is True
    assert engine.calls == 1


def test_a_client_gone_during_a_compute_failure_gets_one_reply(
        engine) -> None:
    engine.raises = RuntimeError("boom")
    h = _Handler(_PATH, gone=True)
    rt._serve_ds_matchup(h)
    assert [status for status, _body in h.sends] == [503]


def test_an_os_error_in_the_compute_is_still_a_503(engine) -> None:
    """Control: only the send may be read as a client that has gone."""
    engine.raises = PermissionError(13, "sharing violation")
    assert _get() == (503, {"ok": False, "error": "DS engine compute failed"})


# --- S144-T-3201 ----------------------------------------------------------


def test_a_non_ascii_mode_is_refused_not_folded(engine) -> None:
    status, body = _get(_PATH + "&mode=%C5%BFr")
    assert (status, body["error"]) == (400, "unsupported mode")
    assert engine.calls == 0


@pytest.mark.parametrize(("raw", "mode"), [
    ("sr", "SR"), ("", "SR"), ("%20aram%20", "ARAM"), ("%20", "SR")])
def test_an_ascii_mode_still_folds(raw, mode) -> None:
    assert _get(_PATH + "&mode=" + raw)[1]["mode"] == mode


# --- S144-T-3202 ----------------------------------------------------------


def test_the_ttl_follows_the_monotonic_clock(engine, monkeypatch) -> None:
    clock = types.SimpleNamespace(wall=1_000_000.0, mono=5_000.0)
    monkeypatch.setattr(rt, "time", types.SimpleNamespace(
        time=lambda: clock.wall, monotonic=lambda: clock.mono))
    _get()
    clock.wall -= 3600.0  # the clock is set back an hour
    clock.mono += rt._CACHE_TTL_S - 1
    body = _get()[1]
    assert (body["cached"], body["elapsed_ms"]) == (True, 0)
    clock.mono += 1
    assert _get()[1]["cached"] is False
    assert engine.calls == 2
