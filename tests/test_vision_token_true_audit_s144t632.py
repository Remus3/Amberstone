"""s144 lane 8 true-audit of core/vision_token.py, second pass (cycle 632).

The first pass (tests/test_vision_token_true_audit_s144.py) pinned the empty,
unreadable and non-UTF-8 config file, the BOM refusal and ``debug()``. This
pass, each finding red-first on HEAD:

- S144-T-2587: the config probe was ``Path.exists()``, which is
  ``os.path.exists`` and reads EVERY stat error as "absent". A config file
  the process may not stat (a denied ACL, an unusable path) raised "no token
  configured ... write a token to <path>" - false, and the advice is to
  overwrite a token that may be live. Only FileNotFoundError /
  NotADirectoryError are "absent" now; any other stat error names its class.
- S144-T-2588: nothing bounded the token. A 100000-character first line was
  accepted as the bearer token (tools/liveclient_relay.py refuses past 512
  characters, so the relay and RC disagreed), and the whole file was read
  whatever its size. A token is 1..512 printable-ASCII characters from either
  source, and a config file over 64 KiB is refused before it is read; the
  refusal names the length or size, never the value.
- S144-T-2589: the import ran ``_resolve()`` twice - once for the logged
  source and once for ``VISION_TOKEN`` - so a rewrite between the two reads
  logged one source and bound another source's token (or raised after logging
  success). One resolution now feeds both.
- S144-T-2590: a UTF-16 file (PowerShell 5.1 ``>`` and ``Out-File``) was
  reported only as "not UTF-8 text", so the operator rewrote it with the same
  command. The message now names UTF-16 when the file opens with a UTF-16
  BOM; it still never quotes a byte of the file.
"""
from __future__ import annotations

import codecs
import importlib.util
import logging
import os
import sys
import traceback
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import vision_token as vt  # noqa: E402

SECRET = "SEKRETPART"
MODULE_PATH = ROOT / "core" / "vision_token.py"


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "vision_token.txt"
    monkeypatch.delenv("RC_VISION_TOKEN", raising=False)
    monkeypatch.setattr(vt, "_CONFIG_PATH", path)
    return path


def _raise_text(exc: BaseException) -> str:
    return "".join(traceback.format_exception(exc))


def _stat_raises(monkeypatch, target: Path, exc: OSError) -> None:
    real_stat = type(target).stat

    def _stat(self, *a, **k):
        if Path(self) == target:
            raise exc
        return real_stat(self, *a, **k)

    monkeypatch.setattr(type(target), "stat", _stat)


# ---------------------------------------------------------------- S144-T-2587


def test_stat_permission_error_is_unreadable_not_absent(cfg, monkeypatch):
    _stat_raises(monkeypatch, cfg, PermissionError(13, f"denied {SECRET}"))
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    msg = str(ei.value)
    assert "could not be read (PermissionError)" in msg
    assert "no token configured" not in msg
    assert SECRET not in _raise_text(ei.value)


def test_stat_generic_os_error_is_unreadable_not_absent(cfg, monkeypatch):
    _stat_raises(monkeypatch, cfg, OSError(22, "Invalid argument"))
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    assert "could not be read (OSError)" in str(ei.value)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path-syntax error")
def test_unusable_windows_path_is_unreadable_not_absent(tmp_path, monkeypatch):
    monkeypatch.delenv("RC_VISION_TOKEN", raising=False)
    monkeypatch.setattr(vt, "_CONFIG_PATH", tmp_path / "bad<name" / "vision_token.txt")
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    assert "could not be read (" in str(ei.value)
    assert "no token configured" not in str(ei.value)


def test_missing_parent_dir_is_still_absent(tmp_path, monkeypatch):
    monkeypatch.delenv("RC_VISION_TOKEN", raising=False)
    monkeypatch.setattr(vt, "_CONFIG_PATH", tmp_path / "nope" / "vision_token.txt")
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    assert "no token configured" in str(ei.value)


def test_parent_that_is_a_file_is_still_absent(tmp_path, monkeypatch):
    (tmp_path / "afile").write_bytes(b"x")
    monkeypatch.delenv("RC_VISION_TOKEN", raising=False)
    monkeypatch.setattr(vt, "_CONFIG_PATH", tmp_path / "afile" / "vision_token.txt")
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    assert "no token configured" in str(ei.value)


def test_not_a_directory_error_is_absent(cfg, monkeypatch):
    _stat_raises(monkeypatch, cfg, NotADirectoryError(20, "Not a directory"))
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    assert "no token configured" in str(ei.value)


# ---------------------------------------------------------------- S144-T-2588


def test_env_token_of_512_chars_is_accepted(cfg, monkeypatch):
    tok = "a" * 512
    monkeypatch.setenv("RC_VISION_TOKEN", tok)
    assert vt._resolve() == (tok, "env")


def test_env_token_over_512_chars_is_refused_by_length(cfg, monkeypatch):
    tok = SECRET + "a" * (513 - len(SECRET))
    monkeypatch.setenv("RC_VISION_TOKEN", tok)
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    msg = str(ei.value)
    assert "env token" in msg
    assert "513 characters" in msg
    assert "512" in msg
    assert SECRET not in _raise_text(ei.value)


