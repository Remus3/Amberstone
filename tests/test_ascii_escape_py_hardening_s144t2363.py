"""S144-T-2363..2367: tools/ascii_escape_py.py hardening (lane true-audit).

The RM-300 rewriter makes tracked .py source 7-bit ASCII. Five defects:

* S144-T-2363 - a docstring's curly quote was transliterated to the SAME
  quote character that delimits the docstring, so the literal broke: a
  refusal with an opaque SyntaxError (a triple-quoted docstring ending in a
  right double quote gained a fourth closing quote), or worse a SILENT
  change when the result still parsed as two implicitly concatenated
  literals (the docstring x<rdq> <ldq>y became x and y joined, "xy"), which
  the AST proof cannot see because it blanks docstrings before comparing.
* S144-T-2364 - docstrings were found by LINE, so a value string sharing a
  line with a docstring got the prose mapping and the file was refused; and
  the AST proof blanked the leading string of EVERY body (if / for / with /
  try), not only of a module, class or function, so those value strings sat
  outside the proof.
* S144-T-2365 - a UTF-8 BOM (legal in Python source) was refused with
  "invalid non-printable character U+FEFF".
* S144-T-2366 - a file that is not UTF-8, and an explicitly named file that
  does not exist, were skipped SILENTLY: the census reported 0 refused and
  exit 0 over a file it never read.
* S144-T-2367 - a file with MIXED line endings came back all-CRLF, against
  the tool's own "preserve the file's own newlines" claim.

Every test works on in-memory text or under tmp_path (an absolute path
argument wins over the tool's REPO join); no tracked file is read or written.
"""
from __future__ import annotations

import ast

from tools import ascii_escape_py as tool

_LDQ = "\u201c"
_RDQ = "\u201d"
_RSQ = "\u2019"
_ARROW = "\u2192"


def _doc(src: str) -> str | None:
    return ast.get_docstring(ast.parse(src).body[0], clean=False)


def _is_ascii(text: str) -> bool:
    return all(ord(c) < 128 for c in text)


# S144-T-2363 - prose quote vs the docstring's own delimiter ------------------


def test_triple_quoted_docstring_ending_in_a_curly_quote_converts():
    src = f'def f():\n    """Say {_LDQ}hi{_RDQ}"""\n'
    new = tool.convert(src, "t.py")
    assert _is_ascii(new)
    assert _doc(new) == "Say 'hi'"


def test_single_line_double_quoted_docstring_converts():
    src = f'def f():\n    "Return the {_LDQ}best{_RDQ} item."\n'
    new = tool.convert(src, "t.py")
    assert _doc(new) == "Return the 'best' item."


def test_docstring_is_not_silently_split_into_concatenated_literals():
    # The old mapping produced `"x" "y"`: valid Python, docstring "xy".
    src = f'def f():\n    "x{_RDQ} {_LDQ}y"\n'
    new = tool.convert(src, "t.py")
    assert _doc(new) == "x' 'y"


def test_single_quoted_docstring_with_an_apostrophe_converts():
    src = f"def f():\n    'It{_RSQ}s'\n"
    new = tool.convert(src, "t.py")
    assert _doc(new) == 'It"s'


def test_raw_docstring_with_a_matching_quote_converts_without_a_backslash():
    src = f'def f():\n    r"""a \\d {_LDQ}b{_RDQ}"""\n'
    new = tool.convert(src, "t.py")
    assert _doc(new) == "a \\d 'b'"


def test_comments_keep_the_plain_quote_mapping():
    src = f"# it{_RSQ}s {_LDQ}x{_RDQ}\nX = 1\n"
    assert tool.convert(src, "t.py") == "# it's \"x\"\nX = 1\n"


# S144-T-2364 - docstring identity is the node span, not the line -----------


def test_value_string_on_a_docstring_line_keeps_its_value():
    src = f'class A:\n    """d{_ARROW}"""; X = "{_ARROW}"\n'
    new = tool.convert(src, "t.py")
    assert _is_ascii(new)
    ns: dict = {}
    exec(compile(new, "t.py", "exec"), ns)  # noqa: S102 - own literal source
    assert ns["A"].X == _ARROW
    assert ns["A"].__doc__ == "d->"


def test_ast_proof_only_blanks_real_docstrings():
    tree = tool._strip_docstrings(ast.parse(
        '"""mod"""\nif x:\n    "keep-if"\nfor y in z:\n    "keep-for"\n'
        'def f():\n    "fdoc"\n'))
    dump = ast.dump(tree)
    assert "keep-if" in dump
    assert "keep-for" in dump
    assert "'mod'" not in dump
    assert "fdoc" not in dump


def test_leading_string_of_an_if_body_is_escaped_not_transliterated():
    src = f'if True:\n    "{_ARROW}"\n'
    assert tool.convert(src, "t.py") == 'if True:\n    "\\u2192"\n'


# S144-T-2365 - a UTF-8 BOM is dropped, not refused --------------------------


def test_convert_drops_a_leading_bom():
    src = f'\ufeffX = "{_ARROW}"\n'
    assert tool.convert(src, "t.py") == 'X = "\\u2192"\n'


def test_convert_drops_a_bom_on_an_otherwise_ascii_file():
    assert tool.convert("\ufeffX = 1\n", "t.py") == "X = 1\n"


def test_apply_writes_a_bom_file_as_plain_ascii(tmp_path):
    target = tmp_path / "bom.py"
    target.write_bytes(b"\xef\xbb\xbf" + f'X = "{_ARROW}"\r\n'.encode())
    assert tool.main(["--apply", str(target)]) == 0
    assert target.read_bytes() == b'X = "\\u2192"\r\n'


# S144-T-2366 - nothing is skipped silently ----------------------------------


def test_a_non_utf8_file_is_refused_not_skipped(tmp_path, capsys):
    target = tmp_path / "latin1.py"
    original = b'X = "caf\xe9"\n'
    target.write_bytes(original)
    assert tool.main(["--apply", str(target)]) == 1
    out = capsys.readouterr().out
    assert f"REFUSED {target}: not UTF-8" in out
    assert "1 refused" in out
    assert target.read_bytes() == original


def test_a_missing_named_file_is_refused(tmp_path, capsys):
    target = tmp_path / "nope.py"
    assert tool.main([str(target)]) == 1
    out = capsys.readouterr().out
    assert f"REFUSED {target}: not a file" in out


def test_an_ascii_named_file_is_still_a_clean_exit(tmp_path, capsys):
    target = tmp_path / "clean.py"
    target.write_bytes(b"X = 1\n")
    assert tool.main(["--apply", str(target)]) == 0
    assert "0 file(s) with non-ASCII, 0 refused" in capsys.readouterr().out
    assert target.read_bytes() == b"X = 1\n"


# S144-T-2367 - each line keeps its own ending -------------------------------


def test_mixed_line_endings_are_kept_line_by_line(tmp_path):
    target = tmp_path / "mixed.py"
    target.write_bytes(
        b"# a \xe2\x86\x92\r\nX = 1\nY = \"\xc3\xa9\"\r\nZ = 2\n")
    assert tool.main(["--apply", str(target)]) == 0
    assert target.read_bytes() == (
        b"# a ->\r\nX = 1\nY = \"\\xe9\"\r\nZ = 2\n")


def test_a_lone_cr_at_end_of_file_is_not_doubled(tmp_path):
    target = tmp_path / "cr.py"
    target.write_bytes(b"# \xe2\x86\x92\r\nX = 1\r")
    assert tool.main(["--apply", str(target)]) == 0
    assert target.read_bytes() == b"# ->\r\nX = 1\r"
