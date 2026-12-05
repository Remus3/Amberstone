"""S144-T-2502, S144-T-2511..2514: true-audit of dashboard/routes_tft.py.

The module's one integer coercer `_int` reads both request text (the
/api/tft/matches ?limit= value) and store values (RM-616 post-game records,
the rounds store rows). Its str branch trusted str.isdigit(), so:

- S144-T-2502: a digit-like non-decimal character (superscript two U+00B2, a
  circled one U+2460) passed isdigit() and then int() raised ValueError, so
  GET /api/tft/matches?limit=%C2%B2 answered the fixed 500 and logged a
  traceback on every request.
- S144-T-2511: a 5000-digit ASCII string raised past int's 4300-digit
  conversion limit - the same 500. A larger-than-max limit still clamps to
  MATCHES_MAX_LIMIT, as every merely large limit always did.
- S144-T-2512: Arabic-Indic and fullwidth decimal digits were read as numbers
  (?limit=<Arabic-Indic five> served 5 rows), unlike tft/tft_set.parse_set_id,
  the sibling ?set= parser, which takes ASCII digits only.
- S144-T-2513: an int or float outside the signed 64-bit range (the rounds
  store's SQLite INTEGER range; Riot game ids are far inside it) was served as
  a number - a junk record's placement 1e300 became a 301-digit placement.

And the reply writer:

- S144-T-2514: `_dumps` used json.dumps' default allow_nan=True, so a NaN or
  Infinity inside a served document (the scouting digest and the post-game
  record are served as stored; json.loads accepts the bare NaN token) went
  out as a bare NaN token - not JSON, so the browser's JSON.parse rejected
  the whole reply. Non-finite floats are now null; finite replies are
  byte-identical.

Every value here is synthetic; no Riot id, name or path.
"""
from __future__ import annotations

import json
import math

import pytest

from core import live_game_gate
from dashboard import _dispatch
from dashboard import routes_tft as rt
from tft import tft_placement as tp
from tft import tft_scouting
from tft.assets import icon_cache

INT64_MAX = 2 ** 63 - 1


def _strict_loads(body: bytes):
    def _refuse(token):
        raise ValueError(f"non-JSON constant {token}")
    return json.loads(body, parse_constant=_refuse)


class _H:
    def __init__(self, path):
        self.path = path
        self.status = None
        self.body = None
        self.ctype = None

    def _send(self, status, body, ctype, cache_control=None):
        self.status, self.body, self.ctype = status, body, ctype


def _get(path):
    h = _H(path)
    assert _dispatch.dispatch_get(h) is True, f"no GET route matched {path}"
    return h


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(rt, "ROUNDS_DB_PATH", tmp_path / "tft" / "tft_rounds.db")
    monkeypatch.setattr(rt, "EXPORTS_DIR", tmp_path / "exports")
    monkeypatch.setattr(rt, "FIXTURE_DIR", tmp_path / "fixtures")
    monkeypatch.setattr(tp, "_STORE_DIR", tmp_path / "tft_matches")
    monkeypatch.setattr(tft_scouting, "ARTIFACT_PATH", tmp_path / "tft_scouting.json")
    monkeypatch.setattr(icon_cache, "ROOT", tmp_path / "icons_root")
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", tmp_path / "health.json")
    rt._reset_for_tests()
    yield tmp_path
    rt._reset_for_tests()


# ------------------------------------------------ characterization (green at HEAD)


@pytest.mark.parametrize(("value", "expected"), [
    ("7", 7), (" 42 ", 42), ("0", 0), (5, 5), (-3, -3), (3.0, 3), (1e18, 10 ** 18),
    (str(INT64_MAX), INT64_MAX), (INT64_MAX, INT64_MAX), (-(2 ** 63), -(2 ** 63)),
    ("99999999999999999", 99999999999999999),
])
def test_int_keeps_valid_values(value, expected):
    assert rt._int(value) == expected


@pytest.mark.parametrize("value", [
    None, True, False, "", "  ", "-3", "+3", "1e3", "3.0", "abc", 2.5,
    float("nan"), float("inf"), float("-inf"), [], {}, b"7",
])
def test_int_refuses_non_integers(value):
    assert rt._int(value) is None


@pytest.mark.parametrize(("raw", "expected"), [
    (None, rt.MATCHES_DEFAULT_LIMIT), ("", rt.MATCHES_DEFAULT_LIMIT),
    ("abc", rt.MATCHES_DEFAULT_LIMIT), ("-5", rt.MATCHES_DEFAULT_LIMIT),
    ("0", 1), ("7", 7), (" 9 ", 9), ("200", 200), ("201", rt.MATCHES_MAX_LIMIT),
    ("99999999999999999999", rt.MATCHES_MAX_LIMIT),
])
def test_clamp_limit_characterization(raw, expected):
    assert rt._clamp_limit(raw) == expected


def test_dumps_finite_reply_unchanged():
    obj = {"a": 1.5, "b": [1, 2.25, None, "x"], "c": {"d": True}, "e": -0.0, "f": 1e300}
    assert rt._dumps(obj) == json.dumps(obj, ensure_ascii=True, default=str).encode("ascii")


