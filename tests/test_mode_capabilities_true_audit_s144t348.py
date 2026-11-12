# arch: true-audit s144 cycle 348 pins for core.mode_capabilities | section=tests | frozen=no
"""True-audit pins for core.mode_capabilities (S144-T-1050..1052).

Ground truth read before writing (lane/true-audit at 5f5453a85):
- core/mode_capabilities.py `_normalize` folded case with `str.upper()`,
  which maps U+017F (long s) to "S" and U+0131 (dotless i) to "I", and
  stripped with `str.strip()`, which also strips U+3000 / U+00A0. So
  long-s "sr", long-s "classic", dotless-i "classic" and an ideographic-
  space-padded SR all read as
  Summoner's Rift and got `has_wards` True - fail-OPEN against the module's
  own "garbage -> None" contract (S144-T-1050).
- `MODE_CAPABILITIES` is documented "intrinsic, immutable" but was a plain
  dict of dicts: one importer's write changed every caller's answer for the
  life of the process (S144-T-1051).
- The three never-raises fallbacks swallowed every exception with no log,
  so a broken mode helper would silently drop wards and grids everywhere
  (S144-T-1052).
"""

import logging
from collections.abc import Mapping

import pytest

import core.mode_capabilities as mc
from core.game_snapshot import MODE_ARAM, MODE_SR
from core.mode_capabilities import (
    MODE_CAPABILITIES,
    district_config,
    has_capability,
)

# ---------------------------------------------------------------------------
# S144-T-1050: non-ASCII spellings never fold into a real mode
# ---------------------------------------------------------------------------

_NON_ASCII_SR_LOOKALIKES = [
    "\u017fr",             # long s: "\u017fr".upper() == "SR"
    "\u017fR",
    "cla\u017f\u017fic",   # "CLASSIC" after upper()
    "class\u0131c",        # dotless i: "CLASSIC" after upper()
    "\u3000SR\u3000",      # ideographic space, stripped by str.strip()
    "\u00a0CLASSIC",       # no-break space
    "SR\u2028",            # line separator
]


@pytest.mark.parametrize("mode", _NON_ASCII_SR_LOOKALIKES)
def test_non_ascii_sr_lookalike_has_no_wards(mode):
    assert has_capability(mode, "has_wards") is False


@pytest.mark.parametrize(
    "mode", [*_NON_ASCII_SR_LOOKALIKES, "k\u0131w\u0131", "ar\u00e5m"],
)
def test_non_ascii_spelling_has_no_district_grid(mode):
    assert district_config(mode) is None


@pytest.mark.parametrize(
    ("mode", "expected"),
    [(" SR ", "sr"), ("\tclassic\n", "sr"), ("  KIWI\r\n", "aram")],
)
def test_ascii_whitespace_padding_still_accepted(mode, expected):
    assert district_config(mode) == expected


@pytest.mark.parametrize("mode", ["\x1cSR", "CLASSIC\x1f", "\x1dSR\x1e"])
def test_ascii_separator_padding_is_not_whitespace(mode):
    # str.strip() with no argument also strips the ASCII separators
    # U+001C..U+001F; only space, tab and the line breaks are padding.
    assert has_capability(mode, "has_wards") is False
    assert district_config(mode) is None


def test_ascii_sr_spellings_keep_wards():
    for mode in ("SR", "sr", "Sr", "CLASSIC", "classic", " CLASSIC "):
        assert has_capability(mode, "has_wards") is True, mode


# ---------------------------------------------------------------------------
# S144-T-1051: the truth table is read-only
# ---------------------------------------------------------------------------


def test_table_and_rows_are_read_only_mappings():
    assert isinstance(MODE_CAPABILITIES, Mapping)
    with pytest.raises(TypeError):
        MODE_CAPABILITIES["NEW"] = {"has_wards": True}  # type: ignore[index]
    for caps in MODE_CAPABILITIES.values():
        assert isinstance(caps, Mapping)
        with pytest.raises(TypeError):
            caps["has_wards"] = True  # type: ignore[index]


def test_attempted_row_write_does_not_change_answers():
    with pytest.raises(TypeError):
        MODE_CAPABILITIES[MODE_ARAM]["has_wards"] = True  # type: ignore[index]
    assert has_capability("ARAM", "has_wards") is False
    assert has_capability("SR", "has_wards") is True
    assert MODE_CAPABILITIES[MODE_SR]["district_config"] == "sr"


# ---------------------------------------------------------------------------
# S144-T-1052: an unexpected failure is fail-closed AND logged, throttled,
# naming the exception class only (never the message text)
# ---------------------------------------------------------------------------


class _Boom(RuntimeError):
    pass


def _raise(*_a, **_k):
    raise _Boom("payload-text-must-not-be-logged")


@pytest.fixture
def broken_helper(monkeypatch):
    monkeypatch.setattr(mc, "mode_from_game_mode_string", _raise)
    monkeypatch.setattr(mc, "_last_warn_at", None)


def _warnings(caplog):
    return [r for r in caplog.records
            if r.name == "core.mode_capabilities"
            and r.levelno == logging.WARNING]


def test_helper_failure_fails_closed_with_one_warning(broken_helper, caplog):
    caplog.set_level(logging.WARNING, logger="core.mode_capabilities")
    assert has_capability("CLASSIC", "has_wards") is False
    assert district_config("KIWI") is None
    recs = _warnings(caplog)
    assert len(recs) == 1, [r.getMessage() for r in recs]
    msg = recs[0].getMessage()
    assert "_Boom" in msg
    assert "payload-text" not in msg


def test_warning_is_rearmed_after_throttle_window(broken_helper, caplog,
                                                  monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.mode_capabilities")
    has_capability("CLASSIC", "has_wards")
    has_capability("CLASSIC", "has_wards")
    assert len(_warnings(caplog)) == 1
    # Age the module's own stamp past the window (no stdlib clock fake).
    monkeypatch.setattr(mc, "_last_warn_at",
                        mc._last_warn_at - mc._WARN_EVERY_S - 1.0)
    has_capability("CLASSIC", "has_wards")
    assert len(_warnings(caplog)) == 2


def test_canonical_spelling_needs_no_helper(broken_helper, caplog):
    # A canonical spelling resolves before the raw-string helper runs, so
    # a broken helper does not take SR wards away from "SR" itself.
    caplog.set_level(logging.WARNING, logger="core.mode_capabilities")
    assert has_capability("SR", "has_wards") is True
    assert _warnings(caplog) == []


def test_log_failure_never_raises(broken_helper, monkeypatch):
    def _bad_warning(*_a, **_k):
        raise OSError("handler down")

    monkeypatch.setattr(mc._log, "warning", _bad_warning)
    assert has_capability("CLASSIC", "has_wards") is False
    assert district_config("CLASSIC") is None
