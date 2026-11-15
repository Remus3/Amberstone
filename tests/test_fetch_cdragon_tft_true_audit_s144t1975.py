"""S144-T-1975..1981: scripts/fetch_cdragon_tft.py survives a malformed
CommunityDragon payload.

The ingest reads a 24 MB JSON document RC did not author. Every malformed
shape below used to escape `main` as a traceback (AttributeError / TypeError /
RecursionError / http.client.IncompleteRead, none of which `main` handles) or
to write a bad extract (a NaN token that strict JSON readers refuse, a trait
list spelled out letter by letter, an object where a version string belongs).
Now a malformed top level is one error line and exit 1 with nothing written;
a malformed row or field is dropped or reads None; and the written file is
always strict JSON.

No network: `_http_get` is stubbed, or `open_consented` is, for the transport
cases.
"""
from __future__ import annotations

import copy
import http.client
import json
from pathlib import Path

import pytest

import scripts.fetch_cdragon_tft as fct

# The real GET, captured before the autouse fixture stubs it out.
_REAL_HTTP_GET = fct._http_get
VERSION = "16.21.1+branch.releases-16-21.content.release"


def _champ(api, name, cost=1, traits=("Fae",), role="APTank"):
    return {"apiName": api, "name": name, "cost": cost, "traits": list(traits),
            "role": role, "stats": {"hp": 600.0},
            "ability": {"desc": "x", "name": "y", "variables": []}}


def _item(api, name, *, aug=False, comp=(), traits=()):
    return {"apiName": api, "name": name, "desc": f"{name} desc",
            "isAugment": aug, "composition": list(comp),
            "associatedTraits": list(traits), "effects": {}}


BASE = {
    "sets": {"18": {
        "name": "Set10",
        "champions": [_champ("DA_18_Kobuko", "Kobuko", 1, ["Sprykin", "Brawler"]),
                      _champ("DA_18_Alune", "Alune", 5, ["Lunar"])],
        "traits": [{"apiName": "DA_18_Fae", "name": "Fae", "desc": "d",
                    "effects": [{"minUnits": 3, "maxUnits": 4, "variables": {}}]}],
    }},
    "setData": [{"mutator": "TFTSet18", "number": 18,
                 "augments": ["DA_18_Aug"], "items": ["DA_18_Emblem"]}],
    "items": [_item("DA_18_Aug", "Aug", aug=True, traits=["DA_18_Fae"]),
              _item("DA_18_Emblem", "Emblem", comp=["Spatula", "BFSword"])],
}


def _payload():
    return copy.deepcopy(BASE)


def _strict_loads(raw: bytes):
    """json.loads that refuses NaN / Infinity, as a strict reader would."""
    def _refuse(token):
        raise AssertionError(f"non-JSON constant {token} written")
    return json.loads(raw, parse_constant=_refuse)


def _run(tmp_path, payload_bytes: bytes, *, meta=None):
    """Write payload_bytes as a local --source and run main; (rc, out path)."""
    src = tmp_path / "en_us.json"
    src.write_bytes(payload_bytes)
    if meta is not None:
        (tmp_path / "content-metadata.json").write_bytes(meta)
    out = tmp_path / "out" / "x.json"
    out.parent.mkdir()
    out.write_bytes(b'{"keep": true}\n')
    return fct.main(["--set", "18", "--source", str(src), "--out", str(out)]), out


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    monkeypatch.setattr(fct, "_http_get", lambda url, **_kw: pytest.fail("network used"))


# -- S144-T-1975: a malformed TOP LEVEL is one error line, nothing written ------

@pytest.mark.parametrize("payload", [
    [], None, "sets", 7,
    {"sets": ["18"]},
    {"sets": "18"},
], ids=["list", "null", "string", "number", "sets-list", "sets-string"])
def test_a_malformed_top_level_is_an_error_line_not_a_traceback(tmp_path, capsys, payload):
    rc, out = _run(tmp_path, json.dumps(payload).encode("ascii"))
    assert rc == 1
    assert out.read_bytes() == b'{"keep": true}\n'
    assert list(out.parent.glob("*.tmp")) == []
    err = capsys.readouterr().err
    assert err.startswith("fetch_cdragon_tft: ") and err.count("\n") == 1


