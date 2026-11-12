"""S144-Q-236 (ARAM tenacity site): the ARAM tenacity lines follow a DS
patch flip.

``core/aram_tenacity_context.py`` read ``data/daemon_slayer/current.txt`` and
that patch's ``champions.json`` ONCE, at import, and kept its three maps
(tenacity multipliers, the name alias map, the display-name map) for the
process lifetime; a failed import read stayed empty until a restart.
``tools/daemon_slayer_extract.py`` rewrites ``current.txt`` from another
process, so after an extract the ARAM coach's own and enemy tenacity lines
kept the old patch's multipliers until RC restarted, and a champion new in
the patch rendered no line.

Now the maps record the patch they were built from and rebuild when the
pointer names another one; an unreadable, blank or refused pointer, or a
failed rebuild for the new patch, keeps serving the maps already loaded
(backoff through a ``FailedLoadGate``, one warning per failure streak); a
failed import read is retried instead of kept; maps assigned from outside
(the test seam) are served as set.

The module is exercised as a fresh copy loaded from a temp tree
(``<tmp>/core/aram_tenacity_context.py`` beside ``<tmp>/data/daemon_slayer``)
so its import-time build reads fixture data, exactly as at RC start.
"""
from __future__ import annotations

import importlib.util
import itertools
import json
import logging
import shutil
import threading
import time
from pathlib import Path

import pytest

import core.aram_tenacity_context as atc

_A = "92.1.1"
_B = "92.2.1"
_GONE = "92.3.1"
_SRC = Path(atc.__file__)
_SEQ = itertools.count()


class _Clock:
    def __init__(self) -> None:
        self.now = 5_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "monotonic", c)
    return c


def _champ(cid: str, name: str, tenacity=None) -> dict:
    aram = {} if tenacity is None else {"aramTenacity": tenacity}
    return {"id": cid, "name": name, "lolmath": {"aram_modifiers": aram}}


def _patch_a() -> dict:
    return {
        "Zed": _champ("Zed", "Zed", 1.2),
        "Khazix": _champ("Khazix", "Kha'Zix", 1.1),
        "Ahri": _champ("Ahri", "Ahri"),
    }


