"""Second true-audit of dashboard/routes_ds_statcheck.py (lane 8).

  * S144-T-3193: while a rebuild for a new patch was failing, the answer from
    the old snapshot was cached under the NEW patch, so it was still served
    for up to the TTL after the rebuild had succeeded;
  * S144-T-3194: an engine fault on a champion the snapshot carries was
    answered "unknown champion" and logged at INFO;
  * S144-T-3195: an answer computed against the 0 armor / 0 MR fallback of a
    failed enemy-stat curve was cached, so it outlived the failure;
  * S144-T-3196: a client that left was sent a second reply, and logged as a
    route failure;
  * S144-T-3197: ``str.upper()`` maps the long s U+017F to "S", so a
    non-ASCII mode was computed as SR.

The snapshot, the engine and the curve are stubbed; the numbers are pinned by
tests/test_routes_ds_statcheck.py.
"""
from __future__ import annotations

import json
import logging
import types

import pytest

import agents.daemon_slayer.dps as dps_mod
import coach_integration.enemy_stats as curve_mod
from agents.daemon_slayer.data_loader import DataSnapshot
from core.failed_load_gate import FailedLoadGate
from dashboard import routes_ds_statcheck as rt

_OLD, _NEW = "91.1.1", "91.2.1"
_DPS = {_OLD: 100.0, _NEW: 200.0}
_QUERY = "champion=Caitlyn"
_FIXED = _QUERY + "&target_armor=50&target_mr=40"


class _Handler:
    """BaseHTTPRequestHandler shape; ``gone`` names the call that raises."""

    def __init__(self, query: str, gone: str = "") -> None:
        self.path = "/api/ds-statcheck?" + query
        self.gone = gone
        self.statuses: list[int] = []
        self.body = b""
        self.wfile = self

    def _lost(self, call: str) -> None:
        if self.gone == call:
            raise ConnectionResetError(10054, "reset by peer")

    def send_response(self, code: int) -> None:
        self.statuses.append(code)

    def send_header(self, _k: str, _v: str) -> None:
        pass

    def end_headers(self) -> None:
        self._lost("end_headers")

    def write(self, raw: bytes) -> None:
        self._lost("write")
        self.body += raw


def _get(query: str = _FIXED) -> tuple[int, dict]:
    h = _Handler(query)
    rt._serve_ds_statcheck(h)
    assert len(h.statuses) == 1
    return h.statuses[0], json.loads(h.body.decode("ascii"))


