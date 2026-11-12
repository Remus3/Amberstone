"""Lane 8 true-audit of core/rank_tier_source.py (S144-T-1237..1240).

The module's contract (its docstring and fetch_rows'): the endpoint is
untrusted third-party input, fetch_rows "Never raises", every failure is
negative-cached, and "NO NON-FINITE NUMBERS" survive the parse boundary.
Four holes, each pinned here:

  S144-T-1237 - a deeply nested JSON body ("[" * N, well under the 2 MiB
    body cap) makes json.loads raise RecursionError. That is a
    RuntimeError, not the ValueError / JSONDecodeError the parse site
    caught, so it escaped _http_get_json AND fetch_rows (whose boundary is
    RankTierSourceError / OSError / ValueError) - and because it escaped,
    the failure was never negative-cached, so every bench sweep re-paid
    the fetch for all 20 cells. The same class hit _read_config on a deeply
    nested config file.
  S144-T-1238 - parse_constant only fires on the three literals NaN /
    Infinity / -Infinity. An out-of-range float literal (1e400, -1e999) is
    standard JSON grammar, parses through float() to +/-inf, and walked
    straight past the boundary the docstring says kills the class.
  S144-T-1239 - `"enabled": "false"` (a JSON string) is truthy, so the
    config the operator wrote to keep the source dark turned the live
    third-party fetch ON. Only the JSON boolean true enables it now.
  S144-T-1240 - the cache handed every caller the SAME row dicts it stored
    (list() copies the list, not the rows), so a caller mutating a returned
    row rewrote the cached rows for up to the 6 h TTL. The fix copies with
    copy.deepcopy, which recurses in Python, so a row nested past
    _MAX_ROW_DEPTH is dropped at validation (an ITERATIVE check) - otherwise
    a value nested ~1000 deep, which the C scanner accepts, would re-open the
    S144-T-1237 never-raises hole (verifier round 1 measured it).

Opener tests bind a fake to RTS's own `open_consented` name only, never
the shared urllib.request (RM-801), so nothing here touches the network.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core import rank_tier_source as RTS  # noqa: E402

_SECRET = "sk_rank_tier_SECRET_0123456789"
_ENDPOINT = f"https://agg.example.invalid/api/v1/avgs?key={_SECRET}"


@pytest.fixture(autouse=True)
def _reset_cache():
    RTS._reset_cache_for_tests()
    yield
    RTS._reset_cache_for_tests()


def _write_config(tmp_path, monkeypatch, cfg) -> Path:
    p = tmp_path / "rank_tier_source.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(RTS, "_CONFIG_PATH", p)
    return p


def _enable(tmp_path, monkeypatch) -> Path:
    return _write_config(
        tmp_path, monkeypatch,
        {"enabled": True, "endpoint": _ENDPOINT, "tier_param": "tier"})


def _rows():
    return [
        {"role": "all", "bracket": "early", "metric": "cs", "avg": 150.0},
        {"role": "all", "bracket": "mid", "metric": "kda", "avg": 2.5},
    ]


class _Resp:
    """Minimal open_consented result: status 200 and a chunked read()."""

    def __init__(self, body: bytes):
        self._body = body
        self._pos = 0
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, amt=-1):
        if amt is None or amt < 0:
            amt = len(self._body) - self._pos
        chunk = self._body[self._pos:self._pos + amt]
        self._pos += len(chunk)
        return chunk


def _bind_body(monkeypatch, body: bytes) -> list:
    """Bind RTS.open_consented to a fake serving `body`; return the call log."""
    calls: list = []

    def _fake(req, timeout=None):
        calls.append(req.full_url)
        return _Resp(body)

    assert callable(getattr(RTS, "open_consented", None)), "RTS has no open_consented"
    monkeypatch.setattr(RTS, "open_consented", _fake)
    return calls


def _deep_body(depth: int = 200_000) -> bytes:
    return b'{"data":' + b"[" * depth + b"]" * depth + b"}"


# --- S144-T-1237: deeply nested JSON -------------------------------------

def test_deep_body_is_well_under_the_byte_cap():
    # The hole is reachable: the cap does not stop this body.
    assert len(_deep_body()) < RTS._MAX_BODY_BYTES


def test_http_get_json_maps_deep_nesting_to_source_error(monkeypatch):
    _bind_body(monkeypatch, _deep_body())
    with pytest.raises(RTS.RankTierSourceError) as ei:
        RTS._http_get_json(_ENDPOINT + "&tier=iron&mode=SR")
    msg = str(ei.value)
    assert "RecursionError" in msg
    assert _SECRET not in msg
    # Not chained, like every other wrap in the seam (no credential by the
    # back door through a printed cause or context).
    assert ei.value.__cause__ is None
    assert ei.value.__context__ is None


def test_fetch_rows_never_raises_on_deep_body_and_negative_caches(
        monkeypatch, tmp_path):
    _enable(tmp_path, monkeypatch)
    calls = _bind_body(monkeypatch, _deep_body())
    assert RTS.fetch_rows("iron", "SR") is None
    assert len(calls) == 1
    # Negative-cached like any other failure: the second call is free.
    assert RTS.fetch_rows("iron", "SR") is None
    assert len(calls) == 1


def test_deeply_nested_config_file_reads_as_unconfigured(monkeypatch, tmp_path):
    p = tmp_path / "rank_tier_source.json"
    depth = 200_000
    p.write_text('{"enabled": true, "x": ' + "[" * depth + "]" * depth + "}",
                 encoding="utf-8")
    monkeypatch.setattr(RTS, "_CONFIG_PATH", p)
    calls = _bind_body(monkeypatch, b"{}")
    assert RTS._read_config() is None
    assert RTS.fetch_rows("iron", "SR") is None
    assert calls == []


# --- S144-T-1238: out-of-range float literals ----------------------------

@pytest.mark.parametrize("literal", [b"1e400", b"-1e999", b"1.5e309"])
def test_overflowing_float_literal_is_rejected_at_the_parse_boundary(
        monkeypatch, literal):
    body = (b'{"data":[{"role":"all","bracket":"early","metric":"cs","avg":'
            + literal + b"}]}")
    _bind_body(monkeypatch, body)
    with pytest.raises(RTS.RankTierSourceError) as ei:
        RTS._http_get_json(_ENDPOINT + "&tier=iron&mode=SR")
    assert "non-finite" in str(ei.value)
    assert _SECRET not in str(ei.value)


def test_overflowing_float_payload_is_fail_soft_and_negative_cached(
        monkeypatch, tmp_path):
    _enable(tmp_path, monkeypatch)
    calls = _bind_body(
        monkeypatch,
        b'{"data":[{"role":"all","bracket":"early","metric":"cs","avg":1e400}]}')
    assert RTS.fetch_rows("iron", "SR") is None
    assert RTS.fetch_rows("iron", "SR") is None
    assert len(calls) == 1


def test_finite_floats_and_ints_still_parse_exactly(monkeypatch):
    _bind_body(
        monkeypatch,
        b'{"data":[{"avg":150.25},{"avg":1e308},{"avg":-2.5e-3},{"avg":7}]}')
    data = RTS._http_get_json(_ENDPOINT + "&tier=iron&mode=SR")
    assert [r["avg"] for r in data["data"]] == [150.25, 1e308, -2.5e-3, 7]
    assert isinstance(data["data"][3]["avg"], int)


# --- S144-T-1239: only the JSON boolean true enables ----------------------

@pytest.mark.parametrize("value", ["false", "true", "0", "no", 1, 1.0, [1], {"on": 1}])
def test_non_boolean_enabled_keeps_the_source_dark(monkeypatch, tmp_path, value):
    _write_config(tmp_path, monkeypatch,
                  {"enabled": value, "endpoint": _ENDPOINT})
    calls: list = []

    def _seam(url, timeout_s=RTS._TIMEOUT_S):
        calls.append(url)
        return {"data": _rows()}

    monkeypatch.setattr(RTS, "_http_get_json", _seam)
    assert RTS.fetch_rows("iron", "SR") is None
    assert calls == []


def test_boolean_true_enables(monkeypatch, tmp_path):
    _write_config(tmp_path, monkeypatch, {"enabled": True, "endpoint": _ENDPOINT})
    monkeypatch.setattr(RTS, "_http_get_json",
                        lambda url, timeout_s=RTS._TIMEOUT_S: {"data": _rows()})
    assert RTS.fetch_rows("iron", "SR") == _rows()


# --- S144-T-1240: returned rows never alias the cache ---------------------

def test_mutating_a_fresh_result_does_not_rewrite_the_cache(monkeypatch, tmp_path):
    _enable(tmp_path, monkeypatch)
    calls: list = []

    def _seam(url, timeout_s=RTS._TIMEOUT_S):
        calls.append(url)
        return {"data": _rows()}

    monkeypatch.setattr(RTS, "_http_get_json", _seam)
    first = RTS.fetch_rows("iron", "SR")
    first[0]["avg"] = -999.0
    first[0]["extra"] = "poison"
    first.append({"metric": "kp", "avg": 1.0})
    second = RTS.fetch_rows("iron", "SR")
    assert len(calls) == 1            # served from the cache
    assert second == _rows()


def test_mutating_a_cached_result_does_not_rewrite_the_cache(monkeypatch, tmp_path):
    _enable(tmp_path, monkeypatch)
    monkeypatch.setattr(RTS, "_http_get_json",
                        lambda url, timeout_s=RTS._TIMEOUT_S: {"data": _rows()})
    RTS.fetch_rows("iron", "SR")
    hit = RTS.fetch_rows("iron", "SR")
    hit[1]["avg"] = None
    assert RTS.fetch_rows("iron", "SR") == _rows()


def test_nested_row_values_do_not_alias_the_cache(monkeypatch, tmp_path):
    _enable(tmp_path, monkeypatch)
    nested = [{"metric": "cs", "avg": 1.0, "samples": [1, 2, 3]}]
    monkeypatch.setattr(RTS, "_http_get_json",
                        lambda url, timeout_s=RTS._TIMEOUT_S: {"data": nested})
    got = RTS.fetch_rows("iron", "SR")
    got[0]["samples"].append(4)
    assert RTS.fetch_rows("iron", "SR")[0]["samples"] == [1, 2, 3]


def test_mutating_the_seam_payload_after_the_call_does_not_rewrite_the_cache(
        monkeypatch, tmp_path):
    _enable(tmp_path, monkeypatch)
    payload_rows = _rows()
    monkeypatch.setattr(RTS, "_http_get_json",
                        lambda url, timeout_s=RTS._TIMEOUT_S: {"data": payload_rows})
    RTS.fetch_rows("iron", "SR")
    payload_rows[0]["avg"] = 0.0
    assert RTS.fetch_rows("iron", "SR") == _rows()


def _deep_value(depth: int) -> str:
    return "[" * depth + "]" * depth


@pytest.mark.parametrize("depth", [1_000, 5_000])
def test_deeply_nested_row_value_never_raises_and_negative_caches(
        monkeypatch, tmp_path, depth):
    # Parses fine (the C scanner goes far deeper) but a recursive deep copy of
    # it would raise RecursionError outside fetch_rows' boundary. Verifier
    # round 1 measured exactly this against the first cut of the 1240 fix.
    _enable(tmp_path, monkeypatch)
    body = ('{"data":[{"metric":"cs","avg":1.0,"x":' + _deep_value(depth)
            + "}]}").encode("ascii")
    calls = _bind_body(monkeypatch, body)
    assert RTS.fetch_rows("iron", "SR") is None
    assert RTS.fetch_rows("iron", "SR") is None
    assert len(calls) == 1


def test_a_deep_row_is_dropped_and_the_flat_rows_kept(monkeypatch, tmp_path):
    _enable(tmp_path, monkeypatch)
    good = {"role": "all", "bracket": "early", "metric": "cs", "avg": 150.0}
    body = ('{"data":[' + json.dumps(good)
            + ',{"metric":"kda","avg":2.0,"x":' + _deep_value(1_000)
            + "}]}").encode("ascii")
    _bind_body(monkeypatch, body)
    assert RTS.fetch_rows("iron", "SR") == [good]
    assert RTS.fetch_rows("iron", "SR") == [good]       # cache hit copies too


def _nested_row(levels: int) -> dict:
    """A row dict whose total container depth is exactly `levels`."""
    value: object = 0
    for _ in range(levels - 1):
        value = [value]
    return {"metric": "cs", "avg": 1.0, "x": value}


def test_row_depth_bound_is_inclusive():
    limit = RTS._MAX_ROW_DEPTH
    assert RTS._nesting_within(_nested_row(limit), limit)
    assert not RTS._nesting_within(_nested_row(limit + 1), limit)
    assert RTS._validate_rows({"data": [_nested_row(limit)]}) == [_nested_row(limit)]
    with pytest.raises(RTS.RankTierSourceError):
        RTS._validate_rows({"data": [_nested_row(limit + 1)]})


def test_nesting_check_is_iterative():
    # Far past the recursion limit: a recursive check would raise here.
    value: object = 0
    for _ in range(sys.getrecursionlimit() * 5):
        value = {"k": value}
    assert RTS._nesting_within(value, RTS._MAX_ROW_DEPTH) is False


def test_this_file_is_ascii():
    assert Path(__file__).read_bytes().isascii()
