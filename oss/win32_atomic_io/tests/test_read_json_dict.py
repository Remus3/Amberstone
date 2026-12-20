"""read_json_dict tests: every degraded input yields the default, and the
default is handed back as a fresh DEEP copy."""
from __future__ import annotations

import threading

import pytest

from win32_atomic_io import atomic_write_json, read_json_dict


def test_missing_file_returns_default(tmp_path):
    assert read_json_dict(tmp_path / "nope.json", {"d": 1}) == {"d": 1}


def test_missing_file_with_no_default_returns_empty_dict(tmp_path):
    assert read_json_dict(tmp_path / "nope.json") == {}


def test_a_directory_returns_default(tmp_path):
    a_dir = tmp_path / "as_dir.json"
    a_dir.mkdir()
    assert read_json_dict(a_dir, {"d": 1}) == {"d": 1}


def test_non_utf8_bytes_return_default(tmp_path):
    """UnicodeDecodeError is a ValueError, NOT an OSError, so it needs its own
    handler - without one a corrupt file crashes the caller instead of
    yielding the default the contract promises."""
    target = tmp_path / "latin.json"
    target.write_bytes(b'{"k": "\xff\xfe not utf-8"}')
    assert read_json_dict(target, {"d": 1}) == {"d": 1}


def test_invalid_json_returns_default(tmp_path):
    target = tmp_path / "broken.json"
    target.write_bytes(b'{"half": ')
    assert read_json_dict(target, {"d": 1}) == {"d": 1}


def test_empty_file_returns_default(tmp_path):
    target = tmp_path / "empty.json"
    target.write_bytes(b"")
    assert read_json_dict(target, {"d": 1}) == {"d": 1}


@pytest.mark.parametrize(
    "body",
    [b"[1, 2, 3]", b'"a string"', b"42", b"3.5", b"null", b"true"],
    ids=["list", "string", "int", "float", "null", "bool"],
)
def test_valid_json_that_is_not_a_dict_returns_default(tmp_path, body):
    target = tmp_path / "notadict.json"
    target.write_bytes(body)
    assert read_json_dict(target, {"d": 1}) == {"d": 1}


def test_a_real_dict_is_returned_verbatim(tmp_path):
    target = tmp_path / "good.json"
    atomic_write_json(target, {"mode": "a", "n": [1, 2]})
    assert read_json_dict(target, {"d": 1}) == {"mode": "a", "n": [1, 2]}


def test_returned_default_is_a_deep_copy_not_an_alias(tmp_path):
    """A shallow dict(default) shares every nested mutable with the caller's
    own object AND with every later call, so appending to a returned
    {"log": []} silently poisons every subsequent read."""
    default = {"log": []}
    missing = tmp_path / "nope.json"

    first = read_json_dict(missing, default)
    first["log"].append("poison")

    second = read_json_dict(missing, default)
    assert second == {"log": []}
    assert default == {"log": []}
    assert first["log"] is not second["log"]
    assert first["log"] is not default["log"]


def test_deep_copy_reaches_nested_containers(tmp_path):
    default = {"a": {"b": {"c": [1]}}}
    got = read_json_dict(tmp_path / "nope.json", default)
    got["a"]["b"]["c"].append(2)
    assert default == {"a": {"b": {"c": [1]}}}


def test_uncopyable_default_raises_type_error(tmp_path):
    """Deliberate: deepcopy refuses a lock or a socket where the old shallow
    copy silently succeeded. This is a JSON module - such a default is a
    programming error, and surfacing it beats copying a live handle into what
    callers treat as inert data."""
    with pytest.raises(TypeError):
        read_json_dict(tmp_path / "nope.json", {"lock": threading.Lock()})


def test_uncopyable_default_raises_even_when_the_file_is_fine(tmp_path):
    """The copy happens before the read, so the error does not depend on the
    file being absent."""
    target = tmp_path / "good.json"
    atomic_write_json(target, {"ok": True})
    with pytest.raises(TypeError):
        read_json_dict(target, {"lock": threading.Lock()})