@pytest.fixture(autouse=True)
def engine(tmp_path, monkeypatch):
    """A pointer file, a loader, an engine and a curve that can each fail."""
    box = types.SimpleNamespace(load_fails=False, dps_raises=None,
                                curve_raises=None, computes=0)

    def _point(patch: str) -> None:
        (tmp_path / "current.txt").write_bytes(patch.encode("ascii"))

    def _load(_cls, data_root=None):
        if box.load_fails:
            raise ValueError("torn extract")
        patch = (data_root / "current.txt").read_text(encoding="ascii")
        return types.SimpleNamespace(patch=patch, champions={"Caitlyn": {}})

    def _dps(snapshot, **kw):
        box.computes += 1
        if box.dps_raises is not None:
            raise box.dps_raises
        if kw["champion_id"] != "Caitlyn":
            raise KeyError("Unknown champion id")
        return types.SimpleNamespace(
            champion_name="Caitlyn", stats={"ad": 60.0},
            weighted_dps=_DPS[getattr(snapshot, "patch", _OLD)], phase="mid")

    def _curve(_mode, level):
        if box.curve_raises is not None:
            raise box.curve_raises
        return types.SimpleNamespace(armor=90.0 + level, mr=60.0)

    box.point = _point
    _point(_OLD)
    monkeypatch.setattr(rt, "_DS_DIR", tmp_path)
    monkeypatch.setattr(rt, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    monkeypatch.setattr(DataSnapshot, "load", classmethod(_load))
    monkeypatch.setattr(dps_mod, "compute_dps", _dps)
    monkeypatch.setattr(curve_mod, "compute_enemy_stats", _curve)
    rt._reset_caches()
    yield box
    rt._reset_caches()


# --- S144-T-3193 ----------------------------------------------------------


def test_an_old_patch_answer_is_not_cached_as_the_new_patch(engine) -> None:
    assert _get()[1]["dps"] == _DPS[_OLD]
    engine.point(_NEW)
    engine.load_fails = True
    for _ in range(2):  # the old patch still answers, uncached each time
        _status, body = _get()
        assert (body["dps"], body["cached"]) == (_DPS[_OLD], False)
    engine.load_fails = False
    assert _get()[1]["dps"] == _DPS[_NEW]
    assert _get()[1]["cached"] is True


def test_an_answer_is_cached_while_the_pointer_is_unreadable(
        engine, tmp_path) -> None:
    """Control: with no patch named there is none to mislabel."""
    _get(_QUERY)
    (tmp_path / "current.txt").unlink()
    assert _get()[1]["cached"] is False
    assert _get()[1]["cached"] is True


def test_a_snapshot_with_no_patch_is_still_cached() -> None:
    """Control, the injection seam: an assigned object need not name one."""
    rt._SNAPSHOT = types.SimpleNamespace(champions={"Caitlyn": {}})
    assert _get()[1]["cached"] is False
    assert _get()[1]["cached"] is True


# --- S144-T-3194 ----------------------------------------------------------


@pytest.mark.parametrize("exc", [KeyError("block_index"),
                                 ValueError("bad row")])
def test_an_engine_fault_is_not_an_unknown_champion(
        engine, caplog, exc) -> None:
    engine.dps_raises = exc
    with caplog.at_level(logging.INFO, logger="rc.web_dashboard"):
        assert _get() == (503, {"ok": False,
                                "error": "DS engine compute failed"})
    (rec,) = caplog.records
    assert rec.levelno == logging.WARNING
    assert type(exc).__name__ in rec.getMessage()
    assert rt._CACHE == {}


def test_a_champion_the_snapshot_lacks_is_still_unknown(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="rc.web_dashboard"):
        status, body = _get("champion=Nobody&target_armor=1&target_mr=1")
    assert (status, body["error"]) == (200, "unknown champion")
    assert [r.levelno for r in caplog.records] == [logging.INFO]


def test_any_other_fault_is_a_503_for_an_unknown_name_too(engine) -> None:
    """Control: only a KeyError / ValueError can be a lookup miss."""
    engine.dps_raises = RuntimeError("boom")
    status, body = _get("champion=Nobody&target_armor=1&target_mr=1")
    assert (status, body["error"]) == (503, "DS engine compute failed")


# --- S144-T-3195 ----------------------------------------------------------


@pytest.mark.parametrize("query", [
    _QUERY, _QUERY + "&target_armor=50", _QUERY + "&target_mr=50"])
def test_a_failed_curve_is_not_cached(engine, query) -> None:
    engine.curve_raises = ValueError("torn file")
    _status, body = _get(query)
    assert "default" in (body["inputs"]["armor_source"],
                         body["inputs"]["mr_source"])
    engine.curve_raises = None
    _status, body = _get(query)
    assert body["cached"] is False
    assert "default" not in (body["inputs"]["armor_source"],
                             body["inputs"]["mr_source"])
    assert _get(query)[1]["cached"] is True


def test_explicit_targets_are_cached_while_the_curve_fails(engine) -> None:
    """Control: the curve is not read when both targets are given."""
    engine.curve_raises = ValueError("torn file")
    assert _get()[1]["cached"] is False
    assert _get()[1]["cached"] is True


# --- S144-T-3196 ----------------------------------------------------------


@pytest.mark.parametrize("call", ["end_headers", "write"])
@pytest.mark.parametrize("query", [
    _FIXED, "champion=", _FIXED + "&mode=zz", "champion=Nobody",
    _FIXED + "&items=x"])
def test_a_client_that_left_gets_one_reply_and_no_warning(
        query, call, caplog) -> None:
    h = _Handler(query, gone=call)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        rt._serve_ds_statcheck(h)
    assert len(h.statuses) == 1
    assert caplog.records == []


def test_a_client_that_left_does_not_lose_the_answer(engine) -> None:
    rt._serve_ds_statcheck(_Handler(_FIXED, gone="end_headers"))
    assert _get()[1]["cached"] is True
    assert engine.computes == 1


def test_a_read_error_in_the_compute_is_still_a_503(engine, caplog) -> None:
    """Control: only the send may be read as a client that has gone."""
    engine.dps_raises = PermissionError(13, "sharing violation")
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert _get()[0] == 503
    assert len(caplog.records) == 1


# --- S144-T-3197 ----------------------------------------------------------


def test_a_non_ascii_mode_is_refused_not_folded(engine) -> None:
    status, body = _get(_FIXED + "&mode=%C5%BFr")
    assert (status, body["error"]) == (400, "unsupported mode")
    assert engine.computes == 0
    assert _get(_FIXED + "&mode=sr")[0] == 200
    assert _get(_FIXED + "&mode=")[1]["inputs"]["mode"] == "SR"
