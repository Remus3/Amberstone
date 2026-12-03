"""S144-P-1002 - tests/test_lcu_push_watcher.py carries no producer line numbers.

The synthetic day-log builders in that file copied the producers' source line
numbers into three places: the sample log line in a comment ("[lcu_client.py:77]"),
the `[file:line]` prefix each builder rendered, and a trailing comment on every
builder. They were written against one snapshot of lcu/lcu_client.py and
lcu/lcu_rune_writer.py and every one has since drifted (the rune writer has
gained code above all six cited sites). classify_events matches only the message
text, so the number is cosmetic; what the watcher depends on is the message, and
`_ANCHORS` in that file already pins each message against its producer.

The builders now render one synthetic constant (`_SYNTH_LINENO`) and name the
producer by file. This guard pins:

  1. no `name.ext:<n>` position cite remains in that file;
  2. the replacement prose and the constant are still there, and `_line` takes
     the number from the constant instead of a literal;
  3. the message heads the builders emit are still logged by their producers
     (read from source, not from the test's own table);
  4. the cite regex fires on the old shapes (positive control);
  5. the file is ASCII with LF endings.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_TARGET = REPO / "tests" / "test_lcu_push_watcher.py"

_POSITION_CITE = re.compile(r"\b[A-Za-z_][\w]*\.(?:py|js|md|html):\d+")

NEW_PROSE = (
    'Real format: "<time> <LEVEL> <logger> [<source file>:<line>] <message>"',
    "the source line number, is cosmetic here",
    "The number is a synthetic constant",
    "(_SYNTH_LINENO) rather than a copy of any producer's current line",
    "pinned by symbol and text in _ANCHORS near the end of this file",
    "# The module docstring cited its anchors by source line",
)

# (producer file, message head a builder in the target renders)
_HEADS = (
    ("lcu/lcu_client.py", "LCU connected: port %d (from %s)"),
    ("lcu/lcu_client.py", "LCU reconnected: port %d (lockfile rotated, from %s)"),
    ("lcu/lcu_client.py", "LCU lockfile not found - client may not be running"),
    ("lcu/lcu_rune_writer.py", "RuneWriter: champ select entered"),
    ("lcu/lcu_rune_writer.py", "RuneWriter: champ select ended - re-armed for next pick"),
    ("lcu/lcu_rune_writer.py", "RuneWriter: champion=%s mode=%s - applying runes"),
    ("lcu/lcu_rune_writer.py", "RuneWriter: wrote [%s] id=%s"),
    ("lcu/lcu_rune_writer.py", "RuneWriter: rune write failed for %s/%s"),
    ("lcu/lcu_rune_writer.py", "RuneWriter: gave up after %d attempts"),
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_no_position_cite_remains() -> None:
    hits = _POSITION_CITE.findall(_read(_TARGET))
    assert not hits, f"{_TARGET.name} still cites a producer by position: {hits}"


def test_each_replacement_prose_is_still_present() -> None:
    text = " ".join(_read(_TARGET).split())
    for prose in NEW_PROSE:
        assert " ".join(prose.split()) in text, f"lost {prose!r}"


def test_line_prefix_uses_the_constant_not_a_literal() -> None:
    text = _read(_TARGET)
    assert re.search(r"^_SYNTH_LINENO = \d+$", text, re.MULTILINE)
    assert "[{src_file}:{_SYNTH_LINENO}]" in text
    # every builder passes a bare file name, never "name.py:<n>"
    for call in re.findall(r'return _line\("([^"]+)"', text):
        assert ":" not in call, call


def test_the_rendered_heads_are_still_logged_by_their_producers() -> None:
    for producer, head in _HEADS:
        src = (REPO / producer).read_bytes().decode("utf-8")
        assert head in src, f"{producer} no longer logs {head!r}"


def test_positive_control_cite_regex_fires_on_the_old_shapes() -> None:
    for old in ('"[lcu_client.py:77] LCU connected', "# lcu_rune_writer.py:639",
                '_line("lcu_rune_writer.py:1036",', "def GAVEUP(n):  # lcu_client.py:117"):
        assert _POSITION_CITE.search(old), old
    for fine in ("[{src_file}:{_SYNTH_LINENO}]", "producer: lcu/lcu_client.py",
                 "port :8888 serves", "lcu_client.py alone"):
        assert not _POSITION_CITE.search(fine), fine


def test_target_is_ascii_and_lf() -> None:
    raw = _TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
