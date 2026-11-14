"""The RM-600 rule for reading the wiki's raw ``Module:ChampionData/data`` text.

The module is a Lua table, and two traits of the live text defeat a naive
regex / brace scan (measured 2026-10-27, RM-787):

- it carries Lua comments: a trailing ``--see his passive ...`` after Gnar's
  ``["range"] = 175,`` and a whole commented-out ``--["aram"] = { ... --},``
  table inside the second Kled block;
- one apiname has TWO blocks: "Kled" (id 240, the primary record) and
  "Kled & Skaarl" (id 240.1).

So comments are stripped first, and when two blocks share an apiname the
integer-id record wins in either order; between two records of the same kind
the FIRST is kept, and a lone non-integer-id record (GnarBig) is still used.

Literals are data (lane 8 true-audit, s144 cycle 414): one lexer,
``_iter_literals``, finds every comment and string literal, and every reader
here works from it. ``block_end`` never counts a brace inside a string, a long
string or a comment, and ``champion_blocks`` / ``is_primary_record`` never read
a block-open key, an ``["id"]`` or an ``["apiname"]`` written inside a string.
Before that, one ``{`` in a string value could swallow every later block or
refuse the whole module as unbalanced, and a string could mint or rename a
champion. This is shape-change hardening: no brace or key inside a string was
measured in the live module (the replay fixture's string values carry none).
``tests/test_lua_text_true_audit_s144t414.py`` pins each case.

This is the ONE implementation of the rule (RM-1091):
``tools/daemon_slayer_wiki_stats_extract.py`` imports ``strip_lua_comments`` and
``is_primary_record`` under its old private names (``_strip_lua_comments`` /
``_is_primary_record``, which ``tools/daemon_slayer_wiki_ability_extract.py``
imports from it) and keeps only its own dedupe loop in ``_parse_lua_table``.
``tests/test_lua_text_one_definition_s144q06.py`` fails on a second definition.
"""
from __future__ import annotations

import math
import re
from bisect import bisect_right
from collections.abc import Iterator

_BLOCK_OPEN_RE = re.compile(r'\["([^"]+)"\]\s*=\s*\{')
_APINAME_RE = re.compile(r'\["apiname"\]\s*=\s*"([^"]+)"')
_APINAME_KEY_RE = re.compile(r'\["apiname"\]')
_ID_RE = re.compile(r'\["id"\]\s*=\s*(-?[0-9.]+)')
_ID_KEY_RE = re.compile(r'\["id"\]')
# A champion block names its id and apiname at its head; a nested subtable
# (stats, skills, mode blocks) does not.
_HEAD_CHARS = 400
# The only characters that can open a comment or a string literal.
_LITERAL_START_RE = re.compile(r"--|[\"'\[]")
_BRACE_RE = re.compile(r"[{}]")

# Span kinds yielded by ``_iter_literals``.
_LINE_COMMENT = "line"
_BLOCK_COMMENT = "block"
_STRING = "string"


def _long_bracket_level(text: str, i: int) -> int:
    """Level of a Lua long bracket opening at ``text[i]`` (``[`` ``=``* ``[``), else -1."""
    n = len(text)
    if i >= n or text[i] != "[":
        return -1
    j = i + 1
    while j < n and text[j] == "=":
        j += 1
    return j - i - 1 if (j < n and text[j] == "[") else -1


def _iter_literals(text: str, start: int = 0) -> Iterator[tuple[str, int, int]]:
    """Yield ``(kind, begin, end)`` for every comment and string literal, in order.

    Lexing starts at ``start``, which must be code (not inside a literal).
    ``end`` is exclusive. A ``--`` line comment ends before its newline; a
    ``--[[ ... ]]`` / ``--[==[ ... ]==]`` block comment includes its closer
    (``-- [[`` with a space is a LINE comment, as in Lua). A ``"..."`` /
    ``'...'`` string honours backslash escapes and, unterminated, ends at the
    newline (not included); a ``[[ ... ]]`` long string includes its closer.
    An unterminated block comment or long string runs to the end of the text.
    """
    n = len(text)
    i = start
    while True:
        m = _LITERAL_START_RE.search(text, i)
        if m is None:
            return
        s = m.start()
        c = text[s]
        if c == "-":
            lvl = _long_bracket_level(text, s + 2)
            if lvl >= 0:
                close = "]" + "=" * lvl + "]"
                found = text.find(close, s + lvl + 4)
                i = n if found < 0 else found + len(close)
                yield _BLOCK_COMMENT, s, i
            else:
                nl = text.find("\n", s)
                i = n if nl < 0 else nl
                yield _LINE_COMMENT, s, i
            continue
        if c == "[":
            lvl = _long_bracket_level(text, s)
            if lvl < 0:
                i = s + 1  # an index bracket (``["key"]``), not a literal
                continue
            close = "]" + "=" * lvl + "]"
            found = text.find(close, s + lvl + 2)
            i = n if found < 0 else found + len(close)
            yield _STRING, s, i
            continue
        j = s + 1
        while j < n and text[j] != c and text[j] != "\n":
            j += 2 if text[j] == "\\" else 1
        i = j + 1 if (j < n and text[j] == c) else min(j, n)
        yield _STRING, s, i


