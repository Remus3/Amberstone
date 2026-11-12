# arch: s144 true-audit tests for the shared client-JSON flag parser | section=test | frozen=no
"""s144 true-audit (cycle 364): dashboard/_json_flags.py.

`coerce_json_flag` is the one rule six live :8888 routes use to read a
boolean flag out of a client-supplied JSON body (RM-296d, RM-414). Its
contract: absent -> the caller's default, a real bool as-is, a string by a
token table, 0 / 1, and anything else AMBIGUOUS (None, which the caller
answers with HTTP 400 and NO side effect).

Two defects, each pinned here by a test that was red on the old file:

S144-T-1150. The token was normalised with bare `str.strip()`, which strips
every Unicode whitespace code point and the ASCII control separators
U+001C..U+001F, not just the spaces and tabs a client pads a value with. A
body `{"disabled": "\\u3000true"}` (ideographic space), `"\\xa0off"`
(no-break space), `"\\u2028on"` (line separator), `"\\x85no"` (NEL) or
`"\\x1cyes\\x1f"` read as a confident flag and ACTED (persisted the coach
kill-switch, deleted a saved pick, pushed or skipped a rune page). The module's
own rule is that a value the server cannot read is not consent to act, so
such a value is now AMBIGUOUS; only ASCII whitespace is trimmed, and a
non-ASCII token is never looked up.

S144-T-1151. `first_ambiguous_flag(payload, "clear")` iterated the bare
string one character at a time, checked keys "c", "l", "e", "a", "r", found
none of them, and reported NO ambiguous flag for `{"clear": "maybe"}` - the
400 a route relies on silently never fired. A bare str (or bytes) `keys` is
now ONE key.

Everything else is characterised so the rewrite cannot drift: the token
tables, ASCII padding, case, 0 / 1 numerics, NaN / inf / 2 / -1, null, list,
dict, a non-dict payload, the default pass-through and the 400 body.
"""
from __future__ import annotations

import json
import math

import pytest

from dashboard import _json_flags as mod

_ABSENT = object()


def _read(value, default=None):
    payload = {} if value is _ABSENT else {"k": value}
    return mod.coerce_json_flag(payload, "k", default)


# ---------------------------------------------------------------------------
# Characterisation - behaviour that must not move.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("token", sorted(mod.TRUE_TOKENS))
def test_every_true_token_reads_on(token):
    assert _read(token) is True


@pytest.mark.parametrize("token", sorted(mod.FALSE_TOKENS))
def test_every_false_token_reads_off(token):
    assert _read(token) is False


def test_token_tables_are_disjoint_and_ascii():
    assert not (mod.TRUE_TOKENS & mod.FALSE_TOKENS)
    for token in mod.TRUE_TOKENS | mod.FALSE_TOKENS:
        assert token.isascii()
        assert token == token.strip().lower()


@pytest.mark.parametrize("value, expected", [
    (" TRUE ", True), ("\tOff\n", False), ("\r\nYes\r\n", True),
    ("\fno\v", False), ("   ", False), ("\t", False), ("On", True),
])
def test_ascii_padding_and_case_still_read(value, expected):
    assert _read(value) is expected


@pytest.mark.parametrize("value, expected", [
    (True, True), (False, False), (1, True), (0, False),
    (1.0, True), (0.0, False), (-0.0, False),
])
def test_bools_and_unit_numbers(value, expected):
    assert _read(value) is expected


@pytest.mark.parametrize("value", [
    None, 2, -1, 0.5, math.nan, math.inf, -math.inf, 10 ** 400,
    "maybe", "tru", "truee", "t", "f", "\x00true", "true\x00",
    [], [True], {}, {"k": True},
])
def test_ambiguous_values_are_none(value):
    assert _read(value, default=True) is None
    assert _read(value, default=False) is None


@pytest.mark.parametrize("default", [True, False])
def test_absent_key_and_non_dict_payload_return_default(default):
    assert _read(_ABSENT, default) is default
    for payload in (None, [], "k", 0, [("k", "true")]):
        assert mod.coerce_json_flag(payload, "k", default) is default


