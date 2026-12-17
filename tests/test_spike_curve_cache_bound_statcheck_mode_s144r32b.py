"""S144-R-32 (b1) + (b2) - /api/spike-curve bounds its response cache, and
/api/ds-statcheck refuses a mode outside its allow-list.

Defects (measured at lane/queue 71c6784a9):
  (b1) ``dashboard/routes_spike_curve.py`` ``_RESPONSE_CACHE`` was TTL-checked
       on READ only and written with no eviction and no cap. Its key is any
       two valid 5-champion teams plus a mode (``_response_cache_key``), so
       the key space is effectively unbounded: every distinct team pair
       stayed resident for the process lifetime. It was never in RM-1329's
       module list.
  (b2) ``dashboard/routes_ds_statcheck.py`` took ``mode`` as any caller
       string: it went into the response-cache key, to
       ``compute_enemy_stats(mode.lower(), ...)``, to the engine, and back to
       the caller as ``inputs.mode`` (the RM-1330 echo shape). The S144-Q-60
       census missed it because it parses through ``_first(qs, "mode")``.

Contract pinned here:
  * (b1) the RM-1329 ``_cache_put`` discipline of routes_ds_statcheck:
    store, drop every expired entry, and past ``_CACHE_MAX`` (256) drop the
    oldest; the newest entry is still a cache hit; a fresh entry survives a
    write.
  * (b2) an unsupported mode answers 400 with a fixed line and the supported
    list, never the caller's value; the engine is not called and nothing is
    cached; a blank or absent mode still defaults to SR, and every listed
    mode is accepted (case-insensitive).

Engines are stubbed (spike_curve ``_load_snapshot`` / ``_team_curve`` /
``_load_id_to_slug``; statcheck ``_load_engine``), so these tests pin the
cache and validation contracts, not curve or stat numbers (those are
tests/test_routes_spike_curve.py and tests/test_routes_ds_statcheck.py).

ASCII only - use " - " for a clause break (repo hard rule).
"""

from __future__ import annotations

import io
import json
import time
import types

import pytest

from dashboard import routes_ds_statcheck as statcheck
from dashboard import routes_spike_curve as rsc

# --------------------------------------------------------------------------
# (b1) routes_spike_curve response cache bound
# --------------------------------------------------------------------------


class _SpikeHarness:
    def __init__(self, path: str) -> None:
        self.path = path
        self.status: int | None = None
        self.body = b""

    def _send(self, status, body, content_type) -> None:
        self.status = status
        self.body = body

    def parsed(self) -> dict:
        return json.loads(self.body.decode("utf-8"))


_ENEMY = (1, 2, 3, 4, 5)
_TAG = "patch-under-test"


@pytest.fixture
def spike(monkeypatch):
    rsc._reset_caches()
    calls = {"team_curve": 0}
    id_map = {n: f"champ{n}" for n in range(1, 5000)}

    def _fake_team_curve(champ_ids, mode, id_to_slug):
        calls["team_curve"] += 1
        return [{"minute": m, "power": float(m)} for m in range(41)]

    monkeypatch.setattr(rsc, "_load_id_to_slug", lambda: id_map)
    monkeypatch.setattr(rsc, "_load_snapshot", object)
    monkeypatch.setattr(rsc, "_snapshot_tag", lambda snap: _TAG)
    monkeypatch.setattr(rsc, "_team_curve", _fake_team_curve)
    yield calls
    rsc._reset_caches()


def _ally(i: int) -> tuple[int, ...]:
    base = 10 + 5 * i
    return (base, base + 1, base + 2, base + 3, base + 4)


def _spike_do(ally: tuple[int, ...]) -> _SpikeHarness:
    path = ("/api/spike-curve?ally=" + ",".join(map(str, ally))
            + "&enemy=" + ",".join(map(str, _ENEMY)))
    h = _SpikeHarness(path)
    rsc._serve_spike_curve(h)
    return h


def test_spike_curve_declares_cache_max_256() -> None:
    assert getattr(rsc, "_CACHE_MAX", None) == 256


def test_spike_curve_cache_never_exceeds_cap_and_keeps_newest(spike) -> None:
    n = 257
    for i in range(n):
        h = _spike_do(_ally(i))
        assert h.status == 200, h.body
        assert h.parsed()["cached"] is False
    assert len(rsc._RESPONSE_CACHE) <= 256
    # the newest is still a hit, and served without a recompute
    before = spike["team_curve"]
    h = _spike_do(_ally(n - 1))
    assert h.status == 200
    assert h.parsed()["cached"] is True
    assert spike["team_curve"] == before
    # the oldest was the one evicted
    oldest_key = rsc._response_cache_key(list(_ally(0)), list(_ENEMY), "SR")
    assert oldest_key not in rsc._RESPONSE_CACHE


