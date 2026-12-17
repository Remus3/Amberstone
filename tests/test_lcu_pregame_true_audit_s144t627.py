"""s144 true-audit cycle 627 - lcu/lcu_pregame.py, second pass.

Three findings, each measured on HEAD by calling the real function:

  1. S144-T-2571. `_phase_or_none` (the live phase predicate of
     lcu/snapshot_shape.py) trimmed with `str.strip()` and `strip('"')`.
     `strip()` also trims VT, FF, the separators U+001C..U+001F, NEL and
     NBSP, none of which is JSON whitespace, and `strip('"')` drops ANY
     number of quotes from either end, balanced or not. So a truncated
     quoted body (`"ChampSel`), an unbalanced or doubled quote and a
     control-padded body all read as a live phase - the "truncated
     object" class the docstring says is refused.
  2. S144-T-2572. Ids had no upper bound. `_valid_id` passed any positive
     int, so an id past int32 reached the LCU path, and an id past
     Python's 4300-digit str limit raised ValueError out of the path
     f-string: `pick_champion`, `bench_swap_fast` and
     `get_champion_icon_bytes` RAISED where their contract is False / None
     with no request. `_as_int` had the same hole, and its str coercion
     read "1_0" as 10, "+5" as 5, non-ASCII digits and NBSP padding as
     ids, and bytes as ids - against its "junk strings coerce to 0".
  3. S144-T-2573. The refused-id warnings logged the caller's value with
     an unbounded %r: one refused 5000-character string wrote a
     5000-character log line, and for an int past the str limit the
     repr itself raised inside logging ("--- Logging error ---").
"""
from __future__ import annotations

import contextlib
import logging
import sys
from pathlib import Path
from unittest import mock

import pytest

_PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(_PROJECT_ROOT))

import lcu.lcu_pregame as pg  # noqa: E402
from lcu.lcu_pregame import LcuPregame  # noqa: E402
from tests._module_view import bind_urlopen  # noqa: E402

_HUGE = 10 ** 5000  # past Python's 4300-digit int -> str limit
_INT32_MAX = 2 ** 31 - 1
_LINE_MAX = 400  # a bounded refusal line is well under this
_ANNIE_INTENT = 266


class _Stub(LcuPregame):
    """The mixin needs `_port`, `_auth` and `_request`; nothing else."""

    def __init__(self, result=None):
        self._port = "12345"
        self._auth = "dG9r"
        self._ssl = None
        self._result = result
        self.calls: list[tuple] = []

    def _request(self, method, path, data=None):
        self.calls.append((method, path, data))
        return self._result


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1) -> bytes:
        if size is None or size < 0:
            return self._body
        return self._body[:size]


@contextlib.contextmanager
def _bound_urlopen(resp):
    fake = mock.Mock(return_value=resp)
    with pytest.MonkeyPatch.context() as mp:
        bind_urlopen(mp, pg, fake)
        yield fake


# -- characterization: real phases still read (green at HEAD) --------------------

@pytest.mark.parametrize(("body", "want"), [
    ('"Lobby"', "Lobby"),
    ("ChampSelect", "ChampSelect"),
    ('"None"', "None"),
    (' "InProgress"\n', "InProgress"),
    ('\t"EndOfGame"\r\n', "EndOfGame"),
    ("ReadyCheck\n", "ReadyCheck"),
    ('"CheckedIntoTournament"', "CheckedIntoTournament"),
])
def test_phase_real_bodies_unchanged(body, want):
    assert pg._phase_or_none(body) == want


def test_phase_snapshot_shape_bytes_path_unchanged():
    from lcu import snapshot_shape

    assert snapshot_shape._phase_or_none is pg._phase_or_none
    assert pg._phase_or_none(b'"Lobby"'.decode()) == "Lobby"


@pytest.mark.parametrize(("value", "want"), [
    (4, 4), (103.0, 103), ("9", 9), (_INT32_MAX, _INT32_MAX), (0, 0),
])
def test_as_int_ids_unchanged(value, want):
    assert pg._as_int(value) == want


def test_writers_still_send_a_real_id():
    stub = _Stub(result={})
    assert stub.pick_champion(7, 103) is True
    assert stub.bench_swap_fast(266) is True
    assert stub.set_summoner_spells(4, 14) is True
    assert stub.calls == [
        ("PATCH", "/lol-champ-select/v1/session/actions/7",
         {"championId": 103, "completed": True}),
        ("POST", "/lol-champ-select/v1/session/bench/swap/266", None),
        ("PATCH", "/lol-champ-select/v1/session/my-selection",
         {"spell1Id": 4, "spell2Id": 14}),
    ]


def test_short_refusal_log_line_unchanged(caplog):
    with caplog.at_level(logging.WARNING, logger="rc.lcu.pregame"):
        assert _Stub().pick_champion("7/x", 1) is False
    assert "pick_champion: refused action='7/x' champ=1" in caplog.text


# -- 1. S144-T-2571: a malformed phase body is not a phase ----------------------

@pytest.mark.parametrize("body", [
    '"ChampSel',          # truncated quoted body
    '"Lobby',             # opening quote only
    'Lobby"',             # closing quote only
    '""Lobby""',          # doubled quotes
    '" Lobby "',          # padding INSIDE the JSON string
    "\x1cLobby",          # separator U+001C is not JSON whitespace
    "Lobby\x85",          # NEL
    "\u00a0InProgress",   # NBSP
    "\x0bLobby\x0c",      # VT / FF
    '"Lobby"\x1f',        # unit separator after a quoted body
])
def test_phase_malformed_body_is_not_a_phase(body):
    assert pg._phase_or_none(body) is None