def test_present_key_beats_default():
    assert mod.coerce_json_flag({"k": "false"}, "k", True) is False
    assert mod.coerce_json_flag({"k": "true"}, "k", False) is True


def test_first_ambiguous_flag_names_first_bad_key_in_order():
    payload = {"a": True, "b": "maybe", "c": None}
    assert mod.first_ambiguous_flag(payload, ("a", "b", "c")) == "b"
    assert mod.first_ambiguous_flag(payload, ["c", "b"]) == "c"
    assert mod.first_ambiguous_flag(payload, ("a", "zz")) is None
    assert mod.first_ambiguous_flag(payload, ()) is None
    assert mod.first_ambiguous_flag(None, ("a",)) is None


def test_bad_flag_body_shape():
    assert json.loads(mod.bad_flag_body("clear")) == {
        "error": "bad_flag", "field": "clear"}
    assert json.loads(mod.bad_flag_body("push_runes", "bad_push_flag")) == {
        "error": "bad_push_flag", "field": "push_runes"}
    assert mod.bad_flag_body("x").isascii()


# ---------------------------------------------------------------------------
# S144-T-1150 - only ASCII whitespace is trimmed; a non-ASCII token is never
# a confident flag.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value", [
    "\u3000true",          # ideographic space
    "\xa0off",             # no-break space
    "\u2028on",            # line separator
    "\u2029yes",           # paragraph separator
    "\x85no",              # NEL
    "\u200aFALSE",         # hair space
    "\u202f1",             # narrow no-break space
    "\u1680 0",            # ogham space mark
    "\x1cyes\x1f",         # ASCII information separators (str.isspace)
    "true\x1d",
    "\x1e",
    "\u3000",              # nothing but non-ASCII space: not the "" token
])
def test_non_ascii_or_control_whitespace_is_ambiguous(value):
    assert _read(value, default=True) is None
    assert _read(value, default=False) is None


def test_non_ascii_whitespace_is_named_by_first_ambiguous_flag():
    payload = {"push_runes": True, "push_items": "\u3000false"}
    assert mod.first_ambiguous_flag(
        payload, ("push_runes", "push_items")) == "push_items"


@pytest.mark.parametrize("value", [
    "\u212a",              # KELVIN SIGN lowercases to ASCII "k"
    "TRU\u0395",           # Greek capital epsilon, a look-alike E
    "\uff54\uff52\uff55\uff45",  # fullwidth "true"
    "o\u0301n",            # combining acute inside a token
])
def test_non_ascii_lookalikes_are_ambiguous(value):
    assert _read(value, default=True) is None


def test_non_ascii_letter_that_lowercases_to_ascii_is_never_a_token(
        monkeypatch):
    # KELVIN SIGN U+212A lowercases to the ASCII letter "k". No token holds a
    # "k" today, so pin the guard with a token that does ("ok"): the ASCII
    # spelling reads, the Kelvin spelling must not.
    monkeypatch.setattr(mod, "TRUE_TOKENS", mod.TRUE_TOKENS | {"ok"})
    assert _read("OK") is True
    assert _read("O\u212a") is None
    assert _read("o\u212a") is None


# ---------------------------------------------------------------------------
# S144-T-1151 - a bare string `keys` is ONE key, not its characters.
# ---------------------------------------------------------------------------

def test_first_ambiguous_flag_bare_str_keys_is_one_key():
    assert mod.first_ambiguous_flag({"clear": "maybe"}, "clear") == "clear"
    assert mod.first_ambiguous_flag({"clear": None}, "clear") == "clear"
    assert mod.first_ambiguous_flag({"clear": "true"}, "clear") is None
    assert mod.first_ambiguous_flag({}, "clear") is None


def test_first_ambiguous_flag_bare_str_never_reads_single_chars():
    # Old behaviour: "ab" iterated as "a", "b" and named key "a".
    assert mod.first_ambiguous_flag({"a": "maybe"}, "ab") is None
    assert mod.first_ambiguous_flag({"ab": "maybe"}, "ab") == "ab"


def test_first_ambiguous_flag_accepts_a_generator():
    keys = (k for k in ("x", "y"))
    assert mod.first_ambiguous_flag({"y": 2}, keys) == "y"
