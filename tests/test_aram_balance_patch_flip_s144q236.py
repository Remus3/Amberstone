"""S144-Q-236 (ARAM balance site): the ARAM balance line and grid follow a
DS patch flip.

``core/aram_balance_context.py`` read ``data/daemon_slayer/current.txt`` and
that patch's ``champions.json`` ONCE, at import, and kept the three maps
(coach-prompt balance pairs, the dashboard grid, the name alias map) for the
process lifetime; a failed import read stayed empty until a restart.
``dashboard/routes_aram_balance.py`` then memoized its (patch, grid) pair for
the process lifetime on top. ``tools/daemon_slayer_extract.py`` rewrites
``current.txt`` from another process, so after an extract the ARAM coach line
and the /api/aram-balance panel kept the old patch's modifiers (and the old
patch label) until RC restarted, and a champion new in the patch rendered
"no ARAM changes".

Now the maps record the patch they were built from and rebuild when the
pointer names another one; an unreadable, blank or refused pointer, or a
failed rebuild for the new patch, keeps serving the maps already loaded
(backoff through a ``FailedLoadGate``, one warning per failure streak); a
failed import read is retried instead of kept; maps assigned from outside
(the test seam) are served as set. The route reads the grid and the patch on
every request.

The module is exercised as a fresh copy loaded from a temp tree
(``<tmp>/core/aram_balance_context.py`` beside ``<tmp>/data/daemon_slayer``)
so its import-time build reads fixture data, exactly as at RC start.
"""
from __future__ import annotations

import importlib.util
import itertools
import json
import logging
import shutil
import time
from pathlib import Path

import pytest

import core.aram_balance_context as abc
from dashboard import routes_aram_balance as route

_A = "91.1.1"
_B = "91.2.1"
_GONE = "91.3.1"
_SRC = Path(abc.__file__)
_SEQ = itertools.count()


class _Clock:
    def __init__(self) -> None:
        self.now = 4_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "monotonic", c)
    return c


@pytest.fixture(autouse=True)
def _fresh_route():
    route._reset_caches()
    yield
    route._reset_caches()


def _champ(cid: str, name: str, **aram) -> dict:
    return {"id": cid, "name": name, "lolmath": {"aram_modifiers": aram}}


def _patch_a() -> dict:
    return {
        "Ahri": _champ("Ahri", "Ahri", aramDamageDealt=1.05),
        "MissFortune": _champ("MissFortune", "Miss Fortune",
                              aramDamageTaken=0.95),
    }


def _patch_b() -> dict:
    return {
        "Ahri": _champ("Ahri", "Ahri", aramDamageDealt=0.9,
                       aramHealing=1.2),
        "MissFortune": _champ("MissFortune", "Miss Fortune"),
        # New in B, with a display name unlike its id.
        "Zorbqq": _champ("Zorbqq", "Zorb'Q Q", aramDamageTaken=1.1),
    }


def _write(ds: Path, patch: str, rows: dict) -> None:
    (ds / patch).mkdir(parents=True, exist_ok=True)
    (ds / patch / "champions.json").write_text(
        json.dumps({"data": rows}), encoding="utf-8")


def _flip(ds: Path, patch: str) -> None:
    (ds / "current.txt").write_text(patch + "\n", encoding="utf-8")


def _tree(tmp_path: Path, *, with_a: bool = True) -> Path:
    ds = tmp_path / "data" / "daemon_slayer"
    ds.mkdir(parents=True)
    if with_a:
        _write(ds, _A, _patch_a())
    _write(ds, _B, _patch_b())
    _flip(ds, _A)
    return ds


def _load(tmp_path: Path):
    """A fresh copy of core/aram_balance_context.py whose import-time build
    reads <tmp_path>/data/daemon_slayer."""
    core_dir = tmp_path / "core"
    core_dir.mkdir(exist_ok=True)
    dst = core_dir / "aram_balance_context.py"
    shutil.copyfile(_SRC, dst)
    name = f"_aram_balance_q236_copy_{next(_SEQ)}"
    spec = importlib.util.spec_from_file_location(name, dst)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _count_reads(monkeypatch, mod) -> list:
    calls: list = []
    real = mod._read_champion_data

    def counting():
        calls.append(1)
        return real()

    monkeypatch.setattr(mod, "_read_champion_data", counting)
    return calls


# --------------------------------------------------------------------------
# the flip itself
# --------------------------------------------------------------------------

def test_import_build_serves_the_named_patch(tmp_path):
    _tree(tmp_path)
    m = _load(tmp_path)
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)
    assert m.get_balance_mults("Miss Fortune") == (1.0, 0.95)