def test_empty_default_is_falsy_and_yields_a_fresh_dict(tmp_path):
    missing = tmp_path / "nope.json"
    a = read_json_dict(missing, {})
    b = read_json_dict(missing, {})
    a["x"] = 1
    assert b == {}


# A parse failure is not only JSONDecodeError. The stdlib decoder raises
# RecursionError on nesting deeper than the interpreter stack allows, and
# ValueError (NOT its JSONDecodeError subclass) on an integer literal longer
# than sys.get_int_max_str_digits(). Both used to escape this reader, which
# promises the default for any file it cannot turn into a dict.

def test_nesting_too_deep_for_the_decoder_returns_default(tmp_path, caplog):
    target = tmp_path / "deep.json"
    depth = 200_000
    target.write_bytes(('{"a": ' + "[" * depth + "]" * depth + "}").encode("ascii"))
    with caplog.at_level("WARNING", logger="win32_atomic_io"):
        assert read_json_dict(target, {"d": 1}) == {"d": 1}
    assert "decode failed" in caplog.text


def test_integer_literal_past_the_digit_limit_returns_default(tmp_path, caplog):
    target = tmp_path / "bigint.json"
    target.write_bytes(('{"a": 1' + "0" * 5000 + "}").encode("ascii"))
    with caplog.at_level("WARNING", logger="win32_atomic_io"):
        assert read_json_dict(target, {"d": 1}) == {"d": 1}
    assert "decode failed" in caplog.text


def test_a_reader_error_that_is_not_a_parse_failure_still_raises(tmp_path, monkeypatch):
    """The widened handler names two classes; it is not a blanket catch."""
    from win32_atomic_io import _atomic

    target = tmp_path / "ok.json"
    target.write_bytes(b'{"a": 1}')

    def _boom(_raw):
        raise KeyError("not a parse failure")

    monkeypatch.setattr(_atomic.json, "loads", _boom)
    with pytest.raises(KeyError):
        read_json_dict(target, {"d": 1})


# S144-T-2742: a UTF-8 byte-order mark is not a degraded input. Windows
# PowerShell 5.1 (`Set-Content -Encoding UTF8`, `Out-File -Encoding utf8`) and
# older Notepad write one, and the stdlib's own json.loads(bytes) accepts it,
# but decoding with plain "utf-8" kept U+FEFF in the text and the parse failed,
# so a good file read as the default.
_BOM = b"\xef\xbb\xbf"


def test_a_utf8_bom_prefixed_dict_is_read(tmp_path):
    target = tmp_path / "bom.json"
    target.write_bytes(_BOM + b'{"a": 1, "s": "caf\xc3\xa9"}')
    assert read_json_dict(target, {"d": 1}) == {"a": 1, "s": "caf\u00e9"}


def test_a_bom_only_file_returns_default(tmp_path):
    target = tmp_path / "bom_only.json"
    target.write_bytes(_BOM)
    assert read_json_dict(target, {"d": 1}) == {"d": 1}


def test_a_bom_before_a_non_dict_returns_default(tmp_path):
    target = tmp_path / "bom_list.json"
    target.write_bytes(_BOM + b"[1, 2]")
    assert read_json_dict(target, {"d": 1}) == {"d": 1}


def test_only_one_leading_bom_is_dropped(tmp_path, caplog):
    """A second mark is not a mark any writer emits: it stays malformed."""
    target = tmp_path / "bom_twice.json"
    target.write_bytes(_BOM + _BOM + b'{"a": 1}')
    with caplog.at_level("WARNING", logger="win32_atomic_io"):
        assert read_json_dict(target, {"d": 1}) == {"d": 1}
    assert "decode failed" in caplog.text


def test_a_bom_followed_by_invalid_utf8_returns_default(tmp_path, caplog):
    target = tmp_path / "bom_latin.json"
    target.write_bytes(_BOM + b'{"k": "\xff"}')
    with caplog.at_level("WARNING", logger="win32_atomic_io"):
        assert read_json_dict(target, {"d": 1}) == {"d": 1}
    assert "not utf-8" in caplog.text