def test_config_token_of_512_chars_is_accepted(cfg):
    cfg.write_bytes(b"b" * 512 + b"\n")
    assert vt._resolve() == ("b" * 512, "config")


def test_config_token_over_512_chars_is_refused_by_length(cfg):
    cfg.write_bytes(SECRET.encode("ascii") + b"b" * 50000 + b"\n")
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    msg = str(ei.value)
    assert "config token" in msg
    assert "50010 characters" in msg
    assert SECRET not in _raise_text(ei.value)


def test_config_file_of_exactly_64_kib_is_read(cfg):
    body = b"deadbeef\n"
    cfg.write_bytes(body + b"#" * (65536 - len(body)))
    assert cfg.stat().st_size == 65536
    assert vt._resolve() == ("deadbeef", "config")


def test_config_file_over_64_kib_is_refused_unread(cfg, monkeypatch):
    body = b"deadbeef\n"
    cfg.write_bytes(body + SECRET.encode("ascii") + b"#" * 65536)

    def _no_read(self, *a, **k):
        raise AssertionError("an oversize token file must not be read")

    monkeypatch.setattr(type(cfg), "read_text", _no_read)
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    msg = str(ei.value)
    assert "is too large" in msg
    assert "65536 bytes" in msg
    assert "no token configured" not in msg
    assert SECRET not in _raise_text(ei.value)


def test_debug_masks_a_maximum_length_token(cfg, monkeypatch, capsys):
    tok = "Q" * 4 + "z" * 504 + "W" * 4
    monkeypatch.setenv("RC_VISION_TOKEN", tok)
    vt.debug()
    out = capsys.readouterr().out
    assert "token=QQQQ...WWWW" in out
    assert "len=512" in out
    assert "z" * 5 not in out


# ---------------------------------------------------------------- S144-T-2589


class _FlipEnviron(dict):
    """An environ whose RC_VISION_TOKEN changes after the first read."""

    def __init__(self, base, values):
        super().__init__(base)
        self.values = list(values)
        self.reads = 0

    def get(self, key, default=None):
        if key == "RC_VISION_TOKEN":
            self.reads += 1
            return self.values[min(self.reads, len(self.values)) - 1]
        return super().get(key, default)


def _fresh_import(name: str):
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_import_resolves_once_and_logs_the_bound_tokens_source(monkeypatch, caplog):
    flip = _FlipEnviron(os.environ, ["tokfirst", "toksecond"])
    monkeypatch.setattr(os, "environ", flip)
    caplog.set_level(logging.INFO, logger="core.vision_token")
    mod = _fresh_import("_vt_fresh_s144t632_a")
    assert flip.reads == 1
    assert mod.VISION_TOKEN == "tokfirst"
    assert any("resolved from env" in r.getMessage() for r in caplog.records)


def test_import_never_logs_success_then_raises_on_a_rewrite(monkeypatch, tmp_path):
    # First read: an env token. Second read (old code): env cleared and the
    # real config path absent from this checkout's view - the import raised
    # after logging "resolved from env".
    flip = _FlipEnviron(os.environ, ["tokonly", None])
    monkeypatch.setattr(os, "environ", flip)
    mod = _fresh_import("_vt_fresh_s144t632_b")
    assert mod.VISION_TOKEN == "tokonly"


def test_import_still_raises_when_no_token_at_all(monkeypatch, tmp_path):
    flip = _FlipEnviron(os.environ, [None])
    monkeypatch.setattr(os, "environ", flip)
    real_stat = Path.stat
    target = MODULE_PATH.parent.parent / "config" / "vision_token.txt"

    def _absent(self, *a, **k):
        if Path(self) == target:
            raise FileNotFoundError(2, "absent")
        return real_stat(self, *a, **k)

    monkeypatch.setattr(Path, "stat", _absent)
    with pytest.raises(RuntimeError) as ei:
        _fresh_import("_vt_fresh_s144t632_c")
    assert "no token configured" in str(ei.value)


# ---------------------------------------------------------------- S144-T-2590


@pytest.mark.parametrize("codec", ["utf-16", "utf-16-le", "utf-16-be"])
def test_utf16_file_is_named_utf16(cfg, codec):
    bom = {"utf-16": b"", "utf-16-le": codecs.BOM_UTF16_LE,
           "utf-16-be": codecs.BOM_UTF16_BE}[codec]
    cfg.write_bytes(bom + f"dead{SECRET}\r\n".encode(codec))
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    msg = str(ei.value)
    assert "UTF-16" in msg
    assert "not UTF-8" in msg
    assert SECRET not in _raise_text(ei.value)


def test_plain_bad_byte_is_not_called_utf16(cfg):
    cfg.write_bytes(b"dead\xe9beef\n")
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    msg = str(ei.value)
    assert "not UTF-8" in msg
    assert "UTF-16" not in msg
    assert "0xe9" not in _raise_text(ei.value)


def test_bom_utf8_file_is_still_refused_as_non_ascii(cfg):
    # The first pass's decision stands (parity with first_run / lcu_agent).
    cfg.write_bytes(codecs.BOM_UTF8 + b"deadbeef\n")
    with pytest.raises(RuntimeError) as ei:
        vt._resolve()
    assert "non-ASCII" in str(ei.value)
    assert "UTF-16" not in str(ei.value)
