"""GET /api/spike-curve: a fault is never drawn as a weak team (true-audit S144-T-3165 .. 3169).

Defects pinned here, each red before the fix:

- 3165: a scorer that raised, or returned a NaN, read as 0.0 power and was cached. One transient fault drew the
  champion's team weak for 24 h. When only the fully built reference failed, the curve was divided by 1.0, so the
  champion's raw DPS swamped its whole team.
- 3166: a cached reply was sent while the cache lock was held, so one client that did not read blocked every other.
- 3167: a champion the DS patch does not carry answered ok with an all-zero curve, not the documented 400.
- 3168: the id map accepted junk rows, and one failed read was remembered as an empty map until the file changed.
- 3169: ids were parsed with ``int()``, which takes signs, underscores and non-ASCII digits.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import logging
import types
from pathlib import Path
from urllib.parse import quote

import pytest

from dashboard import routes_draft_score
from dashboard import routes_spike_curve as rsc

_SLUGS = {n: f"Champ{n}" for n in range(1, 11)}
_PATH = "/api/spike-curve?ally=1,2,3,4,5&enemy=6,7,8,9,10"
_SECRET = "secret-detail-xyz"
_FULL_BUILD = 6


class _Handler:
    """Records what the route sends, and whether the cache lock was free at that moment."""

    def __init__(self, path: str = _PATH) -> None:
        self.path = path
        self.sent: list[tuple[int, bytes]] = []
        self.lock_free: list[bool] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.lock_free.append(not rsc._RESPONSE_LOCK.locked())
        self.sent.append((status, body))


def _get(path: str = _PATH) -> tuple[int, dict]:
    h = _Handler(path)
    rsc._serve_spike_curve(h)
    assert len(h.sent) == 1
    status, body = h.sent[0]
    return status, json.loads(body, parse_constant=lambda tok: pytest.fail(f"bare {tok} in the reply"))


@pytest.fixture
def engine(monkeypatch):
    """The route over a fake engine: power is level + items, and ``state['fault']`` may override one call."""
    rsc._reset_caches()
    state = {"fault": None, "calls": 0}

    def _compute_dps(_snapshot, slug, *, level, item_ids, **_kw):
        state["calls"] += 1
        power = float(level + len(item_ids))
        if state["fault"] is not None:
            power = state["fault"](slug, level, len(item_ids), power)
        return types.SimpleNamespace(weighted_dps=power)

    snap = types.SimpleNamespace(patch="1.1.1", champions=dict.fromkeys(_SLUGS.values()))
    monkeypatch.setattr("agents.daemon_slayer.dps.compute_dps", _compute_dps)
    monkeypatch.setattr(rsc, "_load_snapshot", lambda: snap)
    monkeypatch.setattr(rsc, "_load_id_to_slug", lambda: dict(_SLUGS))
    monkeypatch.setattr(rsc, "_resolve_archetype", lambda _slug: "carry")
    state["snap"] = snap
    yield state
    rsc._reset_caches()


def _boom(slug, _level, _items, power):
    if slug == "Champ7":
        raise RuntimeError(_SECRET)
    return power


def _no_reference(slug, level, items, power):
    if slug == "Champ7" and level == 18 and items == _FULL_BUILD:
        raise RuntimeError(_SECRET)
    return power


def _one_minute(slug, level, _items, power):
    if slug == "Champ7" and level == 5:
        raise RuntimeError(_SECRET)
    return power


def _nan(slug, _level, _items, power):
    return float("nan") if slug == "Champ7" else power


def _inf(slug, _level, _items, power):
    return float("inf") if slug == "Champ7" else power


def _none(slug, _level, _items, power):
    return None if slug == "Champ7" else power


# --- 3165: a scorer fault -------------------------------------------------


@pytest.mark.parametrize("fault", [_boom, _no_reference, _one_minute, _nan, _inf, _none])
def test_scorer_fault_is_a_503_and_recovers_on_the_next_request(engine, fault, caplog):
    engine["fault"] = fault
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        status, body = _get()
    assert (status, body) == (503, {"ok": False, "error": "power curve unavailable"})
    warned = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warned) == 1
    assert "Champ7" in warned[0]

    engine["fault"] = None
    status, body = _get()
    assert status == 200
    assert body["cached"] is False
    assert body["ally"] == body["enemy"]
    assert body["phases"]["enemy"] == {"early": "yellow", "mid": "yellow", "late": "yellow"}


def test_fault_caches_the_healthy_champions_only(engine):
    engine["fault"] = _boom
    _get()
    slugs = {key.split("|")[0] for key in rsc._CHAMP_CURVE_CACHE}
    assert slugs == {f"Champ{n}" for n in range(1, 7)}
    assert rsc._RESPONSE_CACHE == {}


def test_true_zero_reference_is_a_zero_curve_not_raw_power(engine):
    engine["fault"] = lambda slug, _lv, items, power: (
        0.0 if slug == "Champ7" and items == _FULL_BUILD else power)
    assert rsc._build_champ_curve("Champ7", "carry", "SR") == (0.0,) * 41
    assert _get()[0] == 200


def test_draft_score_leaves_a_faulted_champion_out(engine):
    engine["fault"] = _boom
    resolve = routes_draft_score._SpikeScalingResolver()
    assert resolve(7) is None
    assert resolve(1) is not None


# --- 3166: the send is outside the lock -----------------------------------


def test_no_reply_is_sent_under_the_cache_lock(engine):
    assert _get()[1]["cached"] is False
    h = _Handler()
    rsc._serve_spike_curve(h)
    assert json.loads(h.sent[0][1])["cached"] is True
    assert h.lock_free == [True]


# --- 3167: a champion the DS patch does not carry -------------------------


def test_champion_missing_from_the_ds_patch_is_a_400(engine, caplog):
    del engine["snap"].champions["Champ7"]
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert _get() == (400, {"ok": False, "error": "champion not in the DS patch data"})
    assert not caplog.records
    assert rsc._RESPONSE_CACHE == {}


def test_a_client_gone_before_the_refusal_does_not_raise(engine):
    del engine["snap"].champions["Champ7"]
    h = _Handler()

    def _gone(*_a):
        raise ConnectionAbortedError(10053, "client gone")

    h._send = _gone
    rsc._serve_spike_curve(h)


# --- 3168: the id -> slug map ---------------------------------------------


@pytest.fixture
def champs(tmp_path, monkeypatch):
    path = tmp_path / "ddragon_champions.json"
    monkeypatch.setattr(rsc, "_DDRAGON_CHAMPIONS", path)
    monkeypatch.setattr(rsc, "_ID_TO_SLUG", None)
    monkeypatch.setattr(rsc, "_ID_TO_SLUG_SIG", None)
    return path


def test_id_map_keeps_well_formed_rows_only(champs):
    rows = [
        {"key": "1", "id": "Annie"}, {"key": 22, "id": "Ashe"},
        {"key": True, "id": "Bool"}, {"key": 3.9, "id": "Float"},
        {"key": "-4", "id": "Signed"}, {"key": "1_0", "id": "Under"},
        {"key": "0", "id": "Zero"}, {"key": "6", "id": {"a": 1}},
        {"key": "7", "id": "<b>"}, {"key": "8"}, "row", None,
    ]
    champs.write_bytes(json.dumps({"data": dict(enumerate(rows))}).encode())
    assert rsc._load_id_to_slug() == {1: "Annie", 22: "Ashe"}


@pytest.mark.parametrize("doc", [[], 5, None, {"data": []}, {"data": None}])
def test_id_map_of_the_wrong_shape_is_empty(champs, doc):
    champs.write_bytes(json.dumps(doc).encode())
    assert rsc._load_id_to_slug() == {}


def test_id_map_read_error_is_retried_on_the_unchanged_file(champs, monkeypatch):
    champs.write_bytes(b'{"data": {"Annie": {"key": "1", "id": "Annie"}}}')
    real = Path.read_text

    def _denied(*_a, **_k):
        raise PermissionError(13, "sharing violation")

    monkeypatch.setattr(Path, "read_text", _denied)
    assert rsc._load_id_to_slug() == {}
    monkeypatch.setattr(Path, "read_text", real)
    assert rsc._load_id_to_slug() == {1: "Annie"}


# --- 3169: the id list ----------------------------------------------------


@pytest.mark.parametrize("token", ["+1", "-1", "1_0", "\u0661", "\uff11", "1.0", "1234567", "0", "9" * 5000])
def test_only_a_short_ascii_decimal_is_an_id(engine, token):
    status, body = _get(f"/api/spike-curve?ally=1,2,3,4,{quote(token)}&enemy=6,7,8,9,10")
    assert (status, body) == (400, {"ok": False, "error": "ally / enemy must be comma-separated ints"})


def test_spaces_and_blank_tokens_are_still_accepted(engine):
    assert _get("/api/spike-curve?ally=1,%202,,3,4,5,&enemy=6,7,8,9,10")[0] == 200