def test_build_extract_names_the_bad_top_level_type():
    with pytest.raises(ValueError, match="not a JSON object"):
        fct.build_extract([], 18, branch="latest", content_version=None, fetched="x")


def test_a_too_deeply_nested_payload_is_an_error_line(tmp_path, capsys):
    rc, out = _run(tmp_path, b"[" * 200000)
    assert rc == 1
    assert out.read_bytes() == b'{"keep": true}\n'
    assert capsys.readouterr().err.startswith("fetch_cdragon_tft: ")


# -- S144-T-1976: a container of the wrong TYPE holds no rows ------------------

def _set18(p):
    return p["sets"]["18"]


@pytest.mark.parametrize("mutate", [
    lambda p: _set18(p).__setitem__("champions", 7),
    lambda p: _set18(p).__setitem__("traits", 7),
    lambda p: _set18(p)["traits"][0].__setitem__("effects", 7),
    lambda p: _set18(p)["champions"][0].__setitem__("traits", 7),
    lambda p: p.__setitem__("items", 7),
    lambda p: p.__setitem__("setData", 7),
    lambda p: p["setData"][0].__setitem__("items", 7),
    lambda p: p["items"][1].__setitem__("composition", 7),
    lambda p: p["items"][0].__setitem__("associatedTraits", 7),
], ids=["champions", "traits", "trait-effects", "champ-traits", "items",
        "setData", "row-items", "composition", "associatedTraits"])
def test_a_wrong_typed_container_is_skipped_not_a_crash(tmp_path, mutate):
    p = _payload()
    mutate(p)
    rc, out = _run(tmp_path, json.dumps(p).encode("ascii"))
    assert rc == 0
    ex = _strict_loads(out.read_bytes())
    assert ex["_set"] == 18


def test_a_dict_standing_for_a_list_holds_no_rows():
    p = _payload()
    _set18(p)["champions"] = {"DA_18_Kobuko": _champ("DA_18_Kobuko", "Kobuko")}
    ex = fct.build_extract(p, 18, branch="latest", content_version=None, fetched="x")
    assert ex["units"] == [] and ex["_counts"]["champions_raw"] == 0


# -- S144-T-1977: a STRING is not a list of its characters ---------------------

def test_a_string_trait_list_is_not_spelled_out():
    p = _payload()
    _set18(p)["champions"][0]["traits"] = "Fae"
    ex = fct.build_extract(p, 18, branch="latest", content_version=None, fetched="x")
    assert "Kobuko" not in ex["champions"]
    assert all(len(t) > 1 for ts in ex["unit_traits"].values() for t in ts)


def test_string_composition_and_associated_traits_are_not_spelled_out():
    p = _payload()
    p["items"][1]["composition"] = "Spatula"
    p["items"][0]["associatedTraits"] = "DA_18_Fae"
    ex = fct.build_extract(p, 18, branch="latest", content_version=None, fetched="x")
    assert ex["items"][0]["composition"] == []
    assert ex["augments"][0]["associatedTraits"] == []


def test_a_string_api_list_on_the_set_row_lists_no_items():
    p = _payload()
    p["setData"][0]["items"] = "DA_18_Emblem"
    ex = fct.build_extract(p, 18, branch="latest", content_version=None, fetched="x")
    assert ex["items"] == []


def test_non_string_entries_in_name_and_api_lists_are_dropped():
    p = _payload()
    _set18(p)["champions"][0]["traits"] = ["Sprykin", 7, None, {"a": 1}, ""]
    p["setData"][0]["items"] = ["DA_18_Emblem", {"x": 1}, ["y"], 5]
    p["items"].append({"apiName": ["DA_18_List"], "name": "bad", "isAugment": False})
    p["items"][1]["composition"] = ["Spatula", 3, None, "BFSword"]
    ex = fct.build_extract(p, 18, branch="latest", content_version=None, fetched="x")
    assert ex["unit_traits"]["Kobuko"] == ["Sprykin"]
    assert [i["apiName"] for i in ex["items"]] == ["DA_18_Emblem"]
    assert ex["items"][0]["composition"] == ["Spatula", "BFSword"]


