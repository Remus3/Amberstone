"""S144-Q-236 (comp_coverage site): the comp-coverage ability facts follow a
DS patch flip.

``core/comp_coverage.py`` read ``data/daemon_slayer/<patch>/
champion_abilities.json`` once (the patch ``current.txt`` named on the first
successful load) and kept it, and every per-champion cover / vuln profile
derived from it, for the process lifetime. ``tools/daemon_slayer_extract.py``
rewrites ``current.txt`` from another process, so after an extract the comp
coverage the champ-select state build carries kept the old patch's true /
heal / anti_heal / aoe facts until RC restarted.

Now the ability rows record the patch they were built from and are rebuilt
when the pointer names another one (``core.ds_snapshot_cache.still_current``);
a profile is served only while the ability rows it was derived from are the
ones in use. An unreadable or blank pointer, or a failed rebuild for the new
patch (backoff through the module's ``FailedLoadGate``, one warning per
failure streak), keeps serving the rows already loaded; rows assigned from
outside the loader (the test seam) are served as set.

The champion index itself (``core/aram_comp_verdict.py`` ``_champ_index``) is
a separate S144-Q-236 site and is not exercised here: these tests resolve
real champions through it and vary only the ability file.
"""
from __future__ import annotations

import json
import logging

import pytest

from core import comp_coverage as cc
from core.failed_load_gate import DEFAULT_RETRY_AFTER_S

_A = "93.1.1"
_B = "93.2.1"
_GONE = "93.3.1"


def _doc(true_dmg: bool) -> dict:
    form = {"damage_type": "TRUE" if true_dmg else "MAGIC"}
    return {"data": {"Malphite": {"Q": [form]}}}


class _Pointer:
    """A mutable stand-in for current.txt (cc._resolve_patch)."""

    def __init__(self, patch):
        self.patch = patch
        self.reads = 0

    def __call__(self):
        self.reads += 1
        if isinstance(self.patch, BaseException):
            raise self.patch
        return self.patch


@pytest.fixture
def ds(tmp_path, monkeypatch):
    for patch, true_dmg in ((_A, False), (_B, True)):
        (tmp_path / patch).mkdir()
        (tmp_path / patch / "champion_abilities.json").write_text(
            json.dumps(_doc(true_dmg)), encoding="utf-8")
    pointer = _Pointer(_A)
    monkeypatch.setattr(cc, "_DS_DATA_DIR", tmp_path)
    monkeypatch.setattr(cc, "_resolve_patch", pointer)
    cc._reset_cache()
    cc._AB_GATE.retry_after_s = 0.0
    yield pointer
    cc._reset_cache()
    cc._AB_GATE.retry_after_s = DEFAULT_RETRY_AFTER_S


def _count_reads(monkeypatch) -> list:
    calls: list = []
    real = cc._read_abilities

    def counting(patch):
        calls.append(patch)
        return real(patch)

    monkeypatch.setattr(cc, "_read_abilities", counting)
    return calls


def _has_true(name: str = "Malphite") -> bool:
    return "true" in cc.champion_profile(name)["cover"]


# --------------------------------------------------------------------------
# the flip itself
# --------------------------------------------------------------------------

def test_profile_follows_a_flip_without_a_reset(ds):
    assert not _has_true()
    ds.patch = _B
    assert _has_true()


def test_ability_rows_follow_a_flip(ds):
    first = cc._abilities()
    assert first["Malphite"]["Q"][0]["damage_type"] == "MAGIC"
    ds.patch = _B
    second = cc._abilities()
    assert second["Malphite"]["Q"][0]["damage_type"] == "TRUE"


def test_flip_back_rebuilds_again(ds):
    assert not _has_true()
    ds.patch = _B
    assert _has_true()
    ds.patch = _A
    assert not _has_true()


def test_team_coverage_follows_a_flip(ds):
    before = cc.compute_team_coverage(["Malphite"])
    ds.patch = _B
    after = cc.compute_team_coverage(["Malphite"])
    assert before != after


def test_record_names_the_patch_built_from(ds):
    data = cc._abilities()
    assert cc._ab_built == (_A, data)
    ds.patch = _B
    data_b = cc._abilities()
    assert cc._ab_built == (_B, data_b)


# --------------------------------------------------------------------------
# no needless work
# --------------------------------------------------------------------------

def test_same_patch_reads_the_file_once(ds, monkeypatch):
    calls = _count_reads(monkeypatch)
    for _ in range(5):
        cc.champion_profile("Malphite")
    assert calls == [_A]


def test_profile_is_reused_on_the_same_patch(ds, monkeypatch):
    cc.champion_profile("Malphite")
    derives: list = []
    real = cc._derive

    def counting(champ):
        derives.append(champ.get("id"))
        return real(champ)

    monkeypatch.setattr(cc, "_derive", counting)
    cc.champion_profile("Malphite")
    cc.champion_profile("Malphite")
    assert derives == []
    ds.patch = _B
    cc.champion_profile("Malphite")
    assert derives == ["Malphite"]