def _patch_b() -> dict:
    return {
        "Zed": _champ("Zed", "Zed", 1.1),
        # Neutral in B: must drop out, not be kept from A.
        "Khazix": _champ("Khazix", "Kha'Zix"),
        "Ahri": _champ("Ahri", "Ahri"),
        # New in B, with a display name unlike its id.
        "Zorbqq": _champ("Zorbqq", "Zorb'Q Q", 1.2),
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
    """A fresh copy of core/aram_tenacity_context.py whose import-time build
    reads <tmp_path>/data/daemon_slayer."""
    core_dir = tmp_path / "core"
    core_dir.mkdir(exist_ok=True)
    dst = core_dir / "aram_tenacity_context.py"
    shutil.copyfile(_SRC, dst)
    name = f"_aram_tenacity_q236_copy_{next(_SEQ)}"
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


_ENEMY_A = ("Enemy ARAM tenacity (your CC on them lasts longer): "
            "Zed 1.20x, Kha'Zix 1.10x")


# --------------------------------------------------------------------------
# the flip itself
# --------------------------------------------------------------------------

def test_import_build_serves_the_named_patch(tmp_path):
    _tree(tmp_path)
    m = _load(tmp_path)
    assert m.get_tenacity_mult("Zed") == 1.2
    assert m.get_tenacity_mult("Kha'Zix") == 1.1
    assert m.enemy_aram_tenacity_line(["Zed", "Kha'Zix", "Ahri"],
                                      "ARAM") == _ENEMY_A


def test_flip_rebuilds_every_accessor(tmp_path):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    assert m.get_tenacity_mult("Zed") == 1.2
    _flip(ds, _B)
    assert m.get_tenacity_mult("Zed") == 1.1
    assert m.get_tenacity_mult("Kha'Zix") == 1.0
    assert m.aram_tenacity_line("Zed", "ARAM") == (
        "ARAM tenacity: 1.10x effective CC duration on you "
        "(1.0s root -> 1.10s)")
    assert m.aram_tenacity_line("Kha'Zix", "ARAM") == ""
    assert m.enemy_aram_tenacity_line(["Zed", "Kha'Zix"], "ARAM") == (
        "Enemy ARAM tenacity (your CC on them lasts longer): Zed 1.10x")


def test_flip_rebuilds_the_alias_and_display_maps(tmp_path):
    """A champion new in the patch resolves by id and by display name, and
    the enemy line labels it with its new display name."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    assert m.get_tenacity_mult("Zorb'Q Q") == 1.0
    _flip(ds, _B)
    assert m.get_tenacity_mult("Zorbqq") == 1.2
    assert m.get_tenacity_mult("Zorb'Q Q") == 1.2
    assert m.get_tenacity_mult("zorbqq") == 1.2
    assert m.aram_tenacity_line("Zorb'Q Q", "KIWI").startswith(
        "ARAM tenacity: 1.20x")
    assert m.enemy_aram_tenacity_line(["Zorbqq", "Zed"], "ARAM") == (
        "Enemy ARAM tenacity (your CC on them lasts longer): "
        "Zorb'Q Q 1.20x, Zed 1.10x")


def test_flip_back_rebuilds_again(tmp_path):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    _flip(ds, _B)
    assert m.get_tenacity_mult("Zed") == 1.1
    _flip(ds, _A)
    assert m.get_tenacity_mult("Zed") == 1.2
    assert m.get_tenacity_mult("Zorbqq") == 1.0


def test_same_patch_reads_champions_json_once(tmp_path, monkeypatch):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    for _ in range(5):
        m.get_tenacity_mult("Zed")
        m.enemy_aram_tenacity_line(["Zed"], "ARAM")
        m.aram_tenacity_line("Zed", "ARAM")
    assert calls == []
    _flip(ds, _B)
    for _ in range(5):
        m.get_tenacity_mult("Zed")
    assert len(calls) == 1


def test_non_aram_mode_reads_no_pointer(tmp_path, monkeypatch):
    """The mode gate still runs first: an SR tick costs no disk read."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    reads: list = []
    real = m._read_patch_token

    def counting():
        reads.append(1)
        return real()

    monkeypatch.setattr(m, "_read_patch_token", counting)
    _flip(ds, _B)
    assert m.aram_tenacity_line("Zed", "CLASSIC") == ""
    assert m.enemy_aram_tenacity_line(["Zed"], "CLASSIC") == ""
    assert reads == []


# --------------------------------------------------------------------------
# fail-soft directions
# --------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [b"", b"   \r\n", b"../outside", b"a/b",
                                 b"c:x", b"\xff\xfe\x00"])
def test_unusable_pointer_keeps_the_loaded_maps(tmp_path, monkeypatch, raw):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    (ds / "current.txt").write_bytes(raw)
    assert m.get_tenacity_mult("Zed") == 1.2
    assert m.enemy_aram_tenacity_line(["Kha'Zix"], "ARAM") == (
        "Enemy ARAM tenacity (your CC on them lasts longer): Kha'Zix 1.10x")
    assert calls == []


def test_missing_pointer_keeps_the_loaded_maps(tmp_path):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    (ds / "current.txt").unlink()
    assert m.get_tenacity_mult("Zed") == 1.2


def test_failed_rebuild_keeps_old_maps_backs_off_and_warns_once(
        tmp_path, caplog, clock):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    _flip(ds, _GONE)  # the extract has not written the new patch yet
    with caplog.at_level(logging.WARNING, logger=m.log.name):
        assert m.get_tenacity_mult("Zed") == 1.2
        assert m.enemy_aram_tenacity_line(["Zed"], "ARAM").endswith(
            "Zed 1.20x")
        assert m.get_tenacity_mult("Zed") == 1.2
        # Past the backoff the rebuild is retried and fails again: the
        # same streak, no second warning.
        clock.advance(m._GATE.retry_after_s + 1.0)
        assert m.get_tenacity_mult("Zed") == 1.2
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    msg = warnings[0].getMessage()
    assert _GONE not in msg and str(tmp_path) not in msg
    assert "restart" not in msg
    # The new patch lands: inside the backoff the old maps are still served,
    # after it the rebuild lands.
    _write(ds, _GONE, {"Zed": _champ("Zed", "Zed", 1.3)})
    assert m.get_tenacity_mult("Zed") == 1.2
    clock.advance(m._GATE.retry_after_s + 1.0)
    assert m.get_tenacity_mult("Zed") == 1.3