def test_phase_raw_fetch_truncated_body_is_not_a_phase():
    with _bound_urlopen(_FakeResponse(b'"ChampSel')):
        assert _Stub(result=None).get_gameflow_phase() is None


def test_phase_request_str_truncated_is_not_a_phase():
    assert _Stub(result='"InProg').get_gameflow_phase() is None


# -- 2. S144-T-2572: ids are bounded and never raise ---------------------------

@pytest.mark.parametrize("call", [
    lambda s: s.pick_champion(_HUGE, 1),
    lambda s: s.pick_champion(1, _HUGE),
    lambda s: s.hover_champion(_HUGE, 1),
    lambda s: s.bench_swap_fast(_HUGE),
    lambda s: s.set_summoner_spells(_HUGE, 4),
    lambda s: s.set_summoner_spells(4, _HUGE),
])
def test_writer_huge_id_is_refused_not_raised(call):
    stub = _Stub(result={})
    assert call(stub) is False
    assert stub.calls == []


def test_icon_huge_id_is_refused_not_raised():
    with _bound_urlopen(_FakeResponse(b"\x89PNG")) as fake:
        assert _Stub().get_champion_icon_bytes(_HUGE) is None
    assert fake.call_count == 0


@pytest.mark.parametrize("value", [_INT32_MAX + 1, 2 ** 40, 10 ** 30])
def test_writer_id_past_int32_is_refused(value):
    stub = _Stub(result={})
    assert stub.pick_champion(value, 1) is False
    assert stub.pick_champion(1, value) is False
    assert stub.bench_swap_fast(value) is False
    assert stub.set_summoner_spells(value, 4) is False
    assert stub.calls == []


@pytest.mark.parametrize("value", [
    _INT32_MAX + 1, 10 ** 30, float(2 ** 53), _HUGE,
    "1_0", "+5", "\u0663", "\uff15", "\u00a07", "7\x85", b"12", bytearray(b"3"),
], ids=["int32+1", "1e30", "float2^53", "huge", "underscore", "plus",
        "arabic3", "fullwidth5", "nbsp7", "nel7", "bytes", "bytearray"])
def test_as_int_junk_is_zero(value):
    assert pg._as_int(value) == 0


def test_current_champion_junk_string_id_falls_through_to_intent():
    session = {"localPlayerCellId": 0,
               "myTeam": [{"cellId": 0, "championId": "1_0",
                           "championPickIntent": _ANNIE_INTENT}]}
    assert _Stub().get_my_current_champion(session) == _ANNIE_INTENT


def test_bench_huge_id_is_skipped():
    session = {"benchChampions": [{"championId": _HUGE},
                                  {"championId": 2 ** 40},
                                  {"championId": 103}]}
    assert _Stub().get_bench_champion_ids(session) == [103]


def test_current_pair_huge_value_does_not_raise():
    stub = _Stub(result={})
    assert stub.set_summoner_spells(4, 14, current_pair=(_HUGE, 14)) is True
    assert len(stub.calls) == 1


# -- 3. S144-T-2573: a refused value is logged bounded ---------------------------

@pytest.mark.parametrize("call", [
    lambda s: s.pick_champion("x" * 5000, 1),
    lambda s: s.pick_champion(1, "x" * 5000),
    lambda s: s.bench_swap_fast("x" * 5000),
    lambda s: s.set_summoner_spells("x" * 5000, 4),
])
def test_refused_long_value_log_line_is_bounded(call, caplog):
    with caplog.at_level(logging.WARNING, logger="rc.lcu.pregame"):
        assert call(_Stub()) is False
    lines = [r.getMessage() for r in caplog.records]
    assert lines
    assert all(len(line) < _LINE_MAX for line in lines), max(map(len, lines))


@pytest.mark.parametrize("call", [
    lambda s: s.pick_champion(_HUGE, 1),
    lambda s: s.bench_swap_fast(_HUGE),
    lambda s: s.set_summoner_spells(4, _HUGE),
])
def test_refused_huge_int_log_line_formats(call, caplog):
    with caplog.at_level(logging.WARNING, logger="rc.lcu.pregame"):
        assert call(_Stub()) is False
    lines = [r.getMessage() for r in caplog.records]
    assert lines
    assert all(len(line) < _LINE_MAX for line in lines)


def test_icon_refused_huge_id_debug_line_formats(caplog):
    with caplog.at_level(logging.DEBUG, logger="rc.lcu.pregame"):
        assert _Stub().get_champion_icon_bytes(_HUGE) is None
    lines = [r.getMessage() for r in caplog.records]
    assert lines
    assert all(len(line) < _LINE_MAX for line in lines)


def test_long_str_is_cut_before_repr():
    """A long str keeps a CLOSED repr of its head plus the cut count."""
    text = pg._log_value("x" * 5000)
    assert text == "'" + "x" * 64 + "'[... 4936 chars cut]"


def test_long_non_str_repr_is_cut(caplog):
    """A value whose repr() is long (a list) is cut too."""
    with caplog.at_level(logging.WARNING, logger="rc.lcu.pregame"):
        assert _Stub().bench_swap_fast(list(range(5000))) is False
    lines = [r.getMessage() for r in caplog.records]
    assert lines
    assert all(len(line) < _LINE_MAX for line in lines)
    assert "chars cut]" in lines[0]