def strip_lua_comments(text: str) -> str:
    """Remove every Lua comment from ``text``; string literals stay verbatim.

    ``--`` line comments run to the end of the line (the newline is kept);
    ``--[[ ... ]]`` / ``--[==[ ... ]==]`` block comments become one space.
    ``-- [[`` (a space before the brackets) is a LINE comment, as in Lua. A
    ``--`` inside a ``"..."`` / ``'...'`` string (backslash escapes honoured) or
    a ``[[ ... ]]`` long string is data. Fail-soft: an unterminated block
    comment drops the rest of the text, an unterminated short string ends at
    the newline.
    """
    out: list[str] = []
    seg = 0  # start of the verbatim segment not yet copied to ``out``
    for kind, s, e in _iter_literals(text):
        if kind == _STRING:
            continue
        out.append(text[seg:s])
        if kind == _BLOCK_COMMENT:
            out.append(" ")
        seg = e
    out.append(text[seg:])
    return "".join(out)


class _Literals:
    """The literal spans of one text, for "is this offset code?" lookups."""

    __slots__ = ("_begins", "_ends")

    def __init__(self, text: str) -> None:
        spans = list(_iter_literals(text))
        self._begins = [s for _k, s, _e in spans]
        self._ends = [e for _k, _s, e in spans]

    def is_code(self, pos: int) -> bool:
        """True when ``pos`` is not inside a comment or string literal."""
        k = bisect_right(self._begins, pos) - 1
        return k < 0 or pos >= self._ends[k]

    def first_code_match(
        self, rx: re.Pattern[str], text: str, lo: int, hi: int,
    ) -> re.Match[str] | None:
        """First match of ``rx`` in ``text[lo:hi]`` that begins in code."""
        for m in rx.finditer(text, lo, hi):
            if self.is_code(m.start()):
                return m
        return None


def _is_integer_id(raw: str) -> bool:
    """True when an ``["id"]`` value parses to a finite integer."""
    try:
        val = float(raw)
    except ValueError:
        return False
    return math.isfinite(val) and val == int(val)


def is_primary_record(block: str) -> bool:
    """True when a champion block's ``["id"]`` is an integer (the live record).

    A missing, non-numeric or non-finite id (a digit run too long for a float
    parses to ``inf``) is not primary. Only an ``["id"]`` written in code
    counts; one inside a string or comment is data. ``block`` must start in
    code (a champion block always does: it opens with ``["Name"] = {``).
    """
    m = _Literals(block).first_code_match(_ID_RE, block, 0, len(block))
    return m is not None and _is_integer_id(m.group(1))


def _check_open(text: str, open_idx: int) -> None:
    """``ValueError`` unless ``open_idx`` is an in-range index of a ``{``."""
    if (
        not isinstance(open_idx, int)
        or not 0 <= open_idx < len(text)
        or text[open_idx] != "{"
    ):
        raise ValueError("open_idx does not name an opening brace")


def block_end(text: str, open_idx: int) -> int:
    """Index just past the ``}`` matching the ``{`` at ``open_idx``.

    A brace inside a string literal, a long string or a comment is data and is
    never counted. Raises ``ValueError`` unless ``open_idx`` is an in-range,
    non-negative index of a ``{`` (a negative index never wraps), and when the
    braces never balance. Lexing starts AT ``open_idx``, so the caller passes a
    ``{`` that is code: one taken from inside a literal is not detected and is
    scanned as if it opened code (``champion_blocks`` checks this first).
    """
    _check_open(text, open_idx)
    depth = 0
    pos = open_idx
    n = len(text)
    literals = _iter_literals(text, open_idx)
    while True:
        lit = next(literals, None)
        hi = n if lit is None else lit[1]
        for m in _BRACE_RE.finditer(text, pos, hi):
            if m.group() == "{":
                depth += 1
            else:
                depth -= 1
                if depth == 0:
                    return m.end()
        if lit is None:
            raise ValueError("unbalanced braces")
        pos = lit[2]


def champion_blocks(text: str) -> dict[str, str]:
    """``{apiname: block text}`` for every champion record, under the RM-600 rule.

    ``text`` is the raw module; comments are stripped here, so a returned block
    never carries one. Block-open keys and the head ``["id"]`` / ``["apiname"]``
    markers count only in code, never inside a string. Raises ``ValueError``
    on unbalanced braces.
    """
    text = strip_lua_comments(text)
    literals = _Literals(text)
    out: dict[str, str] = {}
    primary: set[str] = set()
    for m in _BLOCK_OPEN_RE.finditer(text):
        open_idx = m.end() - 1
        # Both ends: an unterminated string that stops at a newline can start
        # a match inside a string and leave its ``{`` in code, and an escaped
        # quote in the key (``["a\"] = {"``) does the reverse.
        if not (literals.is_code(m.start()) and literals.is_code(open_idx)):
            continue  # the key or its brace sits inside a string: data, not a block
        lo = m.start()
        hi = block_end(text, open_idx)
        head_hi = min(lo + _HEAD_CHARS, hi)
        if (
            literals.first_code_match(_ID_KEY_RE, text, lo, head_hi) is None
            or literals.first_code_match(_APINAME_KEY_RE, text, lo, head_hi) is None
        ):
            continue  # a nested subtable, not a champion block
        api = literals.first_code_match(_APINAME_RE, text, lo, hi)
        if api is None:
            continue
        name = api.group(1)
        rid = literals.first_code_match(_ID_RE, text, lo, hi)
        is_primary = rid is not None and _is_integer_id(rid.group(1))
        if name in out and (name in primary or not is_primary):
            continue  # a later duplicate never displaces the record kept
        if is_primary:
            primary.add(name)
        out[name] = text[lo:hi]
    return out
