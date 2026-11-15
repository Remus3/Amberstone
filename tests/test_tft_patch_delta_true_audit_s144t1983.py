"""S144-T-1983..1987: scripts/tft_patch_delta.py survives a malformed or
refused CommunityDragon read, and never caches a payload it cannot parse.

The delta CLI reads two 24 MB JSON documents RC did not author. Measured
before the fix (probe under _scratch/, cycle s144t515):
- a payload nested past the parser's depth (network, local --old-source, or
  the content-metadata hop) escaped `main` as a RecursionError traceback;
- a wiki-consent refusal (lib.wiki_consent.WikiFetchRefused, a RuntimeError)
  on the payload GET or on the metadata hop escaped `main` as a traceback,
  where scripts/fetch_cdragon_tft.py reads a refused metadata hop as version
  None and a refused payload as one error line;
- a numbered directory's body was written to the cache BEFORE it was parsed,
  so a non-JSON, non-UTF-8, too-deep or non-object body was cached and every
  later run of that directory failed (or reported "mutator not in payload")
  forever, because a cached numbered directory is never re-fetched;
- a deep-but-parseable value in a compared field recursed in `_value` past
  the interpreter limit, so `diff_set` - documented "never raises" - raised;
- a non-string apiName was str()'d into a junk key ("5", "{'a': 1}") that
  read as an added / removed unit.

No network: `fct._http_get` is stubbed in every test.
"""
from __future__ import annotations

import json

import pytest

import scripts.fetch_cdragon_tft as fct
import scripts.tft_patch_delta as tpd
from lib.wiki_consent import WikiFetchRefused
from tests.test_tft_patch_delta import _pair

DEEP = b"[" * 200000


def _nested(depth: int):
    v = 1.0
    for _ in range(depth):
        v = [v]
    return v


def _stub(monkeypatch, *, payload=None, meta=None):
    """Stub the GET: `payload` / `meta` are bytes, an exception instance to
    raise, or a callable(url) returning bytes. Returns the url call log."""
    old, new = _pair()
    calls = []

    def _answer(spec, url, default):
        if spec is None:
            return default
        if isinstance(spec, BaseException):
            raise spec
        return spec(url) if callable(spec) else spec

    def _get(url, **_k):
        calls.append(url)
        if url.endswith("content-metadata.json"):
            return _answer(meta, url, json.dumps({"version": "16.21.1+b"}).encode("ascii"))
        good = json.dumps(old if "/16.20/" in url else new).encode("ascii")
        return _answer(payload, url, good)

    monkeypatch.setattr(fct, "_http_get", _get)
    return calls


def _good_payload(url):
    old, new = _pair()
    return json.dumps(old if "/16.20/" in url else new).encode("ascii")


def _run(tmp_path, *argv):
    out = tmp_path / "delta.json"
    rc = tpd.main([*argv, "--cache-dir", str(tmp_path / "cache"), "--out", str(out)])
    return rc, out


# --- S144-T-1983: a payload nested past the parser depth --------------------

def test_deep_network_payload_is_one_error_line_and_exit_1(tmp_path, monkeypatch, capsys):
    _stub(monkeypatch, payload=DEEP)
    rc, out = _run(tmp_path, "16.20", "16.21")
    assert rc == 1
    assert not out.exists()
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("tft_patch_delta: ")
    assert "nested too deeply" in err[0]
    assert tpd.patch_url("16.20") in err[0]  # the error names the payload that failed


def test_deep_local_source_is_one_error_line_and_exit_1(tmp_path, monkeypatch, capsys):
    _stub(monkeypatch, payload=AssertionError("network used"))
    deep = tmp_path / "deep_en_us.json"
    deep.write_bytes(DEEP)
    good = tmp_path / "new" / "en_us.json"
    good.parent.mkdir()
    good.write_bytes(json.dumps(_pair()[1]).encode("ascii"))
    out = tmp_path / "delta.json"
    rc = tpd.main(["16.20", "16.21", "--old-source", str(deep), "--new-source", str(good),
                   "--out", str(out)])
    assert rc == 1
    assert not out.exists()
    err = capsys.readouterr().err
    assert "nested too deeply" in err and "deep_en_us.json" in err


