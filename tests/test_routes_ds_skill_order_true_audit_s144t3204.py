"""Second true-audit of dashboard/routes_ds_skill_order.py (lane 8).

* S144-T-3204: a cached answer was not tied to the snapshot it came from, so
an old-patch answer was served for up to the TTL after a patch change; and
an answer from a last-good copy (the file on disk could not be read) was
cached as if it were current;
* S144-T-3205: a numeric key the id map could not resolve (the mirror was
missing or held by a writer) was cached as "no skill order";
* S144-T-3206: a client that left was sent a second reply, and logged as a
route failure;
* S144-T-3207: ``str.upper()`` maps the long s U+017F to "S", so a non-ASCII
mode was accepted as SR (this route's site of S144-T-3198);
* S144-T-3208: the cache age was read off the wall clock, so a clock set
back kept an entry past the TTL.
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import types

import pytest

from dashboard import routes_ds_skill_order as rt

_Q_MAX = ["Q", "E", "W", "Q", "Q", "R", "Q", "E", "Q", "E",
          "R", "E", "E", "W", "W", "R", "W", "W"]
_E_MAX = ["E", "Q", "W", "E", "E", "R", "E", "Q", "E", "Q",
          "R", "Q", "Q", "W", "W", "R", "W", "W"]
_PATH = "/api/ds-skill-order?champion=Aatrox"
_BY_KEY = "/api/ds-skill-order?champion=266"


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
    rt._serve_ds_skill_order(h)
    ((status, body),) = h.sends
    return status, json.loads(body)


def _put_snapshot(root: pathlib.Path, patch: str, order: list[str]) -> None:
    (root / patch).mkdir(exist_ok=True)
    doc = {"data": {"Aatrox": {"lolmath": {"skill_order": order}}}}
    (root / patch / "champions.json").write_bytes(json.dumps(doc).encode())


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    root = tmp_path / "daemon_slayer"
    root.mkdir()
    (root / "current.txt").write_bytes(b"16.1.1\n")
    _put_snapshot(root, "16.1.1", _Q_MAX)
    mirror = tmp_path / "ddragon_champions.json"
    mirror.write_bytes(b'{"data": {"A": {"key": "266", "id": "Aatrox"}}}')
    monkeypatch.setattr(rt, "_DS_ROOT", root)
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", mirror)
    rt._reset_caches()
    yield types.SimpleNamespace(root=root, mirror=mirror)
    rt._reset_caches()


# --- S144-T-3204 ----------------------------------------------------------


def test_a_patch_change_is_served_at_once(data) -> None:
    assert _get()[1]["max_order"] == ["Q", "E", "W"]
    _put_snapshot(data.root, "16.2.1", _E_MAX)
    (data.root / "current.txt").write_bytes(b"16.2.1\n")
    body = _get()[1]
    assert (body["max_order"], body["cached"]) == (["E", "Q", "W"], False)
    assert _get()[1]["cached"] is True


def test_a_rewritten_snapshot_is_served_at_once(data) -> None:
    assert _get()[1]["ok"] is True
    _put_snapshot(data.root, "16.1.1", [*_E_MAX, "extra"])  # other size
    body = _get()[1]
    assert (body["ok"], body["cached"]) == (False, False)


def test_a_last_good_answer_is_served_but_not_cached(data) -> None:
    _get()
    (data.root / "16.1.1" / "champions.json").write_bytes(b"{ torn")
    for _ in range(2):
        status, body = _get()
        assert (status, body["ok"], body["cached"]) == (200, True, False)
    _put_snapshot(data.root, "16.1.1", _E_MAX)
    # Same size as the first snapshot, so move the mtime past one clock tick.
    snap = data.root / "16.1.1" / "champions.json"
    later = snap.stat().st_mtime_ns + 5_000_000_000
    os.utime(snap, ns=(later, later))
    assert _get()[1]["max_order"] == ["E", "Q", "W"]


# --- S144-T-3205 ----------------------------------------------------------


def test_an_unresolved_key_is_not_cached(data, monkeypatch) -> None:
    real = pathlib.Path.read_text

    def _locked(self, *a, **k):
        if self == data.mirror:
            raise PermissionError(13, "sharing violation")
        return real(self, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(pathlib.Path, "read_text", _locked)
        for _ in range(2):
            status, body = _get(_BY_KEY)
            assert (status, body["reason"], body["cached"]) == (
                200, "no_skill_order", False)
    body = _get(_BY_KEY)[1]
    assert (body["ok"], body["champion"]) == (True, "Aatrox")


def test_an_unknown_name_is_still_cached() -> None:
    """Control: a good snapshot without the name is a fact worth keeping."""
    path = "/api/ds-skill-order?champion=NotAChamp"
    assert [_get(path)[1]["cached"] for _ in range(2)] == [False, True]


# --- S144-T-3206 ----------------------------------------------------------


@pytest.mark.parametrize("path", [
    _PATH, _PATH + "&mode=zz", "/api/ds-skill-order",
    "/api/ds-skill-order?champion=NotAChamp"])
def test_a_client_that_left_gets_one_reply_and_no_failure_line(
        caplog, path) -> None:
    h = _Handler(path, gone=True)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        rt._serve_ds_skill_order(h)
    assert len(h.sends) == 1
    assert not caplog.records


def test_a_client_that_left_does_not_lose_the_answer() -> None:
    rt._serve_ds_skill_order(_Handler(_PATH, gone=True))
    assert _get()[1]["cached"] is True
    h = _Handler(_PATH, gone=True)
    rt._serve_ds_skill_order(h)
    assert [status for status, _body in h.sends] == [200]


def test_a_client_gone_on_a_503_gets_one_reply(data, monkeypatch) -> None:
    (data.root / "16.1.1" / "champions.json").unlink()
    h = _Handler(_PATH, gone=True)
    rt._serve_ds_skill_order(h)
    assert [status for status, _body in h.sends] == [503]

    def _boom(_champion, _mode, _champions):
        raise PermissionError(13, "sharing violation")

    monkeypatch.setattr(rt, "_compute", _boom)
    h = _Handler(_PATH, gone=True)
    rt._serve_ds_skill_order(h)
    assert [status for status, _body in h.sends] == [503]
    # Control: only the send may be read as a client that has gone.
    assert _get() == (503, {"ok": False, "error": "DS engine compute failed"})


# --- S144-T-3207 ----------------------------------------------------------


def test_a_non_ascii_mode_is_refused_not_folded() -> None:
    status, body = _get(_PATH + "&mode=%C5%BFr")
    assert (status, body["error"]) == (400, "unsupported mode")
    assert not rt._CACHE


@pytest.mark.parametrize(("raw", "mode"), [
    ("sr", "SR"), ("", "SR"), ("%20aram%20", "ARAM"), ("%20", "SR")])
def test_an_ascii_mode_still_folds(raw, mode) -> None:
    assert _get(_PATH + "&mode=" + raw)[1]["mode"] == mode


# --- S144-T-3208 ----------------------------------------------------------


def test_the_ttl_follows_the_monotonic_clock(monkeypatch) -> None:
    clock = types.SimpleNamespace(wall=1_000_000.0, mono=5_000.0)
    monkeypatch.setattr(rt, "time", types.SimpleNamespace(
        time=lambda: clock.wall, monotonic=lambda: clock.mono,
        perf_counter=lambda: clock.mono))
    _get()
    clock.wall -= 100.0  # the clock is set back
    clock.mono += rt._CACHE_TTL_S - 1
    assert _get()[1]["cached"] is True
    clock.wall += rt._CACHE_TTL_S  # wall age 200 s, real age 300 s
    clock.mono += 1
    assert _get()[1]["cached"] is False