def test_flip_rebuilds_every_accessor(tmp_path):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)
    _flip(ds, _B)
    assert m.get_balance_mults("Ahri") == (0.9, 1.0)
    # Neutral in B: dropped from the maps, not kept from A.
    assert m.get_balance_mults("Miss Fortune") == (1.0, 1.0)
    assert m.balance_grid_for("Ahri") == {"aramDamageDealt": 0.9,
                                          "aramHealing": 1.2}
    assert m.balance_grid_map() == {
        "Ahri": {"aramDamageDealt": 0.9, "aramHealing": 1.2},
        "Zorbqq": {"aramDamageTaken": 1.1},
    }
    assert m.aram_balance_line("Ahri", "ARAM") == (
        "ARAM balance: you deal -10% damage")


def test_flip_rebuilds_the_alias_map(tmp_path):
    """A champion new in the patch resolves by id and by display name."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    assert m.get_balance_mults("Zorb'Q Q") == (1.0, 1.0)
    _flip(ds, _B)
    assert m.get_balance_mults("Zorbqq") == (1.0, 1.1)
    assert m.get_balance_mults("Zorb'Q Q") == (1.0, 1.1)
    assert m.aram_balance_line("Zorb'Q Q", "KIWI") == (
        "ARAM balance: you take +10% damage")


def test_flip_back_rebuilds_again(tmp_path):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    _flip(ds, _B)
    assert m.get_balance_mults("Ahri") == (0.9, 1.0)
    _flip(ds, _A)
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)


def test_same_patch_reads_champions_json_once(tmp_path, monkeypatch):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    for _ in range(5):
        m.get_balance_mults("Ahri")
        m.balance_grid_map()
    assert calls == []
    _flip(ds, _B)
    for _ in range(5):
        m.get_balance_mults("Ahri")
    assert len(calls) == 1


# --------------------------------------------------------------------------
# fail-soft directions
# --------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [b"", b"   \r\n", b"../outside", b"a/b",
                                 b"\xff\xfe\x00"])
def test_unusable_pointer_keeps_the_loaded_maps(tmp_path, monkeypatch, raw):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    (ds / "current.txt").write_bytes(raw)
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)
    assert m.balance_grid_for("Miss Fortune") == {"aramDamageTaken": 0.95}
    assert calls == []


def test_missing_pointer_keeps_the_loaded_maps(tmp_path):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    (ds / "current.txt").unlink()
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)


def test_failed_rebuild_keeps_old_maps_backs_off_and_warns_once(
        tmp_path, caplog, clock):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    _flip(ds, _GONE)  # the extract has not written the new patch yet
    with caplog.at_level(logging.WARNING, logger=m.log.name):
        assert m.get_balance_mults("Ahri") == (1.05, 1.0)
        assert m.balance_grid_map()["Ahri"] == {"aramDamageDealt": 1.05}
        assert m.get_balance_mults("Ahri") == (1.05, 1.0)
        # Past the backoff the rebuild is retried and fails again: the
        # same streak, no second warning.
        clock.advance(m._GATE.retry_after_s + 1.0)
        assert m.get_balance_mults("Ahri") == (1.05, 1.0)
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    msg = warnings[0].getMessage()
    assert _GONE not in msg and str(tmp_path) not in msg
    # The new patch lands: inside the backoff the old maps are still served,
    # after it the rebuild lands.
    _write(ds, _GONE, {"Ahri": _champ("Ahri", "Ahri", aramDamageDealt=1.3)})
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)
    clock.advance(m._GATE.retry_after_s + 1.0)
    assert m.get_balance_mults("Ahri") == (1.3, 1.0)


def test_bom_pointer_naming_the_same_patch_is_not_a_flip(tmp_path,
                                                         monkeypatch):
    """A PowerShell 5.1 UTF-8 write leaves a BOM: same patch, no rebuild."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    (ds / "current.txt").write_bytes(b"\xef\xbb\xbf" + _A.encode() + b"\r\n")
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)
    assert calls == []


def test_a_later_failure_streak_warns_again(tmp_path, caplog, clock):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    _flip(ds, _GONE)
    m.get_balance_mults("Ahri")
    _write(ds, _GONE, {"Ahri": _champ("Ahri", "Ahri", aramDamageDealt=1.3)})
    clock.advance(m._GATE.retry_after_s + 1.0)
    assert m.get_balance_mults("Ahri") == (1.3, 1.0)  # the streak ends
    caplog.clear()
    _flip(ds, "91.4.1")  # absent too
    with caplog.at_level(logging.WARNING, logger=m.log.name):
        assert m.get_balance_mults("Ahri") == (1.3, 1.0)
    assert len([r for r in caplog.records
                if r.levelno >= logging.WARNING]) == 1


