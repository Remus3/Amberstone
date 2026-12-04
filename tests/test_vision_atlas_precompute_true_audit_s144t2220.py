"""s144 true-audit of core/vision_atlas_precompute.py (S144-T-2220..2229).

Each test pins one confirmed weakness of the offline dhash atlas generator:

- 2220 icon_hash read a path with cv2.imread (a non-ASCII folder read as no
  icon on Windows, S144-T-271) and decoded a file of any size.
- 2221 build_manifest: one unhashable category blanked the whole manifest and
  a repeated category counted its icons twice in total_icons.
- 2222 main wrote an EMPTY manifest over the canonical one and returned 0, and
  returned 0 after a failed write.
- 2223 _patch recorded a BOM, a second line or junk text as the patch.
- 2224 hex64 rendered a negative int as all ones and read bool / float /
  decimal str as a hash.
- 2225 a stored hash string with an underscore, a sign or non-ASCII digits
  read as a valid hash.
- 2226 nearest offered a corrupt category's "count" as a matching stem, one
  non-str stem blanked the result, and a bool top_k read as 1.
- 2227 load_manifest returned a non-object JSON body, read a BOM file as no
  manifest and accepted NaN.
- 2228 write_manifest wrote non-strict JSON (NaN) and a non-object body, and
  failed silently.
- 2229 dhash took a bool, float or unbounded hash_size.

ASCII only. Synthetic data only.
"""
import logging
import shutil

import numpy as np
import pytest

import core.vision_atlas_precompute as vap
import core.vision_template_match as vtm

_ZERO = "0" * 16


def _a_tracked_item_icon():
    ids = vtm.list_ids("items")
    assert ids, "no tracked item icons"
    return vtm._CATEGORY_DIRS["items"] / (ids[0] + ".png")


# ------------------------------------------------------------------ 2220
def test_icon_hash_reads_a_non_ascii_path(tmp_path):
    pytest.importorskip("cv2")
    src = _a_tracked_item_icon()
    folder = tmp_path / ("ic" + chr(0xF4) + "nes")
    folder.mkdir()
    dst = folder / "x.png"
    shutil.copyfile(src, dst)
    want = vap.icon_hash(src)
    assert isinstance(want, int)
    assert vap.icon_hash(dst) == want


def test_icon_hash_skips_an_oversized_file_unread(tmp_path, monkeypatch):
    pytest.importorskip("cv2")
    p = tmp_path / "big.png"
    shutil.copyfile(_a_tracked_item_icon(), p)
    monkeypatch.setattr(vap, "_MAX_ICON_BYTES", 16)
    reads = []
    real_read = type(p).read_bytes

    def _spy(self):
        reads.append(self)
        return real_read(self)

    monkeypatch.setattr(type(p), "read_bytes", _spy)
    assert vap.icon_hash(p) is None
    assert reads == []  # skipped unread, not read then dropped


