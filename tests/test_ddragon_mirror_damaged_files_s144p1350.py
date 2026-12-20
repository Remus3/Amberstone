"""S144-P-1350: a damaged file no longer stops the DDragon mirror refresh.

tools/ddragon_mirror_refresh.py runs as the daily RC-DDragonMirrorRefresh task.
Its `_index.json`, asset manifest, bundle cache and champion-detail cache can
all be rebuilt from the CDN, and most readers already said so. These cases
still ended the run, every day, until a person deleted the file: an index that
did not parse or was not an object, a manifest with a bad byte or a wrong
`assets`, and a too-deep or wrong-type cached bundle or detail. One
champion-detail reply with a bad byte also ended the run for every champion.

A damaged file now reads as absent. A file that is only LOCKED still raises: it
may be good, and the next daily run reads it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools import ddragon_mirror_refresh as ddr  # noqa: E402

_VER = "16.18.1"
_DAMAGED = {
    "cut short": b'{"latest_pulled": "16.',
    "empty": b"",
    "nul bytes": b"\x00" * 64,
    "bad byte": b'{"latest_pulled": "\xff"}',
    "too deep": b"[" * 200_000,
    "a string": b'"16.18.1"',
    "null": b"null",
    "a number": b"7",
}
_damaged = pytest.mark.parametrize("raw", _DAMAGED.values(), ids=_DAMAGED.keys())
_GOOD_DETAIL = {"data": {"Ahri": {"spells": []}}}
_GOOD_BUNDLE = {"data": {"Ahri": {"image": {"full": "Ahri.png"}}}}


@pytest.fixture(autouse=True)
def _tmp_mirror(tmp_path, monkeypatch):
    """Point every mirror path at tmp_path and refuse the network."""
    monkeypatch.setattr(ddr, "META_DIR", tmp_path / "meta")
    monkeypatch.setattr(ddr, "WEB_DIR", tmp_path / "web")
    monkeypatch.setattr(ddr, "INDEX_PATH", tmp_path / "meta" / "_index.json")

    def _no_network(url, **_kw):
        pytest.fail(f"unexpected fetch: {url}")

    monkeypatch.setattr(ddr, "http_get", _no_network)


def _put(path: Path, raw: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def _reply(monkeypatch, body: bytes) -> None:
    class _Res:
        status = 200
        headers: dict = {}

    _Res.body = body
    monkeypatch.setattr(ddr, "http_get", lambda _url, **_kw: _Res)


@_damaged
def test_a_damaged_index_reads_as_no_index(raw):
    _put(ddr.INDEX_PATH, raw)

    assert ddr.read_index() == {}


def test_a_good_index_is_read_and_an_absent_one_is_empty():
    assert ddr.read_index() == {}
    ddr.write_index(_VER, ddr.BUNDLE_NAMES)
    assert ddr.read_index()["latest_pulled"] == _VER


def test_a_run_over_a_damaged_index_writes_a_good_one(monkeypatch):
    _put(ddr.INDEX_PATH, _DAMAGED["nul bytes"])
    monkeypatch.setattr(ddr, "run", lambda *_a, **_kw: ddr.PlanStats(total=1, skipped_present=1))

    assert ddr.main(["--version", _VER, "--no-prune"]) == 0

    assert json.loads(ddr.INDEX_PATH.read_bytes())["latest_pulled"] == _VER


@_damaged
def test_a_damaged_manifest_is_rebuilt(raw):
    _put(ddr.manifest_path(_VER), raw)

    assert ddr.read_manifest(_VER) == {"version": _VER, "assets": {}}


@pytest.mark.parametrize("assets", [None, [], "x", 3])
def test_a_manifest_with_the_wrong_assets_type_starts_an_empty_one(assets):
    _put(ddr.manifest_path(_VER), json.dumps({"assets": assets}).encode())

    assert ddr.read_manifest(_VER)["assets"] == {}


def test_a_bad_manifest_entry_is_dropped_and_the_good_ones_stay():
    good = {"size": 3, "sha256": "ab", "etag": "e"}
    _put(ddr.manifest_path(_VER), json.dumps({"assets": {"a.png": good, "b.png": "x", "c.png": None}}).encode())

    assert ddr.read_manifest(_VER)["assets"] == {"a.png": good}


def test_a_locked_manifest_still_raises(monkeypatch):
    _put(ddr.manifest_path(_VER), b'{"assets": {}}')

    def locked(_self):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(Path, "read_bytes", locked)
    with pytest.raises(PermissionError):
        ddr.read_manifest(_VER)


@_damaged
def test_a_damaged_cached_bundle_is_fetched_again(monkeypatch, raw):
    dest = _put(ddr.META_DIR / _VER / "champion.json", raw)
    _reply(monkeypatch, json.dumps(_GOOD_BUNDLE).encode())

    assert ddr.read_or_pull_bundle(_VER, "champion") == _GOOD_BUNDLE
    assert json.loads(dest.read_bytes()) == _GOOD_BUNDLE


def test_the_rune_bundle_is_a_list_and_is_read_from_the_cache():
    _put(ddr.META_DIR / _VER / "runesReforged.json", b'[{"icon": "a.png"}]')

    assert ddr.read_or_pull_bundle(_VER, "runesReforged") == [{"icon": "a.png"}]


@_damaged
def test_a_damaged_cached_detail_is_fetched_again(monkeypatch, raw):
    dest = _put(ddr.META_DIR / _VER / "champion_detail" / "Ahri.json", raw)
    _reply(monkeypatch, json.dumps(_GOOD_DETAIL).encode())

    assert ddr.read_or_pull_champion_detail(_VER, "Ahri") == _GOOD_DETAIL
    assert json.loads(dest.read_bytes()) == _GOOD_DETAIL


@_damaged
def test_a_bad_bundle_reply_is_named_and_never_stored(monkeypatch, raw):
    _reply(monkeypatch, raw)

    with pytest.raises(RuntimeError, match=f"bundle champion@{_VER}"):
        ddr.pull_bundle(_VER, "champion")
    assert not (ddr.META_DIR / _VER / "champion.json").exists()


@_damaged
def test_a_bad_detail_reply_skips_one_champion(monkeypatch, raw):
    _reply(monkeypatch, raw)

    assert ddr.pull_champion_detail(_VER, "Ahri") is None
    assert not (ddr.META_DIR / _VER / "champion_detail" / "Ahri.json").exists()
