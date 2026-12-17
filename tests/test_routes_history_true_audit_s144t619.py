"""Second true-audit pass (s144 lane 8, cycle 619) of dashboard/routes_history.py.

The first pass (tests/test_routes_history_true_audit_s144.py) pinned F1-F5.
This pass read the two query parsers against the same trust boundary the
cycle-617 party-mains pass used: a query value is bytes RC did not author.

  S144-T-2550  /api/home/summary ?mode= went through str.strip() and
               str.upper() with no ASCII test. str.upper() maps the long s
               (U+017F) onto "S", so ?mode=%C5%BFR read as the real SR tab,
               and str.strip() eats U+3000 / U+2003 / U+00A0 padding, so a
               value padded with them read as a real mode. A non-ASCII value
               is now unknown (None - the documented unfiltered ALL), and only
               ASCII whitespace is trimmed.
  S144-T-2551  /api/history ?scope= went through str.strip() the same way,
               so U+3000 + "all" was served as the whole-DB "all" scope and a
               value made only of Unicode spaces fell back to the 14d default
               as if it were absent. A non-ASCII value is now the 400
               bad_scope answer; padded ASCII still reads, and absent / empty
               still means 14d.

Characterization tests (green before the fix) pin that valid input is
unchanged. ASCII-only authored content.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from dashboard import routes_history as rh  # noqa: E402


class _Stub:
    def __init__(self, path: str) -> None:
        self.path = path
        self.responses: list[tuple[int, bytes, str]] = []

    def _send(self, code: int, body: bytes,
              ctype: str = "application/json") -> None:
        self.responses.append((code, body, ctype))


@pytest.fixture(autouse=True)
def _clear_home_cache():
    with rh._CACHE_LOCK:
        rh._CACHE.clear()
    yield
    with rh._CACHE_LOCK:
        rh._CACHE.clear()


def _history(query: str):
    h = _Stub(f"/api/history{query}")
    with mock.patch.object(rh, "_build_history",
                           side_effect=lambda s: {"scope": s}) as b:
        rh._serve_history(h)
    return h, b


# -- characterization: valid / ASCII-padded input is unchanged ------------

@pytest.mark.parametrize(("query", "expected"), [
    ("?mode=aram", "ARAM"),
    ("?mode=SR", "SR"),
    ("?mode=Arena", "ARENA"),
    ("?mode=+aram+", "ARAM"),
    ("?mode=%09sr%0A", "SR"),
    ("?mode=%20ARENA%20", "ARENA"),
])
def test_home_mode_ascii_values_still_read(query, expected):
    assert rh._parse_home_mode(f"/api/home/summary{query}") == expected


@pytest.mark.parametrize("query", [
    "", "?mode=", "?mode=tft", "?mode=garbage", "?mode=+", "?mode=S%20R",
])
def test_home_mode_absent_or_unknown_is_none(query):
    assert rh._parse_home_mode(f"/api/home/summary{query}") is None


@pytest.mark.parametrize(("query", "expected"), [
    ("?scope=all", "all"),
    ("?scope=ALL", "all"),
    ("?scope=%20Season%20", "season"),
    ("?scope=+prior_season+", "prior_season"),
    ("?scope=%0914d%0D%0A", "14d"),
    ("", "14d"),
    ("?scope=", "14d"),
    ("?scope=+", "14d"),
])
def test_history_ascii_scopes_still_read(query, expected):
    h, b = _history(query)
    b.assert_called_once_with(expected)
    assert h.responses[0][0] == 200


# -- S144-T-2550: a non-ASCII ?mode= is never read as a real tab ------------

@pytest.mark.parametrize("raw", [
    "%C5%BFR",          # U+017F long s + "R", upper-cased, is "SR"
    "%C5%BFr",
    "%E3%80%80SR",      # U+3000 ideographic space padding
    "aram%E2%80%83",    # U+2003 em space padding
    "%C2%A0arena%C2%A0",  # U+00A0 no-break space padding
    "SR%C2%85",         # U+0085 next line (str.strip() eats it)
    "%1FSR",            # U+001F: ASCII, but a separator, not padding
])
def test_home_mode_non_ascii_is_unknown(raw):
    assert rh._parse_home_mode(f"/api/home/summary?mode={raw}") is None


def test_home_route_long_s_mode_builds_the_unfiltered_view():
    h = _Stub("/api/home/summary?mode=%C5%BFR")
    with mock.patch.object(rh, "_build_home_summary",
                           return_value={"ok": 1}) as b:
        rh._serve_home_summary(h)
    b.assert_called_once_with(None)
    assert list(rh._CACHE) == [None]
    assert h.responses[0][0] == 200


# -- S144-T-2551: a non-ASCII ?scope= is a 400, never a real scope ----------

@pytest.mark.parametrize("raw", [
    "%E3%80%80all",          # U+3000 padding around a real scope
    "season%E2%80%83",       # U+2003
    "%C2%A0prior_season",    # U+00A0
    "14d%C2%85",             # U+0085
    "%E3%80%80",             # only a Unicode space: not "absent"
    "%C2%A0%C2%A0",
])
def test_history_non_ascii_scope_is_a_400_without_building(raw):
    h = _Stub(f"/api/history?scope={raw}")
    with mock.patch.object(rh, "_build_history") as b:
        rh._serve_history(h)
    b.assert_not_called()
    assert len(h.responses) == 1
    code, body, ctype = h.responses[0]
    assert code == 400
    assert ctype == "application/json"
    assert json.loads(body) == {"error": "bad_scope"}


def test_history_ascii_control_padding_is_not_trimmed():
    # Only ASCII whitespace is padding; an information separator (U+001F,
    # which str.strip() also ate) is junk, so the value is a 400.
    h = _Stub("/api/history?scope=%1Fall")
    with mock.patch.object(rh, "_build_history") as b:
        rh._serve_history(h)
    b.assert_not_called()
    assert h.responses[0][0] == 400
