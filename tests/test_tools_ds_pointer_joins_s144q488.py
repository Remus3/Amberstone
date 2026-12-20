"""S144-Q-488 (Q-483 slice E1): three tools join the DS patch pointer onto a path.

Each tool read ``data/daemon_slayer/current.txt`` as plain utf-8 and joined the
token onto the DS data root with no shape check:

  * tools/champion_loadout_cleanup_pollution_item213.py ``_read_current_patch``
    (its items.json / champions.json paths, resolved at import),
  * tools/gated_g5_focus_layout.py ``load_champions`` (champions.json),
  * tools/replay_pickban_validate.py ``_current_patch`` (pickban_targets.json).

A pointer saved with a UTF-8 BOM (PS 5.1 ``-Encoding UTF8``) kept U+FEFF in the
token, so each read looked under a U+FEFF-prefixed patch dir and found nothing. A
token that is not one patch name (``../evil``) read from OUTSIDE the DS root.
A non-UTF-8 pointer raised out of item213 (at import) and replay_pickban_validate.

Contract now: the pointer is read utf-8-sig and only a
``core.ds_patch_resolver.is_patch_name`` token is used. Anything else takes the
tool's existing no-pointer path: item213 falls back to the newest patch dir,
g5 returns {}, replay_pickban_validate returns "" (so load_targets is {}).
Hermetic: every DS root is under tmp_path.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import tools.champion_loadout_cleanup_pollution_item213 as item213
import tools.gated_g5_focus_layout as g5
import tools.replay_pickban_validate as pv

_PATCH = "99.1.1"
_NEWEST = "99.2.1"
_BOM = b"\xef\xbb\xbf"

# Tokens that are not one patch name; each must never reach a path join.
_BAD_TOKENS = ("../evil", "..\\evil", _PATCH + "/../../evil", "evil", _PATCH + "\n16.9.1")


def _ds_root(tmp_path: Path) -> Path:
    """Return a DS root (tmp/data/daemon_slayer) with two patch dirs and a planted ../evil dir."""
    root = tmp_path / "data" / "daemon_slayer"
    for name in (_PATCH, _NEWEST):
        (root / name).mkdir(parents=True)
    (tmp_path / "data" / "evil").mkdir(parents=True)
    (root / "evil").mkdir()
    return root


def _pointer(root: Path, raw: bytes) -> None:
    (root / "current.txt").write_bytes(raw)


# --------------------------------------------------------------------------- #
# tools/champion_loadout_cleanup_pollution_item213.py
# --------------------------------------------------------------------------- #
def test_item213_plain_pointer_is_the_patch(tmp_path: Path) -> None:
    root = _ds_root(tmp_path)
    _pointer(root, (_PATCH + "\n").encode("ascii"))
    assert item213._read_current_patch(root) == _PATCH


def test_item213_bom_pointer_is_the_patch(tmp_path: Path) -> None:
    root = _ds_root(tmp_path)
    _pointer(root, _BOM + (_PATCH + "\r\n").encode("ascii"))
    assert item213._read_current_patch(root) == _PATCH


@pytest.mark.parametrize("token", _BAD_TOKENS)
def test_item213_non_patch_token_falls_back_to_newest(tmp_path: Path, token: str) -> None:
    root = _ds_root(tmp_path)
    _pointer(root, token.encode("ascii"))
    assert item213._read_current_patch(root) == _NEWEST


def test_item213_non_utf8_pointer_falls_back_to_newest(tmp_path: Path) -> None:
    root = _ds_root(tmp_path)
    _pointer(root, b"\xff\xfe9\x009\x00")
    assert item213._read_current_patch(root) == _NEWEST


def test_item213_unreadable_pointer_falls_back_to_newest(tmp_path: Path) -> None:
    # A directory named current.txt: an OSError other than FileNotFoundError.
    root = _ds_root(tmp_path)
    (root / "current.txt").mkdir()
    assert item213._read_current_patch(root) == _NEWEST


# --------------------------------------------------------------------------- #
# tools/gated_g5_focus_layout.py
# --------------------------------------------------------------------------- #
_CHAMPS = {"data": {"Aatrox": {"key": "266", "name": "Aatrox"}}}
_PLANTED = {"data": {"Planted": {"key": "9999", "name": "Planted"}}}


def _g5_root(tmp_path: Path) -> Path:
    root = _ds_root(tmp_path)
    (root / _PATCH / "champions.json").write_text(json.dumps(_CHAMPS), encoding="utf-8")
    for planted in (tmp_path / "data" / "evil", root / "evil"):
        (planted / "champions.json").write_text(json.dumps(_PLANTED), encoding="utf-8")
    return root


def test_g5_plain_pointer_loads_champions(tmp_path: Path) -> None:
    root = _g5_root(tmp_path)
    _pointer(root, _PATCH.encode("ascii"))
    assert g5.load_champions(tmp_path) == _CHAMPS["data"]


def test_g5_bom_pointer_loads_champions(tmp_path: Path) -> None:
    root = _g5_root(tmp_path)
    _pointer(root, _BOM + _PATCH.encode("ascii"))
    assert g5.load_champions(tmp_path) == _CHAMPS["data"]


@pytest.mark.parametrize("token", _BAD_TOKENS)
def test_g5_non_patch_token_reads_nothing(tmp_path: Path, token: str) -> None:
    root = _g5_root(tmp_path)
    _pointer(root, token.encode("ascii"))
    assert g5.load_champions(tmp_path) == {}


def test_g5_non_utf8_pointer_reads_nothing(tmp_path: Path) -> None:
    root = _g5_root(tmp_path)
    _pointer(root, b"\xff\xfe9\x009\x00")
    assert g5.load_champions(tmp_path) == {}


# --------------------------------------------------------------------------- #
# tools/replay_pickban_validate.py
# --------------------------------------------------------------------------- #
_TARGETS = {"targets": {"Aatrox": {"counters": [{"champion": "Fiora"}], "good_against": []}}}
_PLANTED_TARGETS = {"targets": {"Planted": {"counters": [{"champion": "X"}], "good_against": []}}}


@pytest.fixture
def pv_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point replay_pickban_validate at a tmp DS root with real and planted targets."""
    root = _ds_root(tmp_path)
    (root / _PATCH / "pickban_targets.json").write_text(json.dumps(_TARGETS), encoding="utf-8")
    for planted in (tmp_path / "data" / "evil", root / "evil"):
        (planted / "pickban_targets.json").write_text(json.dumps(_PLANTED_TARGETS), encoding="utf-8")
    monkeypatch.setattr(pv, "_DS_DATA", root)
    return root


def test_pv_plain_pointer_is_the_patch(pv_root: Path) -> None:
    _pointer(pv_root, (_PATCH + "\n").encode("ascii"))
    assert pv._current_patch() == _PATCH
    assert set(pv.load_targets()) == {"Aatrox"}


def test_pv_bom_pointer_loads_targets(pv_root: Path) -> None:
    _pointer(pv_root, _BOM + _PATCH.encode("ascii"))
    assert pv._current_patch() == _PATCH
    assert set(pv.load_targets()) == {"Aatrox"}


@pytest.mark.parametrize("token", _BAD_TOKENS)
def test_pv_non_patch_token_reads_nothing(pv_root: Path, token: str) -> None:
    _pointer(pv_root, token.encode("ascii"))
    assert pv._current_patch() == ""
    assert pv.load_targets() == {}


def test_pv_non_utf8_pointer_reads_nothing(pv_root: Path) -> None:
    _pointer(pv_root, b"\xff\xfe9\x009\x00")
    assert pv._current_patch() == ""
    assert pv.load_targets() == {}