def test_bad_local_source_error_names_the_file(tmp_path, monkeypatch, capsys):
    _stub(monkeypatch, payload=AssertionError("network used"))
    bad = tmp_path / "broken_en_us.json"
    bad.write_bytes(b"<html>")
    good = tmp_path / "good.json"
    good.write_bytes(json.dumps(_pair()[1]).encode("ascii"))
    rc = tpd.main(["16.20", "16.21", "--old-source", str(bad), "--new-source", str(good),
                   "--out", str(tmp_path / "d.json")])
    assert rc == 1
    assert "broken_en_us.json" in capsys.readouterr().err


def test_deep_network_metadata_reads_version_none(tmp_path, monkeypatch):
    _stub(monkeypatch, meta=DEEP)
    rc, out = _run(tmp_path, "16.20", "16.21")
    assert rc == 0
    d = json.loads(out.read_bytes())
    assert d["_old"]["content_version"] is None
    assert d["_new"]["content_version"] is None


# --- S144-T-1984: a wiki-consent refusal ------------------------------------

def test_refused_metadata_hop_reads_version_none(tmp_path, monkeypatch):
    _stub(monkeypatch, meta=WikiFetchRefused("redirect into the wiki host"))
    rc, out = _run(tmp_path, "16.20", "latest")
    assert rc == 0
    d = json.loads(out.read_bytes())
    assert d["_old"]["content_version"] is None
    assert d["_new"]["content_version"] is None
    assert d["units"]  # the delta itself still ran


def test_refused_payload_get_is_one_error_line_and_exit_1(tmp_path, monkeypatch, capsys):
    _stub(monkeypatch, payload=WikiFetchRefused("redirect into the wiki host"))
    rc, out = _run(tmp_path, "latest", "pbe")
    assert rc == 1
    assert not out.exists()
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("tft_patch_delta: ")


# --- S144-T-1985: the cache never keeps a payload it cannot parse -----------

@pytest.mark.parametrize("body", [b"<html>502</html>", b"\xff\xfe{}", DEEP],
                         ids=["not-json", "not-utf8", "too-deep"])
def test_unparseable_body_is_not_cached_and_the_next_run_recovers(tmp_path, monkeypatch, body):
    _stub(monkeypatch, payload=body)
    rc, _ = _run(tmp_path, "16.20", "16.21")
    assert rc == 1
    assert not (tmp_path / "cache" / "16.20" / "en_us.json").exists()
    assert not (tmp_path / "cache" / "16.20" / "content-metadata.json").exists()
    _stub(monkeypatch, payload=_good_payload)
    rc, out = _run(tmp_path, "16.20", "16.21")
    assert rc == 0
    assert json.loads(out.read_bytes())["units"]


def test_non_object_body_is_not_cached(tmp_path, monkeypatch):
    _stub(monkeypatch, payload=b"null")
    rc, _ = _run(tmp_path, "16.20", "16.21")
    assert rc == 2  # the reasoned empty delta, as before
    assert not (tmp_path / "cache" / "16.20" / "en_us.json").exists()


@pytest.mark.parametrize("poison", [b"<html>", b"\xff", DEEP, b"null", b"[1, 2]"],
                         ids=["not-json", "not-utf8", "too-deep", "null", "list"])
def test_an_already_poisoned_cache_is_refetched_and_repaired(tmp_path, monkeypatch, poison):
    cached = tmp_path / "cache" / "16.20" / "en_us.json"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(poison)
    calls = _stub(monkeypatch, payload=_good_payload)
    rc, out = _run(tmp_path, "16.20", "16.21")
    assert rc == 0
    assert tpd.patch_url("16.20") in calls  # the bad cache was a miss
    assert json.loads(out.read_bytes())["units"]
    assert isinstance(json.loads(cached.read_bytes()), dict)  # repaired on disk


def test_a_good_cache_is_still_a_hit(tmp_path, monkeypatch):
    _stub(monkeypatch, payload=_good_payload)
    assert _run(tmp_path, "16.20", "16.21")[0] == 0
    calls = _stub(monkeypatch, payload=_good_payload)
    assert _run(tmp_path, "16.20", "16.21")[0] == 0
    assert tpd.patch_url("16.20") not in calls