def test_failed_import_warns_once_and_backs_off(tmp_path, monkeypatch,
                                                caplog, clock):
    ds = tmp_path / "data" / "daemon_slayer"
    ds.mkdir(parents=True)
    _flip(ds, _A)  # A is absent
    with caplog.at_level(logging.WARNING):
        m = _load(tmp_path)
        calls = _count_reads(monkeypatch, m)
        for _ in range(3):
            assert m.balance_grid_map() == {}
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert calls == []  # inside the backoff opened at import


def test_rowless_new_patch_is_a_failed_rebuild(tmp_path, clock):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    (ds / _GONE).mkdir()
    (ds / _GONE / "champions.json").write_text('{"data": {}}',
                                               encoding="utf-8")
    _flip(ds, _GONE)
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)
    assert m.balance_grid_map() != {}


def test_failed_import_read_is_retried_not_kept(tmp_path, clock):
    ds = _tree(tmp_path, with_a=False)  # pointer names A; A is absent
    m = _load(tmp_path)
    assert m.balance_grid_map() == {}
    _write(ds, _A, _patch_a())
    clock.advance(m._GATE.retry_after_s + 1.0)
    assert m.get_balance_mults("Ahri") == (1.05, 1.0)
    assert m.balance_grid_map()["MissFortune"] == {"aramDamageTaken": 0.95}


def test_outside_assigned_maps_are_served_as_set(tmp_path, monkeypatch):
    """The test seam: maps assigned from outside the loader are served even
    when the pointer names another patch, and the pointer is not read."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    monkeypatch.setattr(m, "_BALANCE_MAP", {"Ahri": (2.0, 1.0)})
    monkeypatch.setattr(m, "_BALANCE_GRID_MAP",
                        {"Ahri": {"aramDamageDealt": 2.0}})
    monkeypatch.setattr(m, "_ALIASES", {"Ahri": "Ahri"})
    _flip(ds, _B)
    assert m.get_balance_mults("Ahri") == (2.0, 1.0)
    assert m.balance_grid_map() == {"Ahri": {"aramDamageDealt": 2.0}}
    assert calls == []


def test_grid_map_is_still_a_copy(tmp_path):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    _flip(ds, _B)
    got = m.balance_grid_map()
    got["Ahri"]["aramDamageDealt"] = 99.0
    got.pop("Zorbqq")
    assert m.balance_grid_map()["Ahri"]["aramDamageDealt"] == 0.9
    assert "Zorbqq" in m.balance_grid_map()


# --------------------------------------------------------------------------
# the route
# --------------------------------------------------------------------------

class _H:
    def __init__(self) -> None:
        self.path = "/api/aram-balance"
        self.calls: list = []

    def _send(self, status, body, ctype):
        self.calls.append((status, body, ctype))


def _serve() -> tuple[int, dict]:
    h = _H()
    route._serve_aram_balance(h)
    assert len(h.calls) == 1
    status, body, _ctype = h.calls[0]
    return status, json.loads(body)


@pytest.fixture
def wired(tmp_path, monkeypatch):
    """The route reading a fresh core copy and the same temp DS dir."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    monkeypatch.setattr(abc, "balance_grid_map", m.balance_grid_map)
    monkeypatch.setattr(route, "_DS_DIR", ds)
    return ds, m


def test_route_follows_the_flip(wired):
    ds, _m = wired
    status, body = _serve()
    assert (status, body["patch"]) == (200, _A)
    assert body["champions"]["Ahri"] == {"aramDamageDealt": 1.05}
    _flip(ds, _B)
    status, body = _serve()
    assert (status, body["patch"]) == (200, _B)
    assert body["champions"]["Ahri"] == {"aramDamageDealt": 0.9,
                                         "aramHealing": 1.2}
    assert "Zorbqq" in body["champions"]
    assert "MissFortune" not in body["champions"]


def test_route_recovers_from_an_empty_grid(tmp_path, monkeypatch, caplog,
                                           clock):
    ds = _tree(tmp_path, with_a=False)
    m = _load(tmp_path)
    monkeypatch.setattr(abc, "balance_grid_map", m.balance_grid_map)
    monkeypatch.setattr(route, "_DS_DIR", ds)
    assert _serve()[0] == 503
    _write(ds, _A, _patch_a())
    clock.advance(m._GATE.retry_after_s + 1.0)
    status, body = _serve()
    assert (status, body["patch"]) == (200, _A)
    # A later, separate empty streak warns again (once).
    monkeypatch.setattr(abc, "balance_grid_map", dict)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=route.log.name):
        assert _serve()[0] == 503
        assert _serve()[0] == 503
    empties = [r for r in caplog.records if "grid is empty" in r.getMessage()]
    assert len(empties) == 1
