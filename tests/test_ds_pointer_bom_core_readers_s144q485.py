"""S144-Q-485 (S144-Q-483 slice B2): three core readers of the DS patch
pointer data/daemon_slayer/current.txt read it BOM-tolerant.

A pointer saved by PowerShell 5.1 ``Set-Content -Encoding UTF8`` starts with
a UTF-8 BOM. Read as plain utf-8 the BOM stays inside the token, so:

- core/laning_verdicts.py ``_resolve_patch`` refused the token (None: no
  build_orders read, no next-item choice);
- core/self_cast_log.py ``_current_patch`` refused it (None: no DS cost
  table, every cast unpriced);
- core/augment_external_source.py ``_current_patch`` returned it with the
  BOM, so the priors / meta caches were looked up in, and WRITTEN into, a
  new U+FEFF-prefixed patch directory beside the real one.

augment_external_source also joined ANY token onto the DS data dir, so a
``../x`` pointer read and wrote its caches outside that dir; it now refuses
a token that is not one path segment, as the other two already did.

core/item_wpa.py (the fourth Q-485 site) is held by lane/true-audit
02a3f65833 and is not covered here.
"""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest

import core.augment_external_source as aes
import core.laning_verdicts as lv
import core.self_cast_log as scl

_BOM = b"\xef\xbb\xbf"
_PATCH = "16.22.1"


def _pointer(ds_dir: Path, raw: bytes) -> None:
    ds_dir.mkdir(parents=True, exist_ok=True)
    (ds_dir / "current.txt").write_bytes(raw)


# -- laning_verdicts ---------------------------------------------------------


def test_laning_verdicts_reads_a_bom_pointer_as_the_patch(tmp_path, monkeypatch):
    _pointer(tmp_path, _BOM + _PATCH.encode() + b"\n")
    monkeypatch.setattr(lv, "_DS_DATA_DIR", tmp_path)
    assert lv._resolve_patch() == _PATCH


def test_laning_verdicts_plain_pointer_unchanged(tmp_path, monkeypatch):
    _pointer(tmp_path, _PATCH.encode() + b"\r\n")
    monkeypatch.setattr(lv, "_DS_DATA_DIR", tmp_path)
    assert lv._resolve_patch() == _PATCH


# -- self_cast_log -----------------------------------------------------------


def test_self_cast_log_reads_a_bom_pointer_as_the_patch(tmp_path):
    _pointer(tmp_path, _BOM + _PATCH.encode() + b"\n")
    assert scl._current_patch(tmp_path) == _PATCH


def test_self_cast_log_still_refuses_a_path_token_behind_a_bom(tmp_path):
    _pointer(tmp_path, _BOM + b"../evil\n")
    assert scl._current_patch(tmp_path) is None


# -- augment_external_source -------------------------------------------------


@pytest.fixture
def aes_root(tmp_path, monkeypatch):
    ds = tmp_path / "ds"
    ds.mkdir()
    monkeypatch.setattr(aes, "_DS_DATA_DIR", ds)
    monkeypatch.setattr(aes, "_PATCH_FILE", ds / "current.txt")
    aes.reset_cache()
    yield ds
    aes.reset_cache()


_PAYLOAD = {
    "meta": {"patch": "16.22", "generated_at": "2026-12-01T00:00:00Z"},
    "data": [{"augment_id": 101, "stats": {"win_rate": 0.55, "num_games": 900}}],
}


def _refresh(ds: Path) -> None:
    with mock.patch.object(aes, "_http_get_json", return_value=_PAYLOAD):
        aes.refresh_cache("mayhem", force=True)


def test_augment_reads_a_bom_pointer_as_the_patch(aes_root):
    _pointer(aes_root, _BOM + _PATCH.encode() + b"\n")
    assert aes._current_patch() == _PATCH


def test_augment_bom_pointer_caches_into_the_real_patch_dir(aes_root):
    """The cache write lands in ``<ds>/16.22.1``, never in a BOM dir."""
    _pointer(aes_root, _BOM + _PATCH.encode() + b"\n")
    _refresh(aes_root)
    assert (aes_root / _PATCH / "mayhem_augment_stats.json").is_file()
    junk = [p.name for p in aes_root.iterdir() if p.name.startswith("\ufeff")]
    assert junk == []


@pytest.mark.parametrize(
    "token",
    ["../evil", "..", ".", "a/b", "a\\b", "C:evil", "16.22.1\n../evil", "\x00x"],
)
def test_augment_refuses_a_token_that_is_not_one_path_segment(aes_root, token):
    _pointer(aes_root, token.encode())
    assert aes._current_patch() == ""


def test_augment_path_token_writes_nothing_outside_the_ds_dir(aes_root):
    _pointer(aes_root, b"../evil\n")
    _refresh(aes_root)
    assert not (aes_root.parent / "evil").exists()


def test_augment_path_token_reads_no_cache_outside_the_ds_dir(aes_root):
    """A planted snapshot one level above the DS dir is never served."""
    evil = aes_root.parent / "evil"
    evil.mkdir()
    (evil / "cherry_augments.json").write_text(
        '{"rc_patch": "../evil", "augments": {"7": {"name": "Planted"}},'
        ' "name_index": {"planted": 7}}',
        encoding="utf-8",
    )
    _pointer(aes_root, b"../evil\n")
    boom = mock.Mock(side_effect=aes.AugmentSourceError("offline"))
    with mock.patch.object(aes, "_http_get", boom):
        table = aes.get_augment_meta()
    assert not table.has_data


def test_augment_plain_pointer_unchanged(aes_root):
    _pointer(aes_root, _PATCH.encode() + b"\r\n")
    assert aes._current_patch() == _PATCH
