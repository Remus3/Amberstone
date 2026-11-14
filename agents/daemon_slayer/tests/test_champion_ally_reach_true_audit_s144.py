"""True-audit of ``agents/daemon_slayer/_champion_ally_reach.py`` (s144 lane 8).

The ally-reach gate behind ``ehp.py`` ``score_by="team_blended"`` loads
``champion_abilities.json`` once and caches the folded champion set. Three
findings, each pinned here against a synthetic data root (never the live
``data/daemon_slayer`` tree):

* S144-T-1592 - the ``lru_cache`` memoized the fail-soft EMPTY set, so ONE
  transient failure (an empty ``current.txt`` mid-rewrite, an abilities file
  not yet vendored, a Windows sharing violation) left the gate reading False
  for the life of the DS process, and silently: nothing was logged. Only a
  successful load is cached now, and a failure is logged once per patch with
  the exception CLASS only (never its text, which names the on-disk path).
* S144-T-1593 - the cache was keyed by the ARGUMENT, not the resolved patch,
  with ``maxsize=1``: ``patch=None`` never saw a ``current.txt`` pointer
  change, and alternating ``None`` with the explicit patch re-parsed the
  3 MB abilities file on every call.
* S144-T-1594 - ``patch`` (and the ``current.txt`` pointer) was joined into a
  filesystem path unvalidated, so an absolute path or a ``..`` component read
  a file outside ``data/daemon_slayer``. A patch must now be ONE plain path
  component.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from agents.daemon_slayer import _champion_ally_reach as car
from agents.daemon_slayer._champion_ally_reach import champion_ally_reach

_LOGGER = "agents.daemon_slayer._champion_ally_reach"

_REACHES = {"data": {
    "Janna": {"E": [{"affects": "Allies"}]},
    "Darius": {"Q": [{"affects": "Enemies"}]},
}}
_NO_REACH = {"data": {
    "Janna": {"E": [{"affects": "Enemies"}]},
    "Darius": {"Q": [{"affects": "Enemies"}]},
}}


def _write_patch(root: Path, patch: str, doc: dict) -> None:
    d = root / patch
    d.mkdir(parents=True, exist_ok=True)
    (d / "champion_abilities.json").write_bytes(json.dumps(doc).encode("ascii"))


def _point(root: Path, patch: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "current.txt").write_bytes(patch.encode("ascii"))


@pytest.fixture
def ds_root(tmp_path, monkeypatch):
    root = tmp_path / "daemon_slayer"
    root.mkdir()
    monkeypatch.setattr(car, "_DEFAULT_DATA_ROOT", root)
    car._ally_reach_index.cache_clear()
    yield root
    car._ally_reach_index.cache_clear()


@pytest.fixture
def parse_count(monkeypatch):
    calls = {"n": 0}
    real = json.loads

    def counting(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(car.json, "loads", counting)
    return calls


# --- S144-T-1592: a failed load is never cached, and is logged once --------


def test_missing_abilities_file_recovers_without_a_restart(ds_root):
    _point(ds_root, "9.9.9")
    assert champion_ally_reach("Janna") is False
    _write_patch(ds_root, "9.9.9", _REACHES)
    assert champion_ally_reach("Janna") is True


def test_empty_pointer_recovers_without_a_restart(ds_root):
    _write_patch(ds_root, "9.9.9", _REACHES)
    _point(ds_root, "")
    assert champion_ally_reach("Janna") is False
    _point(ds_root, "9.9.9")
    assert champion_ally_reach("Janna") is True


def test_corrupt_file_recovers_once_repaired(ds_root):
    _point(ds_root, "9.9.9")
    d = ds_root / "9.9.9"
    d.mkdir()
    (d / "champion_abilities.json").write_bytes(b"{not json")
    assert champion_ally_reach("Janna") is False
    _write_patch(ds_root, "9.9.9", _REACHES)
    assert champion_ally_reach("Janna") is True


def test_non_object_body_is_a_logged_failure_not_cached(ds_root, caplog):
    _point(ds_root, "9.9.9")
    _write_patch(ds_root, "9.9.9", {"data": ["Janna"]})
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert champion_ally_reach("Janna") is False
    assert len([r for r in caplog.records if r.name == _LOGGER]) == 1
    _write_patch(ds_root, "9.9.9", _REACHES)
    assert champion_ally_reach("Janna") is True


def test_failure_is_logged_once_per_patch_class_name_only(ds_root, caplog):
    _point(ds_root, "9.9.9")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        for _ in range(3):
            assert champion_ally_reach("Janna") is False
    records = [r for r in caplog.records if r.name == _LOGGER]
    assert len(records) == 1
    message = records[0].getMessage()
    assert "9.9.9" in message
    assert "FileNotFoundError" in message
    # Never the exception text: an OSError's names the on-disk path.
    assert str(ds_root) not in message
    assert "champion_abilities.json" not in message


def test_too_deep_json_is_a_logged_failure(ds_root, caplog):
    _point(ds_root, "9.9.9")
    d = ds_root / "9.9.9"
    d.mkdir()
    (d / "champion_abilities.json").write_bytes(b"[" * 200000 + b"]" * 200000)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert champion_ally_reach("Janna") is False
    messages = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert len(messages) == 1 and "RecursionError" in messages[0]


def test_a_programming_error_is_not_swallowed(ds_root, monkeypatch):
    """The except is narrowed to load failures; a bug must surface."""
    _write_patch(ds_root, "9.9.9", _REACHES)
    _point(ds_root, "9.9.9")

    def broken(*_args, **_kwargs):
        raise TypeError("a bug, not a load failure")

    monkeypatch.setattr(car.json, "loads", broken)
    with pytest.raises(TypeError):
        car._ally_reach_index("9.9.9")


def test_malformed_pointer_is_logged_without_its_content(ds_root, caplog):
    outside = _outside(ds_root)
    _point(ds_root, str(outside))
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert champion_ally_reach("Janna") is False
    messages = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert len(messages) == 1
    assert "current.txt" in messages[0]
    assert str(outside) not in messages[0]


def test_warning_set_is_bounded(ds_root):
    for i in range(car._WARNED_CAP + 50):
        car._ally_reach_index(f"no-such-{i}")
    assert len(car._warned_load_failures) == car._WARNED_CAP


def test_cache_clear_also_rearms_the_warning(ds_root, caplog):
    _point(ds_root, "9.9.9")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        champion_ally_reach("Janna")
        car._ally_reach_index.cache_clear()
        champion_ally_reach("Janna")
    assert len([r for r in caplog.records if r.name == _LOGGER]) == 2


# --- S144-T-1593: cache keyed by the RESOLVED patch -------------------------


def test_pointer_change_is_followed_under_patch_none(ds_root):
    _write_patch(ds_root, "9.9.9", _REACHES)
    _write_patch(ds_root, "9.9.10", _NO_REACH)
    _point(ds_root, "9.9.9")
    assert champion_ally_reach("Janna") is True
    _point(ds_root, "9.9.10")
    assert champion_ally_reach("Janna") is False


def test_none_and_explicit_patch_share_one_parse(ds_root, parse_count):
    _write_patch(ds_root, "9.9.9", _REACHES)
    _point(ds_root, "9.9.9")
    for _ in range(3):
        assert champion_ally_reach("Janna") is True
        assert champion_ally_reach("Janna", "9.9.9") is True
    assert parse_count["n"] == 1


def test_two_patches_each_stay_cached(ds_root, parse_count):
    _write_patch(ds_root, "9.9.9", _REACHES)
    _write_patch(ds_root, "9.9.10", _NO_REACH)
    for _ in range(3):
        assert champion_ally_reach("Janna", "9.9.9") is True
        assert champion_ally_reach("Janna", "9.9.10") is False
    assert parse_count["n"] == 2


def test_pointer_is_stripped(ds_root):
    _write_patch(ds_root, "9.9.9", _REACHES)
    _point(ds_root, "  9.9.9\r\n")
    assert champion_ally_reach("Janna") is True


# --- S144-T-1594: the patch names ONE path component ------------------------


def _outside(ds_root: Path) -> Path:
    outside = ds_root.parent / "outside"
    _write_patch(ds_root.parent, "outside", _REACHES)
    return outside


@pytest.mark.parametrize("make_patch", [
    lambda root: "../outside",
    lambda root: "..\\outside",
    lambda root: str(root.parent / "outside"),
    lambda root: "9.9.9/../../outside",
])
def test_patch_argument_cannot_escape_the_data_root(ds_root, make_patch):
    _outside(ds_root)
    assert champion_ally_reach("Janna", make_patch(ds_root)) is False


@pytest.mark.parametrize("bad", ["..", ".", "", " 9.9.9", "9.9.9\x00"])
def test_degenerate_patch_names_read_false(ds_root, bad):
    _write_patch(ds_root, "9.9.9", _REACHES)
    _point(ds_root, "9.9.9")
    assert champion_ally_reach("Janna", bad) is False


def test_pointer_cannot_escape_the_data_root(ds_root):
    _outside(ds_root)
    _point(ds_root, "../outside")
    assert champion_ally_reach("Janna") is False


def test_absolute_pointer_cannot_escape_the_data_root(ds_root):
    outside = _outside(ds_root)
    _point(ds_root, str(outside))
    assert champion_ally_reach("Janna") is False


# --- characterization: the shipped data still answers as before -------------


def test_shipped_data_answers_unchanged():
    car._ally_reach_index.cache_clear()
    try:
        assert champion_ally_reach("Janna") is True
        assert champion_ally_reach("K'Sante") is True
        assert champion_ally_reach("Leona") is True
        assert champion_ally_reach("Ornn") is False
        assert champion_ally_reach("Sejuani") is False
        assert champion_ally_reach("Darius") is False
        current = (car._DEFAULT_DATA_ROOT / "current.txt").read_text(
            encoding="utf-8"
        ).strip()
        assert car._ally_reach_index() == car._ally_reach_index(current)
        assert len(car._ally_reach_index()) > 40
    finally:
        car._ally_reach_index.cache_clear()


def test_index_return_is_a_frozenset(ds_root):
    _write_patch(ds_root, "9.9.9", _REACHES)
    assert car._ally_reach_index("9.9.9") == frozenset({"janna"})
    assert car._ally_reach_index("no-such-patch") == frozenset()
