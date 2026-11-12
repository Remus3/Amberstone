"""S144-Q-236 (site core/aram_item_interaction.py): the champion-name catalog
follows a DS patch flip.

``champion_names_by_id()`` maps a riot champion id to its display name from
the ``champions.json`` of the patch ``data/daemon_slayer/current.txt`` names.
The live ARAM coach reaches it on every cue through
``core/aram_item_interaction_context._display_names`` (enemy ids to names, so
the enemy comp shape can be computed). The catalog was filled on the first
successful load and kept for the process lifetime, while
``tools/daemon_slayer_extract.py`` rewrites ``current.txt`` from another
process. So after an extract a champion new in that patch resolved to no name
(dropped from the enemy comp, so the comp shape and the item cue were computed
from four enemies) until RC restarted.

The catalog now records the patch it was built from (the shared
``core.ds_snapshot_cache.still_current`` predicate) and rebuilds when
``current.txt`` names another patch, with no reset call.

Fail-soft directions pinned as well: an unreadable, blank or path-segment
pointer, or a failed build for the new patch, keeps serving the catalog
already loaded; a failed rebuild backs off through the RM-439
``FailedLoadGate`` and warns once; a catalog assigned from outside the loader
(the test seam) is served as set. The pointer is read BOM-tolerant and a
path-segment token is refused, like ``core/aram_comp_verdict._resolve_patch``.

Synthetic ids and names only.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

from core import aram_item_interaction as aii
from core import aram_item_interaction_context as ctx
from core.failed_load_gate import FailedLoadGate

_OLD = "90.1.1"
_NEW = "90.2.1"
_GONE = "90.3.1"
# A champion id only the new patch carries, and one renamed between patches.
_NEW_ID = 9901
_NEW_NAME = "Zorblaxqq"
_RENAMED_ID = 9902
_LOGGER = "rc.aram_item_interaction"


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
def _isolate(monkeypatch):
    monkeypatch.setattr(aii, "_CHAMP_NAMES", None)
    monkeypatch.setattr(aii, "_CHAMP_NAMES_GATE", FailedLoadGate())
    if hasattr(aii, "_CHAMP_NAMES_BUILT"):
        monkeypatch.setattr(aii, "_CHAMP_NAMES_BUILT", None)


def _write(ds: Path, patch: str, champs: dict[int, str]) -> None:
    (ds / patch).mkdir(parents=True, exist_ok=True)
    data = {f"C{cid}": {"key": str(cid), "name": name}
            for cid, name in champs.items()}
    (ds / patch / "champions.json").write_text(
        json.dumps({"data": data}), encoding="utf-8")


def _flip(ds: Path, patch: str) -> None:
    (ds / "current.txt").write_text(patch, encoding="utf-8")


def _tree(tmp_path: Path, monkeypatch) -> Path:
    ds = tmp_path / "daemon_slayer"
    _write(ds, _OLD, {1: "Annie", _RENAMED_ID: "Oldname"})
    _write(ds, _NEW, {1: "Annie", _RENAMED_ID: "Newname", _NEW_ID: _NEW_NAME})
    _flip(ds, _OLD)
    monkeypatch.setattr(aii, "_DS_DIR", ds)
    return ds


# --------------------------------------------------------------------------- #
# The defect: a patch flip is not seen until a restart.
# --------------------------------------------------------------------------- #
def test_new_champion_resolves_after_flip_without_reset(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    assert _NEW_ID not in aii.champion_names_by_id()
    _flip(ds, _NEW)
    assert aii.champion_names_by_id()[_NEW_ID] == _NEW_NAME


def test_renamed_champion_reads_the_new_name_after_flip(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    assert aii.champion_names_by_id()[_RENAMED_ID] == "Oldname"
    _flip(ds, _NEW)
    assert aii.champion_names_by_id()[_RENAMED_ID] == "Newname"


def test_live_consumer_resolves_the_new_champion_after_flip(
        tmp_path, monkeypatch):
    """The consumer's artifact, not only the loader: the ARAM cue path turns
    enemy ids into names through this catalog."""
    ds = _tree(tmp_path, monkeypatch)
    assert ctx._display_names([1, _NEW_ID]) == ["Annie"]
    _flip(ds, _NEW)
    assert ctx._display_names([1, _NEW_ID, str(_RENAMED_ID)]) == [
        "Annie", _NEW_NAME, "Newname"]


def test_rebuild_records_the_patch_with_the_object(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    first = aii.champion_names_by_id()
    built = aii._CHAMP_NAMES_BUILT
    assert built == (_OLD, first)
    assert aii._CHAMP_NAMES_BUILT[1] is first
    _flip(ds, _NEW)
    second = aii.champion_names_by_id()
    assert second is not first
    assert aii._CHAMP_NAMES is second
    assert aii._CHAMP_NAMES_BUILT[0] == _NEW
    assert aii._CHAMP_NAMES_BUILT[1] is second


def test_same_patch_serves_the_same_object_without_a_reread(
        tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    first = aii.champion_names_by_id()
    (ds / _OLD / "champions.json").unlink()
    assert aii.champion_names_by_id() is first


# --------------------------------------------------------------------------- #
# Fail-soft directions.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("pointer", [None, "", "   \n", "../" + _NEW,
                                     _NEW + "/..", _NEW + ":1"])
def test_unreadable_blank_or_segment_pointer_keeps_the_loaded_catalog(
        tmp_path, monkeypatch, caplog, pointer):
    ds = _tree(tmp_path, monkeypatch)
    first = aii.champion_names_by_id()
    if pointer is None:
        (ds / "current.txt").unlink()
    else:
        _flip(ds, pointer)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert aii.champion_names_by_id() is first
    assert caplog.records == []


def test_failed_rebuild_keeps_old_catalog_backs_off_and_warns_once(
        tmp_path, monkeypatch, caplog, clock):
    ds = _tree(tmp_path, monkeypatch)
    first = aii.champion_names_by_id()
    _flip(ds, _GONE)  # the pointer names a patch whose files are not there yet
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert aii.champion_names_by_id() is first
        assert aii.champion_names_by_id() is first
        # A second failed attempt after the backoff, same streak: no new line.
        clock.advance(aii._CHAMP_NAMES_GATE.retry_after_s + 1.0)
        assert aii.champion_names_by_id() is first
    assert len(caplog.records) == 1
    # The extract finishes the new patch: within the backoff the old catalog
    # is still served, after it the rebuild lands.
    _write(ds, _GONE, {_NEW_ID: _NEW_NAME})
    assert aii.champion_names_by_id() is first
    clock.advance(aii._CHAMP_NAMES_GATE.retry_after_s + 1.0)
    assert aii.champion_names_by_id() == {_NEW_ID: _NEW_NAME}


@pytest.mark.parametrize("body", ['{"data": {}}', "[]", "{not json",
                                  '{"data": {"X": {"key": true, "name": "B"}}}'])
def test_rowless_or_junk_new_patch_keeps_old_catalog(
        tmp_path, monkeypatch, clock, body):
    """A new patch file that does not parse, or parses to no usable entry (a
    half-written or shape-drifted extract), is a failed rebuild, never an
    empty success that blanks the loaded catalog."""
    ds = _tree(tmp_path, monkeypatch)
    first = aii.champion_names_by_id()
    (ds / _GONE).mkdir()
    (ds / _GONE / "champions.json").write_text(body, encoding="utf-8")
    _flip(ds, _GONE)
    assert aii.champion_names_by_id() is first
    assert aii._CHAMP_NAMES is first


def test_injected_catalog_is_served_as_set(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    aii.champion_names_by_id()
    injected = {5: "Injected"}
    monkeypatch.setattr(aii, "_CHAMP_NAMES", injected)
    _flip(ds, _NEW)
    assert aii.champion_names_by_id() is injected


def test_first_load_failure_is_still_retried_not_cached(
        tmp_path, monkeypatch, clock):
    """RM-439 kept: a first load that fails answers {} and is retried."""
    ds = tmp_path / "daemon_slayer"
    ds.mkdir()
    monkeypatch.setattr(aii, "_DS_DIR", ds)
    assert aii.champion_names_by_id() == {}
    _write(ds, _NEW, {_NEW_ID: _NEW_NAME})
    _flip(ds, _NEW)
    clock.advance(aii._CHAMP_NAMES_GATE.retry_after_s + 1.0)
    assert aii.champion_names_by_id() == {_NEW_ID: _NEW_NAME}


# --------------------------------------------------------------------------- #
# The pointer reader (now consulted on every call).
# --------------------------------------------------------------------------- #
def test_bom_pointer_resolves_the_patch(tmp_path, monkeypatch):
    """A PowerShell 5.1 ``-Encoding UTF8`` write leaves a BOM; a plain utf-8
    read kept it inside the token, so champions.json went "missing"."""
    ds = _tree(tmp_path, monkeypatch)
    (ds / "current.txt").write_bytes(b"\xef\xbb\xbf" + _NEW.encode("ascii"))
    assert aii._resolve_patch() == _NEW
    assert aii.champion_names_by_id()[_NEW_ID] == _NEW_NAME


@pytest.mark.parametrize("pointer", ["../evil", "..", "a/b", "a\\b", "x:y"])
def test_segment_pointer_never_reads_outside_the_ds_dir(
        tmp_path, monkeypatch, pointer):
    ds = _tree(tmp_path, monkeypatch)
    # A catalog planted OUTSIDE the DS dir that a "../evil" token would reach.
    _write(tmp_path, "evil", {_NEW_ID: "Outside"})
    _flip(ds, pointer)
    assert aii._resolve_patch() is None
    assert aii.champion_names_by_id() == {}