def test_flip_drops_old_profiles(ds):
    cc.champion_profile("Malphite")
    cc.champion_profile("Lux")
    assert len(cc._PROFILE_CACHE) == 2
    ds.patch = _B
    cc._abilities()
    assert cc._PROFILE_CACHE == {}


# --------------------------------------------------------------------------
# a broken pointer or a failed rebuild keeps the loaded rows
# --------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [None, "", OSError("gone"), ValueError("bom")])
def test_unreadable_pointer_keeps_loaded_rows(ds, monkeypatch, bad):
    assert not _has_true()
    calls = _count_reads(monkeypatch)
    ds.patch = bad
    assert cc._abilities() is not None
    assert not _has_true()
    assert calls == []


def test_failed_rebuild_serves_loaded_rows_and_warns_once(ds, caplog):
    loaded = cc._abilities()
    ds.patch = _GONE
    with caplog.at_level(logging.WARNING, logger="rc.core.comp_coverage"):
        assert cc._abilities() is loaded
        assert cc._abilities() is loaded
        assert not _has_true()
    warnings = [r for r in caplog.records
                if "champion_abilities.json" in r.getMessage()]
    assert len(warnings) == 1
    assert _GONE in warnings[0].getMessage()


def test_failed_rebuild_is_retried_once_the_file_lands(ds, tmp_path):
    cc._abilities()
    ds.patch = _GONE
    assert not _has_true()
    (tmp_path / _GONE).mkdir()
    (tmp_path / _GONE / "champion_abilities.json").write_text(
        json.dumps(_doc(True)), encoding="utf-8")
    assert _has_true()
    assert cc._ab_built[0] == _GONE


def test_gate_backoff_serves_loaded_rows_without_a_read(ds, monkeypatch):
    loaded = cc._abilities()
    cc._AB_GATE.retry_after_s = DEFAULT_RETRY_AFTER_S
    ds.patch = _GONE
    assert cc._abilities() is loaded
    calls = _count_reads(monkeypatch)
    for _ in range(3):
        assert cc._abilities() is loaded
    assert calls == []


def test_profile_from_kept_rows_is_still_cached(ds, monkeypatch):
    cc.champion_profile("Malphite")
    ds.patch = _GONE
    cc.champion_profile("Malphite")
    derives: list = []
    real = cc._derive

    def counting(champ):
        derives.append(champ.get("id"))
        return real(champ)

    cc._AB_GATE.retry_after_s = DEFAULT_RETRY_AFTER_S
    monkeypatch.setattr(cc, "_derive", counting)
    cc.champion_profile("Malphite")
    assert derives == []


def test_first_load_failure_is_not_cached(ds, tmp_path):
    ds.patch = _GONE
    assert cc._abilities() is None
    profile = cc.champion_profile("Malphite")
    assert profile is not None
    assert cc._PROFILE_CACHE == {}
    ds.patch = _B
    assert _has_true()


# --------------------------------------------------------------------------
# the test seam and the reset
# --------------------------------------------------------------------------

def test_rows_assigned_from_outside_are_served_as_set(ds, monkeypatch):
    injected = {"Malphite": {"Q": [{"damage_type": "TRUE"}]}}
    monkeypatch.setattr(cc, "_ab_data", injected)
    calls = _count_reads(monkeypatch)
    assert cc._abilities() is injected
    ds.patch = _B
    assert cc._abilities() is injected
    assert calls == []


def test_profile_follows_rows_assigned_from_outside(ds, monkeypatch):
    # No rebuild runs (so no cache clear): only the per-entry tag can tell
    # the cached profile was derived from other rows.
    assert not _has_true()
    injected = {"Malphite": {"Q": [{"damage_type": "TRUE"}]}}
    monkeypatch.setattr(cc, "_ab_data", injected)
    assert _has_true()


def test_reset_drops_the_build_record(ds):
    cc._abilities()
    assert cc._ab_built is not None
    cc._reset_cache()
    assert cc._ab_built is None
    assert cc._ab_data is None


def test_profile_tagged_with_rows_it_was_derived_from(ds):
    cc.champion_profile("Malphite")
    # S144-Q-482 added the champion record as the entry's second tag.
    tag, _champ_tag, _profile = cc._PROFILE_CACHE["Malphite"]
    assert tag is cc._abilities()


def test_module_docstring_states_patch_flips():
    doc = cc.__doc__ or ""
    assert "PATCH FLIPS (S144-Q-236)" in doc
    assert "a patch\n    rollover takes a process restart" not in doc


def test_cached_profile_still_reads_the_pointer(ds):
    # A served profile asks current.txt (through the module global the loader
    # builds from) whether its rows are still current.
    cc.champion_profile("Malphite")
    before = ds.reads
    cc.champion_profile("Malphite")
    assert ds.reads > before
