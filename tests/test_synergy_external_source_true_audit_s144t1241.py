"""Lane 8 true-audit of core/synergy_external_source.py (S144-T-1241, 1243-1246).

The module's contract (its docstring and fetch_rows'): the CN endpoint is
untrusted third-party input, "Fail-soft: any failure returns None", every
failure is negative-cached, and non-finite numbers die at the parse
boundary. Each hole is pinned here:

  S144-T-1241 - a deeply nested JSON body ("[" * N, far under the 4 MiB
    cap) makes json.loads raise RecursionError, a RuntimeError the parse
    site (JSONDecodeError / ValueError) did not catch, so it escaped
    _http_get_json AND fetch_rows (whose loop catches SynergyError only) and
    was never negative-cached. And parse_constant only sees NaN / Infinity
    / -Infinity: an out-of-range literal (1e400) is standard JSON grammar
    and float() makes it inf, past the guard.
  S144-T-1243 - an integer literal too large for a float (10**400) parses
    to a Python int; math.isfinite() on it raises OverflowError inside
    _validate_rows, which escaped fetch_rows the same way. In a secondary
    field (itemp1) it reached the consumer, whose float() overflows.
  S144-T-1244 - the cache handed every caller the SAME row dicts it stored
    (list() copies the list, not the rows), so a caller editing a returned
    row rewrote the cache for up to the 6 h TTL. The fix deep-copies, which
    recurses in Python (measured: a 500-deep value already raises
    RecursionError), so a row nested past _MAX_ROW_DEPTH is dropped at
    validation by an ITERATIVE check.
  S144-T-1245 - fetch_rows validated lanes by set membership only, so an
    unhashable lane (a list) raised TypeError, and `tier` was not validated
    at all: True, "200&lane1=top" (query injection), [200] (unhashable
    cache key -> TypeError) and 0 / -1 all went out or blew up.
  S144-T-1246 - the envelope success check `code in (0, "0")` accepted the
    JSON boolean false (False == 0) and 0.0 as success.

Opener tests bind a fake to S's own `open_consented` name only, never the
shared urllib.request (RM-801), so nothing here touches the network.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core import synergy_external_source as S  # noqa: E402

# tests/test_synergy_external_source.py replaces S._http_get_json and does
# not restore it, so the genuine seam is captured at import and reinstalled
# per test (the redirect-refusal test pattern).
_REAL_HTTP_GET_JSON = S._http_get_json


def _row(**over):
    row = {
        "championid1": "498", "championid2": "497",
        "doublewinrate": 0.56, "iwinrate1": 0.5, "iwinrate2": 0.5,
        "itemp1": "4.42%", "irank": 1, "lane1": "bottom", "lane2": "support",
    }
    row.update(over)
    return row


def _envelope(rows, code=0):
    return {"code": code, "message": "success", "data": rows}


def _body(rows, code=0) -> bytes:
    return json.dumps(_envelope(rows, code)).encode("ascii")


class _Resp:
    """Minimal open_consented result: status 200 and a bounded read()."""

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


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    S._reset_cache_for_tests()
    clock = [1000.0]
    monkeypatch.setattr(S, "_http_get_json", _REAL_HTTP_GET_JSON)
    monkeypatch.setattr(S, "_clock", lambda: clock[0])
    monkeypatch.setattr(
        S, "_utcnow", lambda: datetime(2026, 6, 2, tzinfo=timezone.utc))
    yield clock
    S._reset_cache_for_tests()


def _bind_body(monkeypatch, body: bytes) -> list:
    """Bind S.open_consented to a fake serving `body`; return the call log."""
    calls: list = []

    def _fake(req, timeout=None):
        calls.append(req.full_url)
        return _Resp(body)

    assert callable(getattr(S, "open_consented", None)), "S has no open_consented"
    monkeypatch.setattr(S, "open_consented", _fake)
    return calls


def _bad_number_body(literal: str, field: str = "iwinrate1") -> bytes:
    """An otherwise valid envelope whose one row carries `literal` raw."""
    text = _body([_row(**{field: "__X__"})]).decode("ascii")
    return text.replace('"__X__"', literal).encode("ascii")


# ---------------------------------------------------------------- S144-T-1241

def test_deep_body_is_a_synergy_error_not_recursion_error(monkeypatch):
    _bind_body(monkeypatch, b"[" * 200000)
    with pytest.raises(S.SynergyError):
        S._http_get_json("https://x.invalid/a")


def test_deep_body_fetch_rows_is_none_and_negative_cached(monkeypatch):
    calls = _bind_body(monkeypatch, b"[" * 200000)
    assert S.fetch_rows("bottom", "support") is None
    first = len(calls)
    assert first >= 1
    # The failure is remembered: a second call inside the negative TTL makes
    # no request at all.
    assert S.fetch_rows("bottom", "support") is None
    assert len(calls) == first


@pytest.mark.parametrize("literal", ["1e400", "-1e999", "1E+400"])
def test_out_of_range_float_literal_rejected_at_parse(monkeypatch, literal):
    _bind_body(monkeypatch, _bad_number_body(literal))
    with pytest.raises(S.SynergyError):
        S._http_get_json("https://x.invalid/a")


def test_out_of_range_float_never_served(monkeypatch):
    _bind_body(monkeypatch, _bad_number_body("1e400"))
    assert S.fetch_rows("bottom", "support") is None


def test_ordinary_floats_and_ints_still_parse(monkeypatch):
    _bind_body(monkeypatch, _body([_row(doublewinrate=0.5653, irank=7)]))
    data = S._http_get_json("https://x.invalid/a")
    row = data["data"][0]
    assert row["doublewinrate"] == 0.5653
    assert row["irank"] == 7 and type(row["irank"]) is int


# ---------------------------------------------------------------- S144-T-1243

def test_huge_int_rate_never_raises_out_of_fetch_rows(monkeypatch):
    calls = _bind_body(monkeypatch, _bad_number_body("1" + "0" * 400,
                                                     "doublewinrate"))
    assert S.fetch_rows("bottom", "support") is None
    first = len(calls)
    assert S.fetch_rows("bottom", "support") is None
    assert len(calls) == first          # negative-cached, not re-fetched


def test_huge_int_secondary_field_rejected_at_parse(monkeypatch):
    # itemp1 is never checked by _validate_rows; the consumer float()s it.
    _bind_body(monkeypatch, _bad_number_body("-" + "9" * 400, "itemp1"))
    with pytest.raises(S.SynergyError):
        S._http_get_json("https://x.invalid/a")


def test_validate_rows_skips_huge_int_rate_from_caller_envelope():
    # A caller-supplied envelope skips the parse boundary entirely.
    env = _envelope([_row(doublewinrate=10 ** 400)])
    with pytest.raises(S.SynergyError):
        S._validate_rows(env)
    env = _envelope([_row(doublewinrate=10 ** 400), _row(doublewinrate=1)])
    assert [r["doublewinrate"] for r in S._validate_rows(env)] == [1]


def test_validate_rows_non_dict_envelope_is_synergy_error():
    for raw in (None, [], "x", 3):
        with pytest.raises(S.SynergyError):
            S._validate_rows(raw)


# ---------------------------------------------------------------- S144-T-1244

def test_returned_rows_do_not_alias_the_cache(monkeypatch):
    _bind_body(monkeypatch, _body([_row()]))
    first = S.fetch_rows("bottom", "support")
    assert first and first[0]["doublewinrate"] == 0.56
    first[0]["doublewinrate"] = 0.99
    first[0]["extra"] = {"k": [1]}
    second = S.fetch_rows("bottom", "support")      # served from the cache
    assert second[0]["doublewinrate"] == 0.56
    assert "extra" not in second[0]
    second[0]["championid1"] = "1"
    assert S.fetch_rows("bottom", "support")[0]["championid1"] == "498"


def test_first_fetch_result_does_not_alias_the_stored_rows(monkeypatch):
    _bind_body(monkeypatch, _body([_row(nested={"a": [1, 2]})]))
    first = S.fetch_rows("bottom", "support")
    first[0]["nested"]["a"].append(3)
    assert S.fetch_rows("bottom", "support")[0]["nested"] == {"a": [1, 2]}


def _nest(depth: int):
    """A value whose container nesting is exactly `depth` (a list chain)."""
    value: object = 0
    for _ in range(depth):
        value = [value]
    return value


def test_row_nested_deeper_than_bound_is_dropped(monkeypatch):
    deep = _row(junk=_nest(600))         # deepcopy measured to fail at 500
    ok = _row(championid1="22")
    _bind_body(monkeypatch, json.dumps(_envelope([deep, ok])).encode("ascii"))
    rows = S.fetch_rows("bottom", "support")
    assert rows is not None
    assert [r["championid1"] for r in rows] == ["22"]


def test_only_deep_rows_is_none_not_recursion_error(monkeypatch):
    deep = _row(junk=_nest(600))
    calls = _bind_body(monkeypatch,
                       json.dumps(_envelope([deep])).encode("ascii"))
    assert S.fetch_rows("bottom", "support") is None
    first = len(calls)
    assert S.fetch_rows("bottom", "support") is None
    assert len(calls) == first


def test_depth_bound_is_exact():
    limit = S._MAX_ROW_DEPTH
    # The row dict is depth 1, so a value nested limit - 1 deep is depth limit.
    kept = _row(junk=_nest(limit - 1))
    dropped = _row(junk=_nest(limit))
    out = S._validate_rows(_envelope([kept, dropped]))
    assert len(out) == 1 and out[0] is kept


# ---------------------------------------------------------------- S144-T-1245

@pytest.mark.parametrize("lanes", [
    (["bottom"], "support"),
    ("bottom", {"support": 1}),
    (None, "support"),
    ("bottom", b"support"),
])
def test_bad_lane_types_are_none_without_a_request(monkeypatch, lanes):
    calls = _bind_body(monkeypatch, _body([_row()]))
    assert S.fetch_rows(*lanes) is None
    assert calls == []


@pytest.mark.parametrize("tier", [
    True, False, "200", "200&lane1=top", [200], 0, -1, 2.0, None,
])
def test_bad_tier_is_none_without_a_request(monkeypatch, tier):
    calls = _bind_body(monkeypatch, _body([_row()]))
    assert S.fetch_rows("bottom", "support", tier=tier) is None
    assert calls == []


def test_good_tier_still_fetches(monkeypatch):
    calls = _bind_body(monkeypatch, _body([_row()]))
    rows = S.fetch_rows("bottom", "support", tier=200)
    assert rows and len(calls) == 1
    assert "&tier=200&" in calls[0]


# ---------------------------------------------------------------- S144-T-1246

@pytest.mark.parametrize("code", [False, 0.0, None, 1, "1", "", [0]])
def test_non_success_codes_rejected(code):
    with pytest.raises(S.SynergyError):
        S._validate_rows(_envelope([_row()], code=code))


@pytest.mark.parametrize("code", [0, "0"])
def test_success_codes_accepted(code):
    assert len(S._validate_rows(_envelope([_row()], code=code))) == 1