def test_spike_curve_write_drops_expired_and_keeps_fresh(spike) -> None:
    now = time.monotonic()  # the cache ages on the monotonic clock (S144-R-33 (b))
    rsc._RESPONSE_CACHE["stale"] = (
        now - rsc._RESPONSE_TTL_S - 5.0, {"ok": True}, _TAG)
    rsc._RESPONSE_CACHE["fresh"] = (now - 1.0, {"ok": True}, _TAG)
    h = _spike_do(_ally(0))
    assert h.status == 200
    assert "stale" not in rsc._RESPONSE_CACHE
    assert "fresh" in rsc._RESPONSE_CACHE
    key = rsc._response_cache_key(list(_ally(0)), list(_ENEMY), "SR")
    assert key in rsc._RESPONSE_CACHE


# --------------------------------------------------------------------------
# (b2) routes_ds_statcheck mode allow-list
# --------------------------------------------------------------------------


class _StatcheckHarness:
    def __init__(self, path: str) -> None:
        self.path = path
        self.status: int | None = None
        self.wfile = io.BytesIO()

    def send_response(self, code: int) -> None:
        self.status = code

    def send_header(self, name: str, value: str) -> None:
        pass

    def end_headers(self) -> None:
        pass

    def parsed(self) -> dict:
        return json.loads(self.wfile.getvalue().decode("utf-8"))


@pytest.fixture
def stat(monkeypatch):
    statcheck._reset_caches()
    calls = {"engine": 0, "modes": []}

    def _fake_dps(snap, *, champion_id, mode, **_kw):
        calls["modes"].append(mode)
        return types.SimpleNamespace(
            champion_name=champion_id, stats={"ad": 60.0},
            weighted_dps=100.0, phase="mid")

    def _fake_load():
        calls["engine"] += 1
        return (None, _fake_dps)

    monkeypatch.setattr(statcheck, "_load_engine", _fake_load)
    yield calls
    statcheck._reset_caches()


def _stat_do(qs: str) -> _StatcheckHarness:
    # target_armor / target_mr pinned so the auto enemy-stat curve is never
    # consulted.
    h = _StatcheckHarness(
        "/api/ds-statcheck?champion=Caitlyn&target_armor=80&target_mr=30" + qs)
    statcheck._serve_ds_statcheck(h)
    return h


def test_statcheck_unsupported_mode_is_400_fixed_line(stat) -> None:
    h = _stat_do("&mode=ZZQ")
    assert h.status == 400
    body = h.parsed()
    assert body["ok"] is False
    assert body["error"] == "unsupported mode"
    assert body["supported"] == ["SR", "ARAM", "ARENA", "BRAWL"]
    assert "ZZQ" not in json.dumps(body)
    assert stat["engine"] == 0
    assert stat["modes"] == []
    assert len(statcheck._CACHE) == 0


def test_statcheck_mode_marker_never_echoed(stat) -> None:
    h = _stat_do("&mode=%3Cscript%3E")
    assert h.status == 400
    assert "script" not in json.dumps(h.parsed()).lower()
    assert stat["engine"] == 0


@pytest.mark.parametrize("qs", ["", "&mode=", "&mode=%20%20"])
def test_statcheck_blank_or_absent_mode_defaults_sr(stat, qs) -> None:
    h = _stat_do(qs)
    assert h.status == 200, h.wfile.getvalue()
    body = h.parsed()
    assert body["ok"] is True
    assert body["inputs"]["mode"] == "SR"
    assert stat["modes"] == ["SR"]


@pytest.mark.parametrize("raw,want", [
    ("sr", "SR"), ("ARAM", "ARAM"), ("arena", "ARENA"), ("Brawl", "BRAWL"),
])
def test_statcheck_listed_modes_accepted(stat, raw, want) -> None:
    h = _stat_do(f"&mode={raw}")
    assert h.status == 200, h.wfile.getvalue()
    assert h.parsed()["inputs"]["mode"] == want
    assert stat["modes"] == [want]


def test_statcheck_web_caller_modes_are_all_supported() -> None:
    """The panel sends only listed modes (no client fold).

    S144-U-682: the panel's own _DSS_MODE_MAP is gone; it reads the shared
    dsModeForQueue in web/js/lib/ds_queue_mode.js, whose _DS_MODE_BY_FAMILY
    names each queue family's DS mode (S144-U-907).
    """
    import re
    from pathlib import Path

    web = Path(__file__).resolve().parent.parent / "web" / "js"
    js = (web / "panels" / "ds_statcheck.js").read_text(encoding="utf-8")
    assert 'import { dsModeForQueue } from "../lib/ds_queue_mode.js";' in js
    assert "const mode = dsModeForQueue(cs.queue_id);" in js
    assert "_DSS_MODE_MAP" not in js
    lib = (web / "lib" / "ds_queue_mode.js").read_text(encoding="utf-8")
    block = lib[lib.index("const _DS_MODE_BY_FAMILY"):]
    block = block[:block.index("}));")]
    sent = set(re.findall(r'"([A-Z]+)"', block))
    assert sent, "no modes parsed from _DS_MODE_BY_FAMILY"
    assert sent <= set(statcheck._SUPPORTED_MODES)
