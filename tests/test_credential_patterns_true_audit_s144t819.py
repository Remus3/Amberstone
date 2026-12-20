"""True-audit of tools/credential_patterns.py: secrets the detector walked past.

Each test failed on the module before the fix it names. Every fake credential
is assembled at run time, so no line of this file has a credential shape.
"""
from __future__ import annotations

import random
import re

import pytest

from tools import credential_patterns as cp

_PRE = "s" + "k-" + "ant-"
KEY = _PRE + "api03-TESTONLYfake0123456789"
HEAD, TAIL = KEY[:9], KEY[9:]
VALUE = "fakeV4lue" + "0123456789abc"
BS = chr(92)
CAP = 4096


def _rows(text: str) -> list[tuple[int, str, str]]:
    return [tuple(f) for f in cp.scan_text(text)]


def _classes(text: str) -> set[str]:
    return {f.pattern_class for f in cp.scan_text(text)}


# --- UTF-16 files (PowerShell 5.1 `>` and Out-File write them) --------------

@pytest.mark.parametrize("codec", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"])
def test_scan_file_reads_every_unicode_encoding_windows_tools_write(tmp_path, codec):
    target = tmp_path / "env.txt"
    target.write_bytes(f"first line\nkey = {KEY}\n".encode(codec))
    assert [tuple(f) for f in cp.scan_file(target)] == [(2, "anthropic", "line")]


def test_scan_file_reads_a_big_endian_bom(tmp_path):
    target = tmp_path / "env.txt"
    target.write_bytes(b"\xfe\xff" + f"key = {KEY}\n".encode("utf-16-be"))
    assert [tuple(f) for f in cp.scan_file(target)] == [(1, "anthropic", "line")]


def test_a_file_with_a_stray_nul_is_still_read_as_utf8(tmp_path):
    target = tmp_path / "mixed.txt"
    target.write_bytes(b"a\0b\n" + KEY.encode() + b"\n")
    assert [tuple(f) for f in cp.scan_file(target)] == [(2, "anthropic", "line")]


@pytest.mark.parametrize(("bom", "codec"), [(b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")])
def test_a_bom_decides_even_when_the_head_is_not_ascii(tmp_path, bom, codec):
    target = tmp_path / "notes.txt"
    target.write_bytes(bom + (chr(0x4E2D) * 5000 + f"\n{KEY}\n").encode(codec))
    assert [tuple(f) for f in cp.scan_file(target)] == [(2, "anthropic", "line")]


def test_a_nul_padded_file_is_not_taken_for_utf16(tmp_path):
    target = tmp_path / "padded.bin"
    target.write_bytes(b"\0" * 5001 + KEY.encode() + b"\n")
    assert [tuple(f) for f in cp.scan_file(target)] == [(1, "anthropic", "line")]


# --- a quoted key name (JSON, a dict literal) --------------------------------

@pytest.mark.parametrize("name", ["password", "api_key", "access_token", "secret"])
@pytest.mark.parametrize("quote", ['"', "'"])
def test_a_quoted_key_name_is_an_assignment(name, quote):
    text = f"{{{quote}{name}{quote}: {quote}{VALUE}{quote}}}\n"
    assert _rows(text) == [(1, "generic_secret_assignment", "line")]


@pytest.mark.parametrize("text", [
    '"password": "short"',
    '"password": "your_password_goes_here"',
    '"password_hint": "' + VALUE + '"',
    '"password", "' + VALUE + '"',
])
def test_a_quoted_key_name_keeps_the_existing_limits(text):
    assert _rows(text + "\n") == []


# --- the dewrap arm -----------------------------------------------------------

def test_a_quoted_literal_continued_by_a_backslash_is_joined():
    assert _rows(f'x = "{HEAD}" {BS}\n    "{TAIL}"\n') == [(1, "anthropic", "dewrap")]


def test_a_plus_then_a_backslash_is_joined():
    assert _rows(f'x = "{HEAD}" + {BS}\n    "{TAIL}"\n') == [(1, "anthropic", "dewrap")]


def test_a_wrapped_key_is_not_hidden_by_the_placeholder_it_sits_in():
    """The generic match over the same text is a placeholder; the key is not."""
    assert _classes(f'token = "{HEAD}"\n"{TAIL}example"\n') == {"anthropic"}
    assert _classes(f'{{"token": "{HEAD}"\n"{TAIL}example"}}\n') == {"anthropic"}


@pytest.mark.parametrize("width", [40, 70, 100, 700, 3000, 5000])
def test_a_key_split_anywhere_in_a_long_literal_run_is_found(width):
    """The run is longer than the join cap; every split point is tried."""
    count = 3 * CAP // width + 4
    filler = "." * width
    missed = []
    for at in range(count - 1):
        rows = [filler] * count
        rows[at] = filler[len(HEAD):] + HEAD
        rows[at + 1] = TAIL + "." + filler[len(TAIL) + 1:]
        if "anthropic" not in _classes("\n".join(f'"{row}"' for row in rows)):
            missed.append(at)
    assert missed == []


def test_a_key_split_over_three_lines_at_the_cap_is_found():
    missed = []
    for extra in range(1, 100):
        rows = ["." * 100] * 40 + ["." * extra, HEAD, TAIL[:5], TAIL[5:]] + ["." * 100] * 3
        if "anthropic" not in _classes("\n".join(f'"{row}"' for row in rows)):
            missed.append(extra)
    assert missed == []


@pytest.mark.parametrize("char", ["\x0b", "\x0c", "\x1c", "\x85", "\u2028"])
def test_a_dewrap_finding_counts_lines_the_way_the_line_arm_does(char):
    text = f'a{char}b\nx = "{HEAD}"\n"{TAIL}"\n'
    assert _rows(text) == [(2, "anthropic", "dewrap")]


# --- the pragma is line-scoped, whatever ends the line ------------------------

def test_a_pragma_does_not_reach_past_a_lone_carriage_return():
    assert _rows(f"# {cp.PRAGMA}\r{KEY}\r") == [(1, "anthropic", "line")]
    assert _rows(f"{KEY}\r# {cp.PRAGMA}\r") == [(1, "anthropic", "line")]


def test_a_leak_pragma_does_not_reach_past_a_lone_carriage_return():
    addr = ".".join(["10", "1", "2", "3"])
    rows = [tuple(f) for f in cp.scan_leaks(f"# {cp.PRAGMA}\r{addr}\r")]
    assert rows == [(1, "private_lan_ipv4", "leak")]


@pytest.mark.parametrize("eol", ["\n", "\r\n", "\r"])
def test_a_pragma_still_exempts_its_own_line(eol):
    assert _rows(f"a{eol}{KEY}  # {cp.PRAGMA}{eol}b{eol}") == []


def test_a_pragma_on_any_line_of_a_wrapped_literal_exempts_it():
    assert _rows(f'x = "{HEAD}"\n"{TAIL}"  # {cp.PRAGMA}\n') == []


def test_a_wrapped_literal_in_a_lone_cr_file_is_still_joined():
    assert _rows(f'x = "{HEAD}"\r"{TAIL}"\r') == [(1, "anthropic", "dewrap")]


# --- cost: one line with very many hits ---------------------------------------

class _CountingText(str):
    """A str that adds up how many characters its slices copy."""

    __slots__ = ()
    copied = 0

    def __getitem__(self, item):
        out = super().__getitem__(item)
        type(self).copied += len(out)
        return out


@pytest.mark.parametrize(("scan", "token"), [
    (cp.scan_text, KEY + " "),
    (cp.scan_leaks, ".".join(["10", "1", "2", "3"]) + " "),
])
@pytest.mark.parametrize("tail", ["", "# " + cp.PRAGMA])
def test_many_hits_on_one_line_do_not_reread_the_line_per_hit(scan, token, tail):
    text = _CountingText(token * 400 + tail)
    _CountingText.copied = 0
    assert len(scan(text)) == (0 if tail else 1)
    assert _CountingText.copied <= 4 * len(text)


# --- the oracle: the per-line arm equals a naive line-by-line scan ------------

def test_the_line_arm_equals_a_naive_scan_of_each_line():
    rng = random.Random(819)
    addr = ".".join(["192", "168", "7", "9"])
    parts = [KEY, f'"token": "{VALUE}"', "# " + cp.PRAGMA, addr, "x", " ", '"', BS,
             "\n", "\n", "\r\n", "\r", "\x0c"]
    for _ in range(3000):
        text = "".join(rng.choice(parts) for _ in range(rng.randint(1, 14)))
        creds, leaks = set(), set()
        for number, line in enumerate(text.split("\n"), 1):
            for piece in line.split("\r"):
                if cp.PRAGMA in piece:
                    continue
                if KEY in piece:
                    creds.add((number, "anthropic"))
                if f'"token": "{VALUE}"' in piece:
                    creds.add((number, "generic_secret_assignment"))
                if re.search(r"(?<![0-9.])" + re.escape(addr) + r"(?![0-9]|\.[0-9])", piece):
                    leaks.add((number, "private_lan_ipv4"))
        got = {(n, c) for n, c, arm in _rows(text) if arm == "line"}
        assert got == creds, repr(text)
        assert {(f.line_no, f.pattern_class) for f in cp.scan_leaks(text)} == leaks, repr(text)
