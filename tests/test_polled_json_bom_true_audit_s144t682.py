"""S144-T-2742: core.polled_json.read_json_dict reads a UTF-8 BOM-prefixed file.

Lane 8 (true-audit) s144 cycle 682, audit of the oss/win32_atomic_io twin
(_atomic.py). Both copies decoded with plain "utf-8", which keeps U+FEFF in
the text, so json.loads rejected a well-formed object ("Unexpected UTF-8
BOM") and the reader handed back the caller's default with a WARNING. Windows
PowerShell 5.1 `Set-Content -Encoding UTF8` writes exactly that mark, and the
stdlib's own json.loads(bytes) accepts it. tests/test_oss_win32_atomic_io_drift.py
pins the two bodies together, so the fix lands in both; the package's own
tests (oss/win32_atomic_io/tests/test_read_json_dict.py) cover the twin.
"""
from __future__ import annotations

import json

from core.polled_json import read_json_dict

_BOM = b"\xef\xbb\xbf"


def test_a_utf8_bom_prefixed_dict_is_read(tmp_path):
    target = tmp_path / "bom.json"
    body = b'{"a": 1, "s": "caf\xc3\xa9"}'
    target.write_bytes(_BOM + body)
    got = read_json_dict(target, {"d": 1})
    assert got == {"a": 1, "s": "caf\u00e9"}
    # The same answer the stdlib gives for the same bytes.
    assert got == json.loads(target.read_bytes())


def test_a_bom_only_file_returns_default(tmp_path):
    target = tmp_path / "bom_only.json"
    target.write_bytes(_BOM)
    assert read_json_dict(target, {"d": 1}) == {"d": 1}


def test_a_bom_before_a_non_dict_returns_default(tmp_path):
    target = tmp_path / "bom_list.json"
    target.write_bytes(_BOM + b"[1, 2]")
    assert read_json_dict(target, {"d": 1}) == {"d": 1}


def test_only_one_leading_bom_is_dropped(tmp_path, caplog):
    target = tmp_path / "bom_twice.json"
    target.write_bytes(_BOM + _BOM + b'{"a": 1}')
    with caplog.at_level("WARNING", logger="rc.polled_json"):
        assert read_json_dict(target, {"d": 1}) == {"d": 1}
    assert "decode failed" in caplog.text


def test_a_bom_followed_by_invalid_utf8_returns_default(tmp_path, caplog):
    target = tmp_path / "bom_latin.json"
    target.write_bytes(_BOM + b'{"k": "\xff"}')
    with caplog.at_level("WARNING", logger="rc.polled_json"):
        assert read_json_dict(target, {"d": 1}) == {"d": 1}
    assert "not utf-8" in caplog.text


def test_a_mark_inside_the_text_is_not_stripped(tmp_path):
    """Only a LEADING mark goes: one inside a string value is data."""
    target = tmp_path / "inner.json"
    target.write_bytes(b'{"s": "x' + _BOM + b'y"}')
    assert read_json_dict(target, {"d": 1}) == {"s": "x\ufeffy"}