# ------------------------------------------------ S144-T-2502 digit-like non-digits


@pytest.mark.parametrize("value", ["\u00b2", " \u00b2 ", "1\u00b2", "\u2460", "\u00b9\u00b2\u00b3"])
def test_int_superscript_and_circled_are_not_numbers_and_never_raise(value):
    assert rt._int(value) is None


def test_clamp_limit_superscript_is_default():
    assert rt._clamp_limit("\u00b2") == rt.MATCHES_DEFAULT_LIMIT


def test_matches_route_superscript_limit_is_200_not_500(env):
    h = _get("/api/tft/matches?limit=%C2%B2")
    assert h.status == 200
    body = _strict_loads(h.body)
    assert body["ok"] is True and body["count"] == 0


# ------------------------------------------------ S144-T-2511 oversized digit strings


def test_int_5000_digit_string_is_none_and_never_raises():
    assert rt._int("1" * 5000) is None


@pytest.mark.parametrize("raw", ["1" * 5000, "9" * 20, "1" * 400])
def test_clamp_limit_oversized_digits_clamp_to_max(raw):
    assert rt._clamp_limit(raw) == rt.MATCHES_MAX_LIMIT


def test_matches_route_5000_digit_limit_is_200_not_500(env):
    h = _get("/api/tft/matches?limit=" + "1" * 5000)
    assert h.status == 200
    assert _strict_loads(h.body)["ok"] is True


def test_int_string_past_int64_is_none():
    assert rt._int(str(INT64_MAX + 1)) is None


def test_int_leading_zeros_keep_the_value():
    assert rt._int("0" * 30 + "5") == 5
    assert rt._int("0" * 5000) == 0
    assert rt._int("0" * 5000 + str(INT64_MAX)) == INT64_MAX
    assert rt._clamp_limit("0" * 40 + "7") == 7


# ------------------------------------------------ S144-T-2512 non-ASCII decimal digits


@pytest.mark.parametrize("value", [
    "\u0665",                 # Arabic-Indic five
    "\u0666\u0667",           # Arabic-Indic six seven
    "\uff15",                 # fullwidth five
    "1\uff10",                # ASCII one + fullwidth zero
    "\u0967",                 # Devanagari one
])
def test_int_non_ascii_decimal_digits_are_not_numbers(value):
    assert rt._int(value) is None


def test_clamp_limit_non_ascii_digit_is_default():
    assert rt._clamp_limit("\u0665") == rt.MATCHES_DEFAULT_LIMIT
    assert rt._clamp_limit("\uff15") == rt.MATCHES_DEFAULT_LIMIT


# ------------------------------------------------ S144-T-2513 int64 range


@pytest.mark.parametrize("value", [INT64_MAX + 1, -(2 ** 63) - 1, 10 ** 30, 1e300, -1e300, 2.0 ** 63])
def test_int_outside_int64_is_none(value):
    assert rt._int(value) is None


def test_rm616_summary_junk_huge_values_are_not_numbers():
    rec = {"game_id": 10 ** 30, "queue_id": 1e300, "local_placement": 1e300,
           "set_number": 10 ** 40, "sources": []}
    row = rt._summary_from_rm616(rec)
    assert row["game_id"] is None and row["id"] is None
    assert row["queue_id"] is None
    assert row["placement"] is None and row["placement_src"] is None


def test_rm616_load_huge_game_id_reads_nothing(env):
    assert rt._rm616_load(10 ** 30) is None
    assert rt._rm616_load(str(10 ** 30)) is None


# ------------------------------------------------ S144-T-2514 strict JSON replies


def test_dumps_non_finite_floats_become_null():
    obj = {"a": float("nan"), "b": [1.0, float("inf"), {"c": float("-inf")}],
           "d": (float("nan"), 2), "e": "NaN", "f": 3}
    body = _strict_loads(rt._dumps(obj))
    assert body == {"a": None, "b": [1.0, None, {"c": None}], "d": [None, 2],
                    "e": "NaN", "f": 3}


def test_dumps_output_is_ascii_bytes():
    out = rt._dumps({"x": float("nan"), "y": "\u00e9"})
    assert isinstance(out, bytes)
    out.decode("ascii")


def test_scouting_route_nan_in_digest_is_strict_json(env):
    schema = json.dumps(tft_scouting.SCHEMA)
    (env / "tft_scouting.json").write_text(
        '{"schema": ' + schema
        + ', "updated_at": NaN, "score": Infinity, "rows": [1, -Infinity]}',
        encoding="utf-8")
    h = _get("/api/tft/scouting")
    assert h.status == 200
    body = _strict_loads(h.body)
    assert body["available"] is True
    assert body["age_s"] is None
    assert body["scouting"]["score"] is None
    assert body["scouting"]["rows"] == [1, None]
    assert body["scouting"]["schema"] == tft_scouting.SCHEMA


def test_nan_float_value_itself_is_untouched_in_source_doc():
    doc = {"a": float("nan")}
    rt._dumps(doc)
    assert math.isnan(doc["a"])
