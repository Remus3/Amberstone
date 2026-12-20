"""True-audit of tft/setdata_cache.py (s144 cycle 722, S144-T-2917..2920).

The module fetches a TFT set's reduced extract at runtime into the
gitignored data/tft/setdata/ and re-runs gap fills over it (reapply, called
unguarded by tft/setdata_infer.py run). Pinned here:

- 2917: reapply over a DAMAGED runtime extract (a unit row without traits, a
  trait row without breakpoints, an unhashable item apiName, a non-list
  _overlays, a non-string unit name beside another unit) raised KeyError /
  TypeError out of reapply, and so out of `python -m tft.setdata_infer`. It
  now refuses the file with an error result and writes nothing.
- 2918: reapply took a float or bool `_set` as the set number (19.0 == 19)
  and rewrote the file with `_set: 19.0`. Only an int `_set` is accepted.
- 2919: the Data Dragon version string from versions.json went into the
  per-document URLs unchecked ("16.23.1/../../x", "16.23.1?q"). Only a dotted
  numeric version is accepted.
- 2920: _http_get refused a non-https url on entry, but a redirect to http://
  was followed and its body returned. The final url is now checked too.

Fixtures only, no network.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tft import setdata_cache, tft_set

SID = 19


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.delenv(tft_set.ENV_PIN, raising=False)
    monkeypatch.setenv(tft_set.SETDATA_DIR_ENV, str(tmp_path / "runtime_setdata"))

    def _no_net(*_a, **_k):
        msg = "network disabled in tests"
        raise OSError(msg)

    monkeypatch.setattr(setdata_cache, "_default_fetch", _no_net)
    monkeypatch.setattr(setdata_cache, "open_consented", _no_net)


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(obj, indent=1).encode("ascii") + b"\n")


def _good() -> dict:
    return setdata_cache.from_ddragon(
        {"version": "16.23.1", "data": {
            "TFT19_A": {"id": "TFT19_A", "name": "Alpha", "cost": 1, "tier": 1},
            "TFT19_B": {"id": "TFT19_B", "name": "Bravo", "cost": 1, "tier": 1},
        }},
        {"data": {"TT": {"id": "TFT19_Tank", "name": "Tank"}}},
        {"data": {"I": {"id": "TFT_Item_I", "name": "Item I"}}},
        None, SID,
    )


@pytest.fixture
def root(tmp_path) -> Path:
    """A root with a donor set 18 and set 19 patch notes, so every fill runs."""
    r = tmp_path / "root"
    _write(r / "data" / "meta" / "tft_set18_cdragon.json",
           {"items": [{"apiName": "TFT_Item_I", "composition": ["a", "b"]}]})
    _write(tft_set.setdata_dir(r) / setdata_cache.PATCHNOTES_NAME.format(n=SID), {
        "_origin": setdata_cache.PATCHNOTES_ORIGIN, "_set": SID,
        "units": [{"apiName": "TFT19_A", "traits": ["Tank"]}],
        "traits": [{"apiName": "TFT19_Tank", "name": "Tank", "breakpoints": [2, 4]}],
    })
    return r


def _runtime(root: Path) -> Path:
    return tft_set.runtime_path(SID, root)


def test_reapply_fills_a_well_formed_partial(root):
    _write(_runtime(root), _good())
    res = setdata_cache.reapply(SID, root=root)
    assert res["error"] is None
    assert res["path"] == str(_runtime(root))
    doc = json.loads(_runtime(root).read_text(encoding="ascii"))
    tank = next(t for t in doc["traits"] if t["apiName"] == "TFT19_Tank")
    assert tank["breakpoints"] == [2, 4]
    item = next(i for i in doc["items"] if i["apiName"] == "TFT_Item_I")
    assert item["composition"] == ["a", "b"]


def _unit_no_traits(d):
    d["units"][0].pop("traits")


def _trait_no_breakpoints(d):
    d["traits"][0].pop("breakpoints")


def _item_api_list(d):
    d["items"][0]["apiName"] = ["x"]


def _overlays_int(d):
    d["_overlays"] = 5


def _unit_name_int(d):
    d["units"][0]["name"] = 5


def _unit_cost_str(d):
    d["units"][0]["cost"] = "1"


def _units_not_list(d):
    d["units"] = {"a": 1}


@pytest.mark.parametrize("damage", [
    _unit_no_traits, _trait_no_breakpoints, _item_api_list, _overlays_int,
    _unit_name_int, _unit_cost_str, _units_not_list,
])
def test_reapply_refuses_a_damaged_runtime_extract_without_raising(root, damage):
    doc = _good()
    damage(doc)
    _write(_runtime(root), doc)
    before = _runtime(root).read_bytes()
    res = setdata_cache.reapply(SID, root=root)
    assert res["path"] is None
    assert res["complete"] is False
    assert "malformed" in (res["error"] or "")
    assert _runtime(root).read_bytes() == before, "a refused file is not rewritten"


@pytest.mark.parametrize("bad_set", [19.0, True, "19"])
def test_reapply_takes_only_an_int_set_header(root, bad_set):
    doc = _good()
    doc["_set"] = bad_set
    _write(_runtime(root), doc)
    before = _runtime(root).read_bytes()
    res = setdata_cache.reapply(SID, root=root)
    assert res["path"] is None
    assert _runtime(root).read_bytes() == before


def test_well_formed_check_accepts_every_builder_output(root):
    _write(_runtime(root), _good())
    setdata_cache.reapply(SID, root=root)
    filled = json.loads(_runtime(root).read_text(encoding="ascii"))
    assert setdata_cache._malformed(_good()) is None  # noqa: SLF001
    assert setdata_cache._malformed(filled) is None  # noqa: SLF001


# -- 2919: the Data Dragon version reaches a URL only when it is a version --------------------

def _dd_fetch(version: object, seen: list):
    champions = {"version": "16.23.1", "data": {
        "TFT19_A": {"id": "TFT19_A", "name": "Alpha", "cost": 1, "tier": 1}}}

    def fetch(kind: str, target: str) -> bytes:
        seen.append(target)
        if target == setdata_cache.DDRAGON_VERSIONS_URL:
            return json.dumps([version, "16.22.1"]).encode("ascii")
        if target.endswith("/tft-champion.json"):
            return json.dumps(champions).encode("ascii")
        return b"{}"

    return fetch


@pytest.mark.parametrize("version", [
    "16.23.1/../../api", "16.23.1?x=1", "16.23.1#", "lolpatch_3.7", " 16.23.1 x",
    "16..1", "16",
])
def test_ddragon_refuses_a_version_that_is_not_dotted_digits(version):
    seen: list = []
    with pytest.raises(ValueError, match="version"):
        setdata_cache._try_ddragon(SID, _dd_fetch(version, seen))  # noqa: SLF001
    assert seen == [setdata_cache.DDRAGON_VERSIONS_URL], "no document url was built"


@pytest.mark.parametrize("version", ["16.23.1", "14.1.1", "16.23"])
def test_ddragon_accepts_a_dotted_numeric_version(version):
    seen: list = []
    out = setdata_cache._try_ddragon(SID, _dd_fetch(version, seen))  # noqa: SLF001
    assert out is not None
    assert any(f"/cdn/{version}/data/" in t for t in seen)


# -- 2920: a redirect to http:// is not a https fetch -----------------------------------------

class _Resp:
    def __init__(self, url: str, body: bytes) -> None:
        self.url, self._body = url, body

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None

    def read(self, amt: int = -1) -> bytes:
        return self._body if amt < 0 else self._body[:amt]

    def geturl(self) -> str:
        return self.url


def test_http_get_refuses_a_body_served_after_a_redirect_to_http(monkeypatch):
    monkeypatch.setattr(setdata_cache, "open_consented",
                        lambda req, timeout: _Resp("http://example.test/x.json", b"[]"))
    with pytest.raises(OSError, match="non-https"):
        setdata_cache._http_get("https://example.test/x.json")  # noqa: SLF001


def test_http_get_returns_a_https_body(monkeypatch):
    monkeypatch.setattr(setdata_cache, "open_consented",
                        lambda req, timeout: _Resp("https://example.test/y.json", b"[1]"))
    assert setdata_cache._http_get("https://example.test/x.json") == b"[1]"  # noqa: SLF001


def test_http_get_still_refuses_a_non_https_url_on_entry(monkeypatch):
    called: list = []
    monkeypatch.setattr(setdata_cache, "open_consented",
                        lambda req, timeout: called.append(req))
    with pytest.raises(OSError, match="non-https"):
        setdata_cache._http_get("http://example.test/x.json")  # noqa: SLF001
    assert called == []