def test_a_truthy_non_bool_is_augment_is_not_an_augment():
    p = _payload()
    p["items"][1]["isAugment"] = "false"   # a string, truthy
    ex = fct.build_extract(p, 18, branch="latest", content_version=None, fetched="x")
    assert [i["apiName"] for i in ex["items"]] == ["DA_18_Emblem"]


# -- S144-T-1978: no NaN token and no object where a scalar belongs ------------

def test_non_finite_and_non_numeric_scalars_never_reach_the_extract(tmp_path):
    p = _payload()
    kob, alu = _set18(p)["champions"]
    kob["cost"] = float("nan")
    alu["cost"] = "5"
    kob["role"] = {"x": 1}
    alu["role"] = 3
    _set18(p)["traits"][0]["effects"][0]["minUnits"] = float("inf")
    # json.dumps writes NaN / Infinity tokens and json.loads reads them back,
    # exactly as a payload carrying them would arrive.
    rc, out = _run(tmp_path, json.dumps(p).encode("ascii"))
    assert rc == 0
    ex = _strict_loads(out.read_bytes())
    units = {u["name"]: u for u in ex["units"]}
    assert units["Kobuko"]["cost"] is None and units["Alune"]["cost"] is None
    assert units["Kobuko"]["role"] is None and units["Alune"]["role"] is None
    assert ex["unit_costs"] == {"Alune": None, "Kobuko": None}
    assert ex["traits"][0]["breakpoints"] == [None]


def test_a_bool_cost_or_breakpoint_is_not_a_number():
    p = _payload()
    _set18(p)["champions"][0]["cost"] = True
    _set18(p)["traits"][0]["effects"][0]["minUnits"] = False
    ex = fct.build_extract(p, 18, branch="latest", content_version=None, fetched="x")
    assert ex["unit_costs"]["Kobuko"] is None
    assert ex["traits"][0]["breakpoints"] == [None]


def test_write_atomic_refuses_a_nan_rather_than_writing_a_non_json_token(tmp_path):
    out = tmp_path / "x.json"
    with pytest.raises(ValueError):
        fct.write_atomic(out, {"v": float("nan")})
    assert not out.exists() and list(tmp_path.iterdir()) == []


# -- S144-T-1979: _content_version is a string or None on BOTH paths -----------

@pytest.mark.parametrize("version", [16.21, {"a": 1}, ["16.21"], True, None])
def test_a_network_content_version_that_is_not_a_string_reads_none(tmp_path, monkeypatch,
                                                                  version):
    def _get(url, **_kw):
        if url.endswith("/content-metadata.json"):
            return json.dumps({"version": version}).encode("ascii")
        return json.dumps(BASE).encode("ascii")

    monkeypatch.setattr(fct, "_http_get", _get)
    out = tmp_path / "x.json"
    assert fct.main(["--set", "18", "--out", str(out)]) == 0
    assert _strict_loads(out.read_bytes())["_content_version"] is None


def test_a_network_content_version_string_is_kept(tmp_path, monkeypatch):
    def _get(url, **_kw):
        if url.endswith("/content-metadata.json"):
            return json.dumps({"version": VERSION}).encode("ascii")
        return json.dumps(BASE).encode("ascii")

    monkeypatch.setattr(fct, "_http_get", _get)
    out = tmp_path / "x.json"
    assert fct.main(["--set", "18", "--out", str(out)]) == 0
    assert _strict_loads(out.read_bytes())["_content_version"] == VERSION


def test_a_too_deeply_nested_metadata_body_reads_none(tmp_path, monkeypatch):
    def _get(url, **_kw):
        if url.endswith("/content-metadata.json"):
            return b"[" * 200000
        return json.dumps(BASE).encode("ascii")

    monkeypatch.setattr(fct, "_http_get", _get)
    out = tmp_path / "x.json"
    assert fct.main(["--set", "18", "--out", str(out)]) == 0
    assert _strict_loads(out.read_bytes())["_content_version"] is None


# -- S144-T-1980: an unreadable local content-metadata.json reads None ---------

def test_an_unreadable_local_content_metadata_reads_none(tmp_path, monkeypatch):
    real = Path.read_bytes

    def _read_bytes(self):
        if self.name == "content-metadata.json":
            raise PermissionError(13, "denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", _read_bytes)
    rc, out = _run(tmp_path, json.dumps(BASE).encode("ascii"),
                   meta=json.dumps({"version": VERSION}).encode("ascii"))
    assert rc == 0
    assert _strict_loads(out.read_bytes())["_content_version"] is None