def test_icon_hash_skips_a_png_declaring_a_huge_edge_undecoded(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    data = bytearray(_a_tracked_item_icon().read_bytes())
    data[16:24] = (100000).to_bytes(4, "big") + (100000).to_bytes(4, "big")
    p = tmp_path / "bomb.png"
    p.write_bytes(bytes(data))
    calls = []

    def _spy(*args, **kwargs):
        calls.append(1)
        return None

    monkeypatch.setattr(cv2, "imdecode", _spy)
    assert vap.icon_hash(p) is None
    assert calls == []


def test_icon_hash_missing_file_is_none(tmp_path):
    pytest.importorskip("cv2")
    assert vap.icon_hash(tmp_path / "nope.png") is None


# ------------------------------------------------------------------ 2221
@pytest.fixture
def _fake_atlas(monkeypatch):
    monkeypatch.setattr(vtm, "list_ids", lambda cat: ["a", "b"] if cat in ("items", "spells") else [])
    monkeypatch.setattr(vap, "icon_hash", lambda path: 5)


@pytest.mark.usefixtures("_fake_atlas")
def test_build_manifest_skips_a_junk_category_instead_of_blanking():
    m = vap.build_manifest(["items", ["junk"], {"d": 1}, None, 7])
    assert set(m["categories"]) == {"items"}
    assert m["categories"]["items"]["count"] == 2
    assert m["total_icons"] == 2


@pytest.mark.usefixtures("_fake_atlas")
def test_build_manifest_counts_a_repeated_category_once():
    m = vap.build_manifest(["items", "items", "spells"])
    assert m["total_icons"] == 4
    assert m["total_icons"] == sum(c["count"] for c in m["categories"].values())


def test_build_manifest_logs_a_catastrophic_failure(monkeypatch, caplog):
    def _boom():
        raise RuntimeError("synthetic")

    monkeypatch.setattr(vtm, "available_categories", _boom)
    with caplog.at_level(logging.WARNING, logger="rc.vision_atlas_precompute"):
        m = vap.build_manifest()
    assert m["categories"] == {}
    assert m["total_icons"] == 0
    assert any("RuntimeError" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------------ 2222
def test_main_never_replaces_a_manifest_with_an_empty_one(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(vap, "icon_hash", lambda path: None)  # e.g. cv2 absent
    out = tmp_path / "m.json"
    out.write_text('{"keep": 1}\n', encoding="utf-8")
    rc = vap.main(["--categories", "items", "--out", str(out)])
    assert rc == 1
    assert out.read_text(encoding="utf-8") == '{"keep": 1}\n'
    assert "REFUSED" in capsys.readouterr().out


def test_main_a_typo_category_is_refused(tmp_path):
    out = tmp_path / "m.json"
    assert vap.main(["--categories", "itemz", "--out", str(out)]) == 1
    assert not out.exists()


@pytest.mark.usefixtures("_fake_atlas")
def test_main_a_failed_write_returns_1(tmp_path, monkeypatch):
    monkeypatch.setattr(vap, "write_manifest", lambda manifest, path=None: None)
    assert vap.main(["--categories", "items", "--out", str(tmp_path / "m.json")]) == 1


@pytest.mark.usefixtures("_fake_atlas")
def test_main_success_writes_and_returns_0(tmp_path):
    out = tmp_path / "m.json"
    assert vap.main(["--categories", "items", "--out", str(out)]) == 0
    assert vap.load_manifest(out)["total_icons"] == 2


# ------------------------------------------------------------------ 2223
@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (b"16.23.1", "16.23.1"),
        (b"16.23.1\r\n", "16.23.1"),
        (b"\xef\xbb\xbf16.23.1", "16.23.1"),
        (b"16.23.1\nsecond line", "unknown"),
        (b"junk", "unknown"),
        ("\u0661\u0666.23.1".encode(), "unknown"),
        (b"16.023.1", "unknown"),
        (b"\xff\xfe", "unknown"),
        (b"", "unknown"),
    ],
)
def test_patch_reads_only_a_patch_name(tmp_path, monkeypatch, raw, want):
    p = tmp_path / "current.txt"
    p.write_bytes(raw)
    monkeypatch.setattr(vap, "_PATCH_FILE", p)
    assert vap._patch() == want


# ------------------------------------------------------------------ 2224
@pytest.mark.parametrize("bad", [-1, -(2 ** 70), True, False, 3.9, float("nan"), "12", None, b"\x01"])
def test_hex64_reads_a_non_hash_as_zero(bad):
    assert vap.hex64(bad) == _ZERO


def test_hex64_keeps_valid_ints():
    assert vap.hex64(0) == _ZERO
    assert vap.hex64(0xABCDEF) == "0000000000abcdef"
    assert vap.hex64(2 ** 64 - 1) == "f" * 16
    assert vap.hex64(np.uint64(255)) == "00000000000000ff"


# ------------------------------------------------------------------ 2225
@pytest.mark.parametrize("bad", ["1_0", "+f", "-0", "\u0661", "\uff11", "f f", "0x", ""])
def test_hamming_refuses_a_non_hex_string(bad):
    assert vap.hamming(bad, 0) is None


def test_hamming_keeps_plain_hex_strings():
    assert vap.hamming(" ff ", 255) == 0
    assert vap.hamming("0xff", 255) == 0
    assert vap.hamming("FF", 255) == 0
    assert vap.hamming("00ff00ff00ff00ff", 0x00FF00FF00FF00FF) == 0


# ------------------------------------------------------------------ 2226
def test_nearest_never_offers_a_corrupt_categorys_count():
    assert vap.nearest(0, {"count": 3, "icons": ["a"]}) == []
    assert vap.nearest(0, {"count": 3, "icons": None}) == []


def test_nearest_skips_a_non_str_stem():
    table = {1: _ZERO, "a": _ZERO, ("t",): _ZERO}
    assert vap.nearest(0, table) == [("a", 0)]


def test_nearest_bool_top_k_reads_as_default():
    table = {str(i): vap.hex64(i) for i in range(8)}
    assert len(vap.nearest(0, table, top_k=True)) == 5
    assert len(vap.nearest(0, table, top_k=2)) == 2


# ------------------------------------------------------------------ 2227
@pytest.mark.parametrize("body", [b"[1, 2]", b'"s"', b"3", b"null", b'{"total_icons": NaN}'])
def test_load_manifest_reads_a_non_object_or_nan_as_empty(tmp_path, body):
    p = tmp_path / "m.json"
    p.write_bytes(body)
    assert vap.load_manifest(p) == {}


def test_load_manifest_reads_a_bom_file(tmp_path):
    p = tmp_path / "m.json"
    p.write_bytes(b'\xef\xbb\xbf{"total_icons": 1}')
    assert vap.load_manifest(p) == {"total_icons": 1}


# ------------------------------------------------------------------ 2228
@pytest.mark.parametrize("bad", [{"x": float("nan")}, {"x": float("inf")}, [1], "s", None])
def test_write_manifest_refuses_a_non_strict_body(tmp_path, bad, caplog):
    p = tmp_path / "m.json"
    with caplog.at_level(logging.WARNING, logger="rc.vision_atlas_precompute"):
        assert vap.write_manifest(bad, p) is None
    assert not p.exists()
    assert caplog.records


def test_write_manifest_logs_a_failed_write(tmp_path, monkeypatch, caplog):
    def _fail(path, text):
        raise OSError("synthetic")

    monkeypatch.setattr(vap, "atomic_write_text", _fail)
    with caplog.at_level(logging.WARNING, logger="rc.vision_atlas_precompute"):
        assert vap.write_manifest({"a": 1}, tmp_path / "m.json") is None
    assert any("OSError" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------------ 2229
@pytest.mark.parametrize("bad", [True, False, 8.0, "8", 0, -3, 200])
def test_dhash_refuses_a_bad_hash_size(bad):
    arr = np.tile(np.arange(16.0), (16, 1))
    assert vap.dhash(arr, hash_size=bad) is None


def test_dhash_keeps_a_small_custom_hash_size():
    dec = np.tile(np.arange(16.0)[::-1], (16, 1))
    assert vap.dhash(dec, hash_size=4) == 2 ** 16 - 1