def test_failed_rebuild_backoff_skips_the_disk(tmp_path, monkeypatch, clock):
    """Inside the backoff window a failed rebuild is not re-read per call."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    _flip(ds, _GONE)
    for _ in range(5):
        m.get_tenacity_mult("Zed")
    assert len(calls) == 1
    clock.advance(m._GATE.retry_after_s + 1.0)
    m.get_tenacity_mult("Zed")
    assert len(calls) == 2


def test_bom_pointer_naming_the_same_patch_is_not_a_flip(tmp_path,
                                                         monkeypatch):
    """A PowerShell 5.1 UTF-8 write leaves a BOM: same patch, no rebuild."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    (ds / "current.txt").write_bytes(b"\xef\xbb\xbf" + _A.encode() + b"\r\n")
    assert m.get_tenacity_mult("Zed") == 1.2
    assert calls == []


def test_a_later_failure_streak_warns_again(tmp_path, caplog, clock):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    _flip(ds, _GONE)
    m.get_tenacity_mult("Zed")
    _write(ds, _GONE, {"Zed": _champ("Zed", "Zed", 1.3)})
    clock.advance(m._GATE.retry_after_s + 1.0)
    assert m.get_tenacity_mult("Zed") == 1.3  # the streak ends
    caplog.clear()
    _flip(ds, "92.4.1")  # absent too
    with caplog.at_level(logging.WARNING, logger=m.log.name):
        assert m.get_tenacity_mult("Zed") == 1.3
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
            assert m.get_tenacity_mult("Zed") == 1.0
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert "restart" not in warnings[0].getMessage()
    assert calls == []  # inside the backoff opened at import


def test_rowless_new_patch_is_a_failed_rebuild(tmp_path, clock):
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    (ds / _GONE).mkdir()
    (ds / _GONE / "champions.json").write_text('{"data": {}}',
                                               encoding="utf-8")
    _flip(ds, _GONE)
    assert m.get_tenacity_mult("Zed") == 1.2


def test_neutral_only_new_patch_is_a_good_rebuild(tmp_path, clock):
    """A patch whose rows carry no modifier is a real, successful build:
    the tenacity map empties, while the name maps are kept for it."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    _write(ds, _GONE, {"Zed": _champ("Zed", "Zed")})
    _flip(ds, _GONE)
    assert m.get_tenacity_mult("Zed") == 1.0
    assert m.enemy_aram_tenacity_line(["Zed"], "ARAM") == ""
    # Flipping back still rebuilds from A.
    _flip(ds, _A)
    assert m.get_tenacity_mult("Zed") == 1.2


def test_failed_import_read_is_retried_not_kept(tmp_path, clock):
    ds = _tree(tmp_path, with_a=False)  # pointer names A; A is absent
    m = _load(tmp_path)
    assert m.get_tenacity_mult("Zed") == 1.0
    _write(ds, _A, _patch_a())
    clock.advance(m._GATE.retry_after_s + 1.0)
    assert m.get_tenacity_mult("Zed") == 1.2
    assert m.get_tenacity_mult("Kha'Zix") == 1.1


def test_outside_assigned_maps_are_served_as_set(tmp_path, monkeypatch):
    """The test seam: a map assigned from outside the loader is served even
    when the pointer names another patch, and the pointer is not read."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    monkeypatch.setattr(m, "_TENACITY_MAP", {"Zed": 2.0, "Lux": 1.5})
    _flip(ds, _B)
    assert m.get_tenacity_mult("Zed") == 2.0
    # The raw-spelling fallback: a swapped-in key the aliases do not know.
    assert m.get_tenacity_mult("Lux") == 1.5
    assert m.enemy_aram_tenacity_line(["Lux"], "ARAM").endswith("Lux 1.50x")
    assert calls == []


def test_concurrent_callers_rebuild_once(tmp_path, monkeypatch):
    """Two coach threads hitting a flip together build the maps once."""
    ds = _tree(tmp_path)
    m = _load(tmp_path)
    calls = _count_reads(monkeypatch, m)
    _flip(ds, _B)
    barrier = threading.Barrier(8)
    seen: list = []

    def worker() -> None:
        barrier.wait()
        seen.append(m.get_tenacity_mult("Zed"))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert seen == [1.1] * 8
    assert len(calls) == 1