@pytest.mark.parametrize("meta", [b"<html>", b"\xff", DEEP, b'{"version": 7}', b"[]"],
                         ids=["not-json", "not-utf8", "too-deep", "not-a-string", "list"])
def test_metadata_without_a_version_string_is_not_cached(tmp_path, monkeypatch, meta):
    _stub(monkeypatch, meta=meta)
    rc, out = _run(tmp_path, "16.20", "16.21")
    assert rc == 0
    assert json.loads(out.read_bytes())["_old"]["content_version"] is None
    assert (tmp_path / "cache" / "16.20" / "en_us.json").is_file()
    assert not (tmp_path / "cache" / "16.20" / "content-metadata.json").exists()


# --- S144-T-1986: a value nested past the delta's depth bound ---------------

@pytest.mark.parametrize("which", ["bound+1", "3000"])
def test_a_deep_compared_value_is_a_malformed_payload_never_a_raise(which):
    depth = tpd._MAX_VALUE_DEPTH + 1 if which == "bound+1" else 3000
    old, new = _pair()
    old["setData"][1]["champions"][0]["stats"]["hp"] = _nested(depth)
    d = tpd.diff_set(old, new)
    assert d["reason"] == "malformed payload: ValueError"
    json.dumps(d, allow_nan=False)


def test_a_value_at_the_depth_bound_is_still_diffed():
    old, new = _pair()
    old["setData"][1]["champions"][0]["stats"]["hp"] = _nested(tpd._MAX_VALUE_DEPTH)
    d = tpd.diff_set(old, new)
    assert d["reason"] is None
    assert "hp" in d["units"]["DA_18_Alune"]["stats"]


def test_game_shaped_list_values_are_unaffected():
    old, new = _pair()
    new["setData"][1]["traits"][0]["effects"][0]["variables"]["Flat"] = [10, 20, 30]
    d = tpd.diff_set(old, new)
    assert d["reason"] is None
    bp = d["traits"]["DA_18_Elderwood"]["breakpoints"][0]
    assert bp["variables"]["Flat"] == {"old": 10, "new": [10, 20, 30]}


def test_cli_deep_value_writes_the_reasoned_delta_and_exits_2(tmp_path, monkeypatch):
    old, new = _pair()
    new["setData"][1]["champions"][1]["stats"]["hp"] = _nested(3000)
    src_old, src_new = tmp_path / "o.json", tmp_path / "n.json"
    src_old.write_bytes(json.dumps(old).encode("ascii"))
    src_new.write_bytes(json.dumps(new).encode("ascii"))
    _stub(monkeypatch, payload=AssertionError("network used"))
    out = tmp_path / "d.json"
    rc = tpd.main(["16.20", "16.21", "--old-source", str(src_old), "--new-source", str(src_new),
                   "--out", str(out)])
    assert rc == 2
    assert json.loads(out.read_bytes())["reason"] == "malformed payload: ValueError"


# --- S144-T-1987: an apiName must be a string -------------------------------

@pytest.mark.parametrize("api", [5, 5.5, True, {"a": 1}, ["DA_18_Kobuko"]])
def test_a_non_string_api_name_is_not_a_key(api):
    old, new = _pair()
    row = new["setData"][1]
    row["champions"].append({"apiName": api, "cost": 2, "traits": ["Fae"], "stats": {"hp": 1}})
    row["traits"].append({"apiName": api, "effects": [{"minUnits": 2, "variables": {"X": 1}}]})
    d = tpd.diff_set(old, new)
    assert d["reason"] is None
    assert d["added"]["units"] == []
    assert d["added"]["traits"] == []
    every = set(d["units"]) | set(d["traits"]) | {
        a for v in (*d["added"].values(), *d["removed"].values()) for a in v}
    assert not every & {"5", "5.5", "True", "{'a': 1}", "['DA_18_Kobuko']"}


def test_a_unit_whose_api_name_turns_into_a_number_reads_removed():
    old, new = _pair()
    new["setData"][1]["champions"][2]["apiName"] = 5
    d = tpd.diff_set(old, new)
    assert d["removed"]["units"] == ["DA_18_Kobuko"]
    assert d["added"]["units"] == []