def test_a_deeply_nested_local_content_metadata_reads_none(tmp_path):
    rc, out = _run(tmp_path, json.dumps(BASE).encode("ascii"), meta=b"[" * 200000)
    assert rc == 0
    assert _strict_loads(out.read_bytes())["_content_version"] is None


# -- S144-T-1981: a truncated body is retried, then an OSError -----------------

class _Resp:
    def __init__(self, outcome):
        self._outcome = outcome

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        if isinstance(self._outcome, BaseException):
            raise self._outcome
        return self._outcome


@pytest.fixture
def transport(monkeypatch):
    """Script open_consented: each call pops the next outcome; sleeps recorded."""
    state = {"outcomes": [], "calls": 0, "sleeps": []}

    def _open(req, timeout):
        state["calls"] += 1
        return _Resp(state["outcomes"].pop(0))

    monkeypatch.setattr(fct, "open_consented", _open)
    monkeypatch.setattr(fct.time, "sleep", state["sleeps"].append)
    return state


@pytest.mark.parametrize("exc", [
    http.client.IncompleteRead(b"partial", 10),
    http.client.RemoteDisconnected("gone"),
    ConnectionResetError(10054, "reset"),
    TimeoutError("read timed out"),
], ids=["incomplete", "remote-disconnected", "reset", "timeout"])
def test_a_broken_read_is_retried(transport, exc):
    transport["outcomes"] = [exc, b"{}"]
    assert _REAL_HTTP_GET("https://raw.communitydragon.org/x.json", timeout=1) == b"{}"
    assert transport["calls"] == 2
    assert transport["sleeps"] == [fct.RETRY_BACKOFFS[0]]


def test_a_read_that_never_completes_is_an_oserror_naming_no_body(transport):
    transport["outcomes"] = [http.client.IncompleteRead(b"SECRETBYTES", 10)
                             for _ in range(len(fct.RETRY_BACKOFFS) + 1)]
    with pytest.raises(OSError) as info:
        _REAL_HTTP_GET("https://raw.communitydragon.org/x.json", timeout=1)
    assert transport["calls"] == len(fct.RETRY_BACKOFFS) + 1
    assert "SECRETBYTES" not in str(info.value)
    assert isinstance(info.value.__cause__, http.client.IncompleteRead)


def test_main_reports_a_truncated_payload_as_an_error_line(tmp_path, monkeypatch,
                                                            transport, capsys):
    monkeypatch.setattr(fct, "_http_get", _REAL_HTTP_GET)
    transport["outcomes"] = [http.client.IncompleteRead(b"", 10)
                             for _ in range(len(fct.RETRY_BACKOFFS) + 1)]
    out = tmp_path / "x.json"
    out.write_bytes(b'{"keep": true}\n')
    assert fct.main(["--set", "18", "--out", str(out)]) == 1
    assert out.read_bytes() == b'{"keep": true}\n'
    assert capsys.readouterr().err.startswith("fetch_cdragon_tft: ")


def test_a_truncated_metadata_hop_leaves_the_version_none(tmp_path, monkeypatch, transport):
    monkeypatch.setattr(fct, "_http_get", _REAL_HTTP_GET)
    transport["outcomes"] = [json.dumps(BASE).encode("ascii")] + [
        http.client.IncompleteRead(b"", 10) for _ in range(len(fct.RETRY_BACKOFFS) + 1)]
    out = tmp_path / "x.json"
    assert fct.main(["--set", "18", "--out", str(out)]) == 0
    assert _strict_loads(out.read_bytes())["_content_version"] is None


def test_a_non_transient_http_error_is_still_not_retried(transport):
    import urllib.error
    err = urllib.error.HTTPError("https://raw.communitydragon.org/x.json", 404,
                                 "nf", None, None)
    transport["outcomes"] = [err]
    with pytest.raises(urllib.error.HTTPError):
        _REAL_HTTP_GET("https://raw.communitydragon.org/x.json", timeout=1)
    assert transport["calls"] == 1 and transport["sleeps"] == []
