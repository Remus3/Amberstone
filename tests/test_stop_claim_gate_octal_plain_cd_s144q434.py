r"""S144-Q-434: two ruff-ratchet rewrites in tools/stop_claim_gate.py keep their readings.

_ansi_c_escape's octal test was `char in "01234567"` (FURB156); it is now
`char in string.octdigits`. _func_cd_step's six-operand `if` (PLR0916)
now reads its first four operands through a `plain_cd` local. Neither
rewrite changes what the gate reads; these tests pin the readings the
other stop_claim_gate test files left unpinned (measured by mutation in
cycle s144q495: `"0123456"` for the octal set and dropping the backtick
operand both stayed green over the S144-Q-359 / 384 / 388 / 424 / 425
files).

Not pinned on purpose: the `not prefixed` and `readings == [words]`
operands. With words[0] a cd word (_CD_WORDS), _keyword_readings can
only return [words]: it strips keyword heads (_SH_KEYWORD_HEADS), a `}`,
PowerShell brace heads and a glued `(`, and none of those is a cd word.
_prefixed_cd needs a reading that opens with a prefix assignment, so it
is False there too. No input tells either operand apart from True (both
mutants stayed green in cycle s144q495); they are kept as written.
"""

from __future__ import annotations

import pytest

from tools import stop_claim_gate as gate


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("7", ("\x07", 1)),
        ("07x", ("\x07", 2)),
        ("777", ("\xff", 3)),
        ("0", ("\x00", 1)),
        ("8", ("\\8", 1)),
        ("9", ("\\9", 1)),
    ],
)
def test_octal_escape_reads_every_octal_digit_and_no_other(text, expected):
    """Every digit 0-7 opens an octal escape; 8 and 9 keep their backslash."""
    assert gate._ansi_c_escape(text, 0) == expected


_MOVED = "moved"


@pytest.mark.parametrize(
    ("statement", "flat", "here"),
    [
        ("cd sub", True, _MOVED),
        ("! cd sub", True, _MOVED),
        ("cd sub", False, None),
        ("r=x cd sub", True, None),
        ("popd", True, None),
        ("popd sub", True, None),
        ("cd sub `true`", True, None),
        ("cd sub)", True, None),
    ],
)
def test_cd_step_moves_only_on_a_plain_cd(statement, flat, here, tmp_path):
    """A plain cd in a flat body moves PLACE; every other dir word unplaces it."""
    start = (tmp_path / "caller").as_posix()
    if here == _MOVED:
        here = (tmp_path / "caller" / "sub").as_posix()
    place = {"here": start, "moved": False}
    gate._func_cd_step(place, statement, {}, flat=flat)
    assert place == {"here": here, "moved": True}


def test_cd_step_leaves_a_non_directory_statement_alone(tmp_path):
    """A statement no directory word heads neither moves nor marks PLACE."""
    start = (tmp_path / "caller").as_posix()
    place = {"here": start, "moved": False}
    gate._func_cd_step(place, "echo hi", {}, flat=True)
    assert place == {"here": start, "moved": False}
